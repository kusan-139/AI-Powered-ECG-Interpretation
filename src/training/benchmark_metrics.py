"""Task-aware scoring, calibration diagnostics and patient-bootstrap intervals."""

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.special import expit, logsumexp, softmax
from sklearn.metrics import average_precision_score, roc_auc_score

from src.training.target_metrics import target_metrics


def probabilities(logits, temperature, multilabel):
    scaled = logits / temperature
    return expit(scaled) if multilabel else softmax(scaled, axis=1)


def observation_log_loss(logits, targets, mask, multilabel):
    if multilabel:
        values = np.logaddexp(0, np.where(targets, -logits, logits))
        return np.where(mask, values, 0).sum(axis=1), mask.sum(axis=1)
    shifted = logits - logits.max(axis=1, keepdims=True)
    return logsumexp(shifted, axis=1) - (shifted * targets).sum(axis=1), np.ones(len(logits))


def fit_temperature(logits, targets, mask, multilabel):
    def objective(log_temperature):
        total, denominator = observation_log_loss(logits / np.exp(log_temperature), targets, mask, multilabel)
        return float(total.sum() / denominator.sum())

    if not len(logits) or not mask.any():
        raise ValueError("Temperature fitting requires eligible development predictions.")
    fit = minimize_scalar(objective, bounds=(np.log(0.05), np.log(20)), method="bounded",
                          options={"xatol": 1e-9})
    if not fit.success or not np.isfinite(fit.fun):
        raise ValueError("Temperature fitting failed.")
    chosen = min((fit.x, 0.0, np.log(0.05), np.log(20)), key=objective)
    return float(np.exp(chosen)), {"before_log_loss": objective(0.0), "after_log_loss": objective(chosen),
                                   "at_bound": chosen in (np.log(0.05), np.log(20))}


def reliability(scores, targets, bins):
    index = np.minimum((scores * bins).astype(int), bins - 1)
    counts = np.bincount(index, minlength=bins)
    confidence = np.bincount(index, weights=scores, minlength=bins)
    positive = np.bincount(index, weights=targets, minlength=bins)
    curve = [
        {"lower": i / bins, "upper": (i + 1) / bins, "count": int(n),
         "mean_score": float(confidence[i] / n) if n else None,
         "observed_fraction": float(positive[i] / n) if n else None}
        for i, n in enumerate(counts)
    ]
    ece = float(np.abs(confidence - positive).sum() / len(scores)) if len(scores) else None
    return {"ece": ece, "bins": curve}


def _binary_log_loss(scores, truth):
    scores = np.clip(scores, 1e-15, 1 - 1e-15)
    return float(np.mean(-np.where(truth, np.log(scores), np.log1p(-scores))))


def probability_metrics(labels, targets, scores, mask, multilabel, bins, loss=None):
    valid_squared = np.where(mask, (targets - scores) ** 2, 0)
    brier = valid_squared.sum() / (mask.sum() if multilabel else len(targets))
    if loss is None:
        loss = (_binary_log_loss(scores[mask], targets[mask]) if multilabel else
                float(-np.log(np.clip(scores[targets.astype(bool)], 1e-15, 1)).mean()))
    calibration = {}
    for i, label in enumerate(labels):
        valid = mask[:, i]
        values, truth = scores[valid, i], targets[valid, i]
        calibration[label] = {
            **reliability(values, truth, bins),
            "binary_log_loss": _binary_log_loss(values, truth) if len(values) else None,
            "brier_score": float(np.mean((values - truth) ** 2)) if len(values) else None,
        }
    flat_ece = reliability(scores[mask], targets[mask], bins)["ece"]
    result = {
        "log_loss": float(loss), "brier_score": float(brier),
        "ece_pooled_label_elements": flat_ece, "classwise": calibration,
        "ece_macro_classwise": float(np.mean([value["ece"] for value in calibration.values()
                                             if value["ece"] is not None])),
    }
    if not multilabel:
        winner = scores.argmax(axis=1)
        row = np.arange(len(scores))
        result["top_label_reliability"] = reliability(scores[row, winner], targets[row, winner], bins)
    return result


def discrimination(labels, targets, scores, decisions, patients, multilabel):
    # This benchmark's eligibility policy exposes all target elements on each scored row.
    report = target_metrics(labels, targets, scores, decisions, patients)
    for i, label in enumerate(labels):
        truth, prediction = targets[:, i].astype(bool), decisions[:, i]
        tp, fp = int((truth & prediction).sum()), int((~truth & prediction).sum())
        fn, tn = int((truth & ~prediction).sum()), int((~truth & ~prediction).sum())
        report["per_label"][label].update(
            tp=tp, fp=fp, tn=tn, fn=fn, false_positive_rate=fp / (fp + tn) if fp + tn else None,
            negative_examples=fp + tn, negative_patients=len(set(patients[~truth])),
            roc_auc=float(roc_auc_score(truth, scores[:, i])) if truth.any() and not truth.all() else None,
        )
    if not multilabel:
        matrix = np.zeros((len(labels), len(labels)), dtype=int)
        np.add.at(matrix, (targets.argmax(axis=1), decisions.argmax(axis=1)), 1)
        report["confusion_matrix"] = {"labels": labels, "rows": "true", "columns": "predicted",
                                      "counts": matrix.tolist()}
    return report


