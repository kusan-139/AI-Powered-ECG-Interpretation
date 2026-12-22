"""Freeze every arm before scoring any fold-10 ECG."""
import argparse
import gzip
import json
from pathlib import Path

import numpy as np
import torch

from src.study.context import context_tensor, ecg_features
from src.study.device import preflight
from src.study.models import Classifier, CONFIGS, key
from src.study.paired import LABELS5, contract, load
from src.study.train import ROOT, SEEDS, protocol, signals, write_once
from src.training.benchmark_metrics import discrimination, probabilities, probability_metrics
from src.utils.provenance import canonical_json, digest_file, digest_json


def read(path):
    return json.loads(path.read_bytes())


def candidates():
    for seed in SEEDS:
        for config in CONFIGS:
            yield key(*config, seed), config, seed


def load_bundle(root, name, expected):
    path = root / name / "checkpoint.pth"
    if digest_file(path) != expected:
        raise ValueError("Checkpoint digest mismatch")
    data = torch.load(path, map_location="cpu", weights_only=True)
    meta = data["metadata"]
    arch, rate, mode = meta["config"]
    if (key(arch, rate, mode, meta["seed"]) != name or meta["labels"] != LABELS5
            or meta["preprocessing"] != contract(rate) or meta["temperature"] <= 0
            or set(meta["thresholds"]) != set(LABELS5) or not all(0 <= t <= 1 for t in meta["thresholds"].values())):
        raise ValueError("Incompatible paired checkpoint")
    model = Classifier(arch, rate, mode)
    model.load_state_dict(data["weights"])
    return model.eval(), meta


def lock_for(manifest, rows):
    plan = read(ROOT / "protocol.json")
    if plan != protocol(manifest, rows):
        raise ValueError("Study code, protocol or dataset changed")
    identities = {}
    for name, config, seed in candidates():
        sha = read(ROOT / name / "identity.json")["checkpoint"]
        _, meta = load_bundle(ROOT, name, sha)
        if (meta["plan"] != digest_json(plan) or meta["dataset_id"] != manifest["dataset_id"]
                or len(meta["training"]) != plan["epochs"]):
            raise ValueError("Incomplete or mismatched candidate")
        identities[name] = sha
    return dict(version=1, plan=digest_json(plan), checkpoints=identities,
                regressors=digest_file(ROOT / "regressors.json"), oof=digest_file(ROOT / "oof.json"),
                evaluation=digest_file(Path(__file__)), model_code=digest_file(Path("src/study/models.py")),
                context_code=digest_file(Path("src/study/context.py")))


def bootstrap(y, scores, patients):
    # Identical rows and generator across arms produce paired replicates. Aggregate ties before AP.
    groups, ix = np.unique(patients, return_inverse=True)
    rng = np.random.default_rng(808)
    weights = rng.multinomial(len(groups), np.full(len(groups), 1/len(groups)), 500)[:, ix]
    p = np.clip(scores, 1e-15, 1-1e-15)
    loss = -np.where(y, np.log(p), np.log1p(-p)).mean(1)
    values = [(weights * loss).sum(1) / weights.sum(1)]
    ap = []
    for label in range(y.shape[1]):
        order = np.argsort(-scores[:, label], kind="stable")
        ends = np.r_[np.flatnonzero(np.diff(scores[order, label])), len(order)-1]
        counts = weights[:, order]
        total = counts.cumsum(1)[:, ends]
        positives = (counts * y[order, label]).cumsum(1)[:, ends]
        precision = positives / np.maximum(total, 1)
        numerator = (precision * np.diff(positives, axis=1, prepend=0)).sum(1)
        ap.append(numerator / np.where(positives[:, -1], positives[:, -1], np.nan))
    values.append(np.mean(ap, 0))
    return np.stack(values)


def intervals(values):
    result = {}
    for metric, samples in zip(("log_loss", "macro_ap"), values):
        valid = samples[np.isfinite(samples)]
        result[metric] = dict(valid=len(valid), ci95=np.quantile(valid, [.025, .975]).tolist() if len(valid) else None)
    return result


