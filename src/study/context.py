"""Structured pre-recording context and grouped supervised imputation."""
import hashlib

import numpy as np
import torch

from src.study.paired import FIELDS

UNITS = {"age": "years", "sex": "0 male, 1 female", "height": "cm", "weight": "kg"}


def supplied(data):
    if not isinstance(data, dict) or set(data) - set(FIELDS):
        raise ValueError("Use age, sex, height and weight only.")
    result = {}
    for field in FIELDS:
        value = data.get(field)
        if value is not None:
            if type(value) not in (int, float) or not np.isfinite(value):
                raise ValueError("Expected finite numeric context.")
            if (field == "age" and not (0 <= value <= 120 or value == 300)
                    or field == "sex" and value not in (0, 1)
                    or field in ("weight", "height") and not 0 < value <= 500):
                raise ValueError("Invalid age, recorded sex or measurement.")
        result[field] = value
    return result


def scale(rows):
    stats = {}
    for field in ("age", "height", "weight"):
        values = [r["context"][field] for r in rows if r["partition"] == "train"
                  and r["context"][field] is not None and (field != "age" or r["context"][field] < 90)]
        if not values:
            raise ValueError("Missing training values for " + field)
        stats[field] = [float(np.mean(values)), float(np.std(values)) or 1.]
    return dict(units=UNITS, stats=stats, age_90plus=300, encoding="age_z,90+,age_unknown,male,female,"
                "sex_unknown,height_z,height_missing,height_estimated,weight_z,weight_missing,weight_estimated")


def encode(data, schema, mode, estimates=None):
    def standard(field, value):
        center, std = schema["stats"][field]
        return (value - center) / std if value is not None else 0.

    age, sex = data["age"], data["sex"]
    old = age is not None and age >= 90
    vector = [standard("age", None if old else age), old, age is None, sex == 0, sex == 1, sex is None]
    for field in ("height", "weight"):
        enabled = mode in (field, "both", "estimated")
        value = data[field] if enabled else None
        estimated = value is None and mode == "estimated" and estimates is not None
        vector.extend([standard(field, estimates[field] if estimated else value), value is None, estimated])
    return np.asarray(vector, dtype="float32")


def group_fold(patient):
    return int(hashlib.sha256(patient.encode()).hexdigest(), 16) % 5


def ecg_features(x):
    # Label-free signal summaries. No supervised feature fit can see the held-out patient.
    return torch.cat([x.std(2), x.amax(2), x.amin(2), x.diff(dim=2).std(2)], 1)


def regression(rows, waves, device):
    demographics = []
    for r in rows:
        age, sex = r["context"]["age"], r["context"]["sex"]
        demographics.append([age if age is not None and age < 90 else 0, age is not None and age >= 90,
                             age is None, sex == 0, sex == 1, sex is None])
    demo = torch.tensor(demographics, dtype=torch.float64, device=device)
    summaries = torch.cat([ecg_features(batch.to(device)) for batch in waves.split(256)])
    features = torch.cat([demo, summaries], dim=1)
    groups = np.array([group_fold(r["patient_id"]) if r["partition"] == "train" else -1 for r in rows])
    output, parameters = {}, {}
    for field in ("height", "weight"):
        y = np.array([r["context"][field] for r in rows], dtype=float)
        known = np.isfinite(y)
        estimates = np.full((len(rows), 3), np.nan)
        for fold in (-1, 0, 1, 2, 3, 4):
            fit = (groups >= 0) & (groups != fold) & known
            test = groups == fold
            if not test.any():
                continue
            if not fit.any():
                raise ValueError("Insufficient grouped measurements for " + field)
            estimates[test, 0] = np.median(y[fit])
            target = torch.as_tensor(y[fit], device=device)
            for column, matrix in enumerate((demo, features), 1):
                train = matrix[fit]
                mean = train.mean(0)
                std = train.std(0, unbiased=False).clamp_min(1e-6)
                design = (train - mean) / std
                gram = design.T @ design + 10 * torch.eye(design.shape[1], device=device, dtype=design.dtype)
                beta = torch.linalg.solve(gram, design.T @ (target - target.mean()))
                estimates[test, column] = (((matrix[test] - mean) / std) @ beta + target.mean()).cpu().numpy()
                if fold == -1:
                    parameters[f"{field}-{column}"] = dict(mean=mean.tolist(), std=std.tolist(), coef=beta.tolist(),
                                                          intercept=target.mean().item(), median=float(np.median(y[fit])))
        output[field] = estimates
    return output, parameters


def context_tensor(rows, schema, mode, estimates=None, hide=()):
    encoded = []
    for i, r in enumerate(rows):
        data = {**r["context"], **{f: None for f in hide}}
        pred = {f: estimates[f][i, 2] for f in estimates} if estimates else None
        encoded.append(encode(data, schema, mode, pred))
    return torch.from_numpy(np.stack(encoded))


def mask_training(context, mode, generator, predictions=None):
    masked = context.clone()
    for column, field in ((6, "height"), (9, "weight")):
        if mode in ("both", field, "estimated"):
            hide = (torch.rand(len(context), generator=generator) < 0.25) & (masked[:, column+1] == 0)
            masked[hide, column:column+3] = torch.tensor([0., 1., 0.])
            if mode == "estimated":
                masked[hide, column:column+3] = predictions[hide, column:column+3]
    return masked
