"""Annotation-based metrics with explicit support and undefined values."""

import numpy as np
from sklearn.metrics import average_precision_score


def _ratio(numerator, denominator):
    return float(numerator / denominator) if denominator else None


def _classification_counts(truth, decisions):
    tp = np.count_nonzero(truth & decisions)
    fp = np.count_nonzero(~truth & decisions)
    fn = np.count_nonzero(truth & ~decisions)
    return {
        "precision": _ratio(tp, tp + fp),
        "recall": _ratio(tp, tp + fn),
        "f1": _ratio(2 * tp, 2 * tp + fp + fn),
    }


def target_metrics(labels, targets, scores, decisions, patients):
    """Inputs use binary indicator columns in checkpoint label order."""
    targets = np.asarray(targets, dtype=bool)
    scores = np.asarray(scores, dtype=float)
    decisions = np.asarray(decisions, dtype=bool)
    patients = np.asarray(patients)
    if (
        targets.shape != scores.shape or targets.shape != decisions.shape
        or targets.shape != (len(patients), len(labels)) or not len(patients)
        or not np.isfinite(scores).all()
    ):
        raise ValueError("Expected aligned targets, finite scores, decisions, and patients.")
    per_label = {}
    for index, label in enumerate(labels):
        actual = targets[:, index]
        positive_count = int(actual.sum())
        per_label[label] = {
            **_classification_counts(actual, decisions[:, index]),
            "average_precision": float(average_precision_score(actual, scores[:, index])) if positive_count else None,
            "positive_examples": positive_count,
            "positive_patients": len(set(patients[actual])),
        }
    metrics = ("precision", "recall", "f1", "average_precision")
    macro = {}
    for metric in metrics:
        values = [entry[metric] for entry in per_label.values() if entry[metric] is not None]
        macro[metric] = float(np.mean(values)) if values else None
        macro[f"{metric}_defined_labels"] = len(values)
    micro = _classification_counts(targets, decisions)
    micro["average_precision"] = float(average_precision_score(targets.ravel(), scores.ravel())) if targets.any() else None
    matches = targets == decisions
    return {
        "examples": len(targets),
        "patients": len(set(patients)),
        "per_label": per_label,
        "micro": micro,
        "macro": macro,
        "exact_match_accuracy": float(matches.all(axis=1).mean()),
        "labelwise_accuracy": float(matches.mean()),
    }