def slices(rows):
    for name in ("age", "sex", "height", "weight"):
        def group(row):
            v = row["context"][name]
            if v is None:
                return "missing"
            if name == "age":
                return "90+" if v >= 90 else "65-89" if v >= 65 else "40-64" if v >= 40 else "under40"
            if name == "sex":
                return "female" if v == 1 else "male"
            return "recorded"
        values = np.array([group(row) for row in rows])
        for value in np.unique(values):
            yield name + "/" + str(value), values == value
    for h in (True, False):
        for w in (True, False):
            yield f"available/height={h},weight={w}", np.array([
                (r["context"]["height"] is not None) == h and (r["context"]["weight"] is not None) == w for r in rows])


def metrics(y, scores, decisions, patients, detailed=False):
    if not len(y):
        return dict(examples=0, sparse=True)
    report = discrimination(LABELS5, y, scores, decisions, patients, True)
    calibration = probability_metrics(LABELS5, y, scores, np.ones_like(y), True, 15)
    if not detailed:
        calibration.pop("classwise")
    for entry in report["per_label"].values():
        entry["accuracy"] = (entry["tp"] + entry["tn"]) / len(y)
        entry["sparse"] = min(entry["positive_patients"], entry["negative_patients"]) < 10
    report.update(calibration=calibration, coverage=float(decisions.any(1).mean()),
                  abstentions=int((~decisions.any(1)).sum()), sparse=report["patients"] < 30)
    return report


def regression_test(rows, x):
    parameters = read(ROOT / "regressors.json")
    demo = []
    for row in rows:
        age, sex = row["context"]["age"], row["context"]["sex"]
        demo.append([age if age is not None and age < 90 else 0, age is not None and age >= 90,
                     age is None, sex == 0, sex == 1, sex is None])
    design = np.column_stack((demo, ecg_features(x).numpy()))
    result, estimates = {}, {}
    patients = np.array([r["patient_id"] for r in rows])
    for name in ("height", "weight"):
        truth = np.array([r["context"][name] for r in rows], dtype=float)
        values = [np.full(len(rows), parameters[name+"-1"]["median"])]
        for column in (1,2):
            p = parameters[f"{name}-{column}"]
            values.append((design[:, :len(p["mean"])] - p["mean"]) / p["std"] @ p["coef"] + p["intercept"])
        estimates[name] = np.stack(values, axis=1)
        result[name] = {}
        for label, selection in [("recorded", np.ones(len(truth), bool)), *slices(rows)]:
            use = selection & np.isfinite(truth)
            errors = abs(estimates[name][use] - truth[use,None])
            result[name][label] = dict(n=int(use.sum()), patients=len(set(patients[use])),
                                       mae=errors.mean(0).tolist() if len(errors) else None)
    return estimates, result


def infer(model, x, context, device):
    outputs = []
    with torch.inference_mode():
        for i in range(0, len(x), 64):
            fixed = context[i:i+64].to(device) if context is not None else None
            outputs.append(model(x[i:i+64].to(device), fixed).cpu())
    return torch.cat(outputs).numpy().astype(float)


