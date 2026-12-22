"""Bounded raw-logit explanations and a development-only release gate."""
import copy
from pathlib import Path

import numpy as np
import torch
from torch.nn import functional as F

from src.study.context import context_tensor
from src.study.evaluate import candidates, load_bundle, read
from src.study.models import Classifier
from src.study.paired import LABELS5, load
from src.study.train import ROOT, signals, write_once
from src.utils.provenance import digest_file, digest_json

STEPS = 64
POLICY = dict(steps=STEPS, baseline="zero centered mV", rule="midpoint", max_residual=0.05,
              minimum_high_wins=5, maximum_median_random_cosine=0.8, interval_ms=200, examples=8)


def explain(model, x, ctx, label, method):
    """Return attribution in model lead order. A copied model isolates temporary Grad-CAM hooks."""
    if x.shape != (1, 12, model.rate * 10) or label not in LABELS5 or method not in ("ig", "cam"):
        raise ValueError("Unsupported explanation request")
    index = LABELS5.index(label)
    x = x.detach()
    if ctx is not None:
        ctx = ctx.detach()
    with torch.enable_grad(), torch.backends.mkldnn.flags(enabled=False):
        if method == "ig":
            total = torch.zeros_like(x)
            for i in range(0, STEPS, 8):
                alpha = (torch.arange(i, i+8, device=x.device) + 0.5) / STEPS
                path = (alpha[:, None, None] * x).requires_grad_()
                fixed = ctx.expand(8, -1) if ctx is not None else None
                grad = torch.autograd.grad(model(path, fixed)[:, index].sum(), path)[0]
                total += grad.sum(0, keepdim=True)
            values = (x * total / STEPS)[0]
            with torch.no_grad():
                delta = (model(x, ctx) - model(torch.zeros_like(x), ctx))[0, index]
            error = float(abs(values.sum()-delta) / (1 + abs(delta)))
        else:
            instance = copy.deepcopy(model)
            features = []
            hook = instance.stem.register_forward_hook(lambda module, args, output: features.append(output))
            try:
                score = instance(x.requires_grad_(), ctx)[0, index]
                grad = torch.autograd.grad(score, features[0])[0]
                cam = (grad.mean(2, keepdim=True) * features[0]).sum(1, keepdim=True).relu()
                # Same-padding stem token j is centered at native sample j * stride.
                stride = model.rate * 8 // 100
                position = torch.arange(x.shape[-1], dtype=x.dtype) / stride
                left = position.long().clamp_max(cam.shape[-1]-1)
                right = (left+1).clamp_max(cam.shape[-1]-1)
                values = torch.lerp(cam[0,:,left], cam[0,:,right], position - left)
                error = None
            finally:
                hook.remove()
    if not torch.isfinite(values).all():
        raise ValueError("Nonfinite attribution")
    return values.detach(), error


def perturb(model, x, ctx, label, values):
    size = model.rate // 5
    energy = values.abs().reshape(len(values), -1, size).sum(2)
    lead, window = np.unravel_index(int(energy.argmax()), energy.shape)
    low = int(energy[lead].argmin())
    changed = x.repeat(3, 1, 1)
    channel = slice(None) if len(values) == 1 else int(lead)
    for i, start in enumerate((int(window), low), 1):
        changed[i, channel, start*size:(start+1)*size] = 0
    with torch.no_grad():
        scores = model(changed, ctx.expand(3, -1) if ctx is not None else None)[:, LABELS5.index(label)]
    return (scores[1:]-scores[0]).abs().tolist()


def validate(model, meta, rows, x, ctx, method):
    torch.manual_seed(921)
    random = Classifier(*meta["config"]).eval()
    with torch.no_grad():
        p = torch.sigmoid(model(x, ctx) / meta["temperature"])
    errors = (p >= torch.tensor([meta["thresholds"][l] for l in LABELS5])) != torch.tensor([r["target"] for r in rows])
    wrong = torch.where(errors.any(1))[0].tolist()
    chosen = list(dict.fromkeys(wrong[:4] + list(range(len(rows)))))[:8]
    details = []
    for i in chosen:
        label = LABELS5[int(errors[i].int().argmax()) if errors[i].any() else int(p[i].argmax())]
        context = ctx[i:i+1] if ctx is not None else None
        signal = x[i:i+1]
        values, residual = explain(model, signal, context, label, method)
        scrambled, _ = explain(random, signal, context, label, method)
        high, low = perturb(model, signal, context, label, values)
        similarity = F.cosine_similarity(values.flatten(), scrambled.flatten(), dim=0).abs().item()
        details.append(dict(ecg=rows[i]["ecg_id"], incorrect=bool(errors[i].any()), label=label,
                            high=high, low=low, residual=residual, random_cosine=similarity,
                            aligned=values.shape == (12 if method == "ig" else 1, x.shape[-1])))
    passed = (len(details) == POLICY["examples"] and any(r["incorrect"] for r in details)
              and all(r["aligned"] and (r["residual"] or 0) <= POLICY["max_residual"] for r in details)
              and sum(r["high"] > r["low"] for r in details) >= POLICY["minimum_high_wins"]
              and np.median([r["random_cosine"] for r in details]) < POLICY["maximum_median_random_cosine"])
    return dict(passed=bool(passed), examples=details)


def main():
    torch.set_num_threads(2)
    plan = read(ROOT / "protocol.json")
    lock = read(ROOT / "lock.json")
    _, all_rows = load()
    rows = [r for r in all_rows if r["partition"] == "validation" and plan["roles"][r["patient_id"]] == "selection"][:64]
    waves = {rate: signals(rows, rate) for rate in (100, 500)}
    results = {}
    for name, config, seed in candidates():
        if seed != 42 or config[2] in ("metadata", "estimated"):
            continue
        sha = lock["checkpoints"][name]
        model, meta = load_bundle(ROOT, name, sha)
        schema = meta["metadata_schema"]
        ctx = context_tensor(rows, schema, config[2]) if schema else None
        results[name] = dict(checkpoint=sha)
        for method in ("ig", "cam"):
            result = validate(model, meta, rows, waves[config[1]], ctx, method)
            results[name][method] = result
            print(name, method, result["passed"], flush=True)
    write_once(ROOT / "attribution.json", dict(policy=POLICY, lock=digest_json(lock),
                                               code=digest_file(Path(__file__)), results=results))


if __name__ == "__main__":
    main()