def coverage_summary(correct, accepted):
    selected = int(accepted.sum())
    return {"eligible_examples": len(accepted), "issued_examples": selected,
            "coverage": float(accepted.mean()), "abstention_rate": float((~accepted).mean()),
            "error_given_issued": float((~correct[accepted]).mean()) if selected else None}


def coverage_curve(correct, accepted, confidence, cutoffs):
    return [{"minimum_score_or_margin": cutoff, **coverage_summary(correct, accepted & (confidence >= cutoff))}
            for cutoff in cutoffs]


def _intervals(samples):
    result = {}
    for key, values in samples.items():
        defined = [value for value in values if value is not None]
        result[key] = {"defined_replicates": len(defined), "undefined_replicates": len(values) - len(defined),
                       "percentile_95": np.percentile(defined, [2.5, 97.5]).tolist() if defined else None}
    return result


def bootstrap_intervals(labels, targets, scores, losses, denominators, patients, correct, accepted,
                        *, replicates, seed, decisions=None):
    unique, inverse = np.unique(patients, return_inverse=True)
    rng = np.random.default_rng(seed)
    keys = ["macro_average_precision", "log_loss", "coverage", "error_given_issued"]
    samples = {key: [] for key in keys + [f"ap:{label}" for label in labels]}
    supported = targets.any(axis=0)
    patient_confusion = {}
    if decisions is not None:
        truth = targets.astype(bool)
        count_matrices = {"tp": truth & decisions, "fp": ~truth & decisions,
                          "fn": truth & ~decisions, "tn": ~truth & ~decisions}
        patient_confusion = {name: np.stack([
            np.bincount(inverse, weights=matrix[:, i], minlength=len(unique)) for i in range(len(labels))
        ], axis=1) for name, matrix in count_matrices.items()}
        for label in labels:
            samples.update({f"{key}:{label}": [] for key in ("precision", "recall", "fpr", "f1")})
    # Tie groups are computed once. Each replicate aggregates repeated patient draws as row weights.
    rankings = []
    for col in range(len(labels)):
        order = np.argsort(-scores[:, col], kind="stable")
        boundaries = np.r_[0, np.flatnonzero(np.diff(scores[order, col])) + 1]
        rankings.append((order, boundaries, targets[order, col]))
    for _ in range(replicates):
        counts = np.bincount(rng.integers(len(unique), size=len(unique)), minlength=len(unique))
        weights = counts[inverse]
        aps = []
        confusion = {name: (counts[:, None] * matrix).sum(axis=0) for name, matrix in patient_confusion.items()}
        for i, label in enumerate(labels):
            ap = None
            order, boundaries, truth = rankings[i]
            ordered = weights[order]
            positive = np.add.reduceat(ordered * truth, boundaries)
            if positive.sum():
                actual = np.cumsum(positive)
                predicted = np.cumsum(np.add.reduceat(ordered, boundaries))
                precision = np.divide(actual, predicted, out=np.zeros(len(actual)), where=predicted > 0)
                ap = float(np.dot(precision, positive) / actual[-1])
            samples[f"ap:{label}"].append(ap)
            if supported[i]:
                aps.append(ap)
            if confusion:
                tp, fp, fn, tn = (confusion[key][i] for key in ("tp", "fp", "fn", "tn"))
                for metric, num, den in (
                    ("precision", tp, tp + fp), ("recall", tp, tp + fn),
                    ("fpr", fp, fp + tn), ("f1", 2 * tp, 2 * tp + fp + fn),
                ):
                    samples[f"{metric}:{label}"].append(float(num / den) if den else None)
        samples["macro_average_precision"].append(float(np.mean(aps)) if all(ap is not None for ap in aps) else None)
        samples["log_loss"].append(float((weights * losses).sum() / (weights * denominators).sum()))
        issued = int(np.dot(weights, accepted))
        samples["coverage"].append(float(issued / weights.sum()))
        samples["error_given_issued"].append(float(np.dot(weights, accepted & ~correct) / issued) if issued else None)
    return {"patients": len(unique), "replicates": replicates, "seed": seed,
            "macro_ap_required_labels": [label for label, has_support in zip(labels, supported) if has_support],
            "intervals": _intervals(samples)}