def evaluate(manifest, paired, lock, device):
    rows = [r for r in paired if r["partition"] == "test"]
    y = np.array([r["target"] for r in rows], dtype=bool)
    patients = np.array([r["patient_id"] for r in rows])
    cohorts = list(slices(rows))
    replicates, reports, hashes = {}, {}, {}
    for rate in (100, 500):
        x = signals(rows, rate)
        if rate == 100:
            estimates, regressions = regression_test(rows, x)
            write_once(ROOT / "regression-test.json", regressions)
        for name, config, seed in candidates():
            if config[1] != rate:
                continue
            sha = lock["checkpoints"][name]
            model, meta = load_bundle(ROOT, name, sha)
            model.to(device)
            mode = config[2]
            schema = meta["metadata_schema"]
            thresholds = np.array([meta["thresholds"][label] for label in LABELS5])
            ctx = context_tensor(rows, schema, mode, estimates) if schema else None
            logits = infer(model, x, ctx, device)
            scores = probabilities(logits, meta["temperature"], True)
            decisions = scores >= thresholds
            path = ROOT / name / "test.jsonl.gz"
            temp = path.with_suffix(".tmp")
            with temp.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as out:
                for i, row in enumerate(rows):
                    entry = {k: row[k] for k in ("patient_id", "ecg_id", "target", "mask")}
                    entry.update(logits=logits[i].tolist(), scores=scores[i].tolist(), thresholds=meta["thresholds"],
                                 decisions=decisions[i].tolist(), rate=rate, checkpoint=sha,
                                 source_sha256=row["sources"][str(rate)]["dat"], labels=LABELS5)
                    if ctx is not None:
                        entry["encoded_context"] = ctx[i].tolist()
                    out.write(canonical_json(entry) + b"\n")
            if path.exists() and digest_file(temp) != digest_file(path):
                raise ValueError("Test evidence changed. Use a new study version.")
            temp.replace(path)
            summary = metrics(y, scores, decisions, patients, True)
            replicates[name] = bootstrap(y, scores, patients)
            report = dict(version=1, checkpoint=sha, lock=digest_json(lock), predictions=digest_file(path),
                          config=list(config), seed=seed, parameters=meta["parameters"], epochs=len(meta["training"]),
                          selected=meta["selected"], criterion=meta["criterion"], cohort=manifest["coverage"]["test"],
                          metrics=summary, intervals=intervals(replicates[name]), slices={}, masked={})
            for label, use in cohorts:
                report["slices"][label] = metrics(y[use], scores[use], decisions[use], patients[use])
            if mode in ("height", "weight", "both", "estimated"):
                for fields in [("height",), ("weight",), ("height","weight")]:
                    if mode in ("height", "weight") and fields != (mode,):
                        continue
                    use = np.array([all(row["context"][f] is not None for f in fields) for row in rows])
                    hidden = context_tensor(rows, schema, mode, estimates, fields)
                    masked = probabilities(infer(model, x, hidden, device), meta["temperature"], True)
                    report["masked"]["+".join(fields)] = metrics(y[use], masked[use], masked[use] >= thresholds, patients[use])
            reports[name] = report
            print(name, summary["macro"]["average_precision"], summary["calibration"]["log_loss"], flush=True)
        del x
    for name, config, seed in candidates():
        arch, rate, mode = config
        controls = []
        if rate == 500:
            controls.append(key(arch, 100, mode, seed))
        if mode != "waveform":
            controls.append(key(arch, rate, "waveform", seed))
        if mode in ("height", "weight", "both", "estimated"):
            controls.append(key(arch, rate, "age_sex", seed))
        if mode == "estimated":
            controls.append(key(arch, rate, "both", seed))
        report = reports[name]
        report["paired_differences"] = {other: intervals(replicates[name]-replicates[other]) for other in controls}
        write_once(ROOT / name / "report.json", report)
        hashes[name] = digest_json(report)
    write_once(ROOT / "reports.json", dict(lock=digest_json(lock), reports=hashes,
                                           regression=digest_file(ROOT / "regression-test.json")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("freeze", "test"))
    parser.add_argument("--device", default="auto")
    args = parser.parse_args()
    manifest, rows = load()
    lock = lock_for(manifest, rows)
    if args.stage == "freeze":
        write_once(ROOT / "lock.json", lock)
        print("Frozen", digest_json(lock))
    elif lock != read(ROOT / "lock.json"):
        raise ValueError("Frozen identities changed")
    elif (ROOT / "reports.json").exists():
        raise FileExistsError("Study has already been scored")
    else:
        torch.set_num_threads(2)
        evaluate(manifest, rows, lock, preflight(args.device)[0])
