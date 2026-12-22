"""Matched-budget training, development selection and checkpoint-specific calibration."""
import argparse
import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import torch
from torch import nn

from src.study.context import context_tensor, mask_training, regression, scale
from src.study.device import preflight
from src.study.models import Classifier, CONFIGS, key
from src.study.paired import LABELS5, RAW, RATES, contract, load, read_array
from src.study.smoke import BATCH, ROOT, verify_batch
from src.training.benchmark_metrics import fit_temperature, probabilities
from src.training.benchmark_protocol import development_roles
from src.training.fit_ptbxl_thresholds import fit_thresholds
from src.training.trainer import run_epoch, runtime_settings, seed_runtime
from src.utils.provenance import canonical_json, digest_file, digest_json, source_tree_digest, PROJECT

SEEDS = (42, 43)
TRAIN_FILES = ["study/models", "study/context", "study/train", "study/paired", "study/smoke", "training/trainer",
               "training/benchmark_metrics", "training/fit_ptbxl_thresholds", "models/temporal", "data/signal_contract"]


def write_once(path, value):
    data = canonical_json(value)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"Refusing to replace {path}")
        return
    temp = path.with_suffix(".partial")
    temp.write_bytes(data)
    temp.rename(path)


def protocol(manifest, rows):
    _, roles = development_roles([r for r in rows if r["partition"] == "validation"], "patient_id")
    return dict(version=1, dataset_id=manifest["dataset_id"], roles=roles, seeds=list(SEEDS), primary=42,
                configs=[list(c) for c in CONFIGS], optimizer="Adam", lr=.001, epochs=2, effective_batch=64,
                physical_batch={str(k): v for k, v in BATCH.items()}, precision="float32",
                selection="earliest minimum selection BCE", calibration="separate temperature and F1 roles",
                fusion="transformer 100 Hz, independent 25 percent height/weight masking per epoch",
                imputation="5 grouped folds, ridge lambda 10, demographic and ECG summary features",
                metrics=["macro AP", "log loss"], bootstrap=dict(repeats=500, seed=808, unit="patient"),
                contrasts="500 minus 100, fusion minus waveform, additions minus age_sex, estimated minus both",
                attribution="8 selection ECGs incl errors, IG completeness + matched occlusion + weight randomization",
                code=source_tree_digest([PROJECT / ("src/" + f + ".py") for f in TRAIN_FILES]))


def signals(rows, rate):
    # Compact raw files are verified on every load. Center in float64 as in normalize_waveform.
    x = torch.empty(len(rows), 12, 10 * rate)
    def fetch(i):
        source = rows[i]["sources"][str(rate)]
        if digest_file(RAW / (source["path"] + ".hea")) != source["hea"]:
            raise ValueError("WFDB header changed")
        values = read_array(source, rate)
        x[i].copy_(torch.from_numpy((values - values.mean(axis=0)).T))
    with ThreadPoolExecutor(6) as pool:
        for _ in pool.map(fetch, range(len(rows))):
            pass
    return x


def batches(x, y, context, indices, batch):
    for ix in indices.split(batch):
        signal = x.index_select(0, ix)
        inputs = (signal, context[ix]) if context is not None else signal
        yield inputs, y[ix]


def train_one(config, seed, rows, x, estimates, manifest, plan, device):
    arch, rate, mode = config
    name = key(*config, seed)
    path = ROOT / name
    path.mkdir(exist_ok=True)
    checkpoint = path / "checkpoint.pth"
    if (path / "identity.json").exists():
        identity = json.loads((path / "identity.json").read_bytes())
        if identity["checkpoint"] != digest_file(checkpoint) or identity["plan"] != digest_json(plan):
            raise ValueError(f"Invalid resumed checkpoint {name}")
        return
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats(device)
    seeds = seed_runtime(seed, threads=2, device=device)
    model = Classifier(*config).to(device)
    model.register_forward_pre_hook(verify_batch)
    optimizer = torch.optim.Adam(model.parameters(), lr=plan["lr"])
    criterion = nn.BCEWithLogitsLoss()
    patient_roles = plan["roles"]
    roles = [patient_roles.get(r["patient_id"], r["partition"]) for r in rows]
    parts = {role: torch.tensor([i for i, v in enumerate(roles) if v == role]) for role in set(roles)}
    batch = BATCH[rate]
    y = torch.tensor([r["target"] for r in rows], dtype=torch.float32)
    schema = scale(rows) if mode != "waveform" else None
    context = context_tensor(rows, schema, mode, estimates) if schema else None
    imputed = context_tensor(rows, schema, mode, estimates, ("height", "weight")) if mode == "estimated" else None
    shuffle = torch.Generator().manual_seed(seed)
    missing = torch.Generator().manual_seed(seed + 200)
    history = []
    best_loss = float("inf")
    for epoch in range(1, plan["epochs"] + 1):
        indices = parts["train"][torch.randperm(len(parts["train"]), generator=shuffle)]
        masked = mask_training(context, mode, missing, imputed) if schema else None
        result = run_epoch(model, batches(x, y, masked, indices, batch), criterion, device, optimizer=optimizer,
                           accumulation_steps=64 // batch)
        validation = run_epoch(model, batches(x, y, context, parts["selection"], batch), criterion, device)
        history.append(dict(epoch=epoch, train_loss=result.loss, selection_loss=validation.loss,
                            observations=result.processed_observations, steps=result.optimizer_steps))
        print(name, history[-1], flush=True)
        if validation.loss < best_loss:
            best_loss, selected = validation.loss, epoch
            weights = copy.deepcopy(model.state_dict())
    model.load_state_dict(weights)

    def collect(role):
        output = run_epoch(model, batches(x, y, context, parts[role], batch), criterion, device, collect=True)
        return output.logits.numpy().astype(float), output.targets.numpy().astype(bool)

    logits, truth = collect("calibration")
    temperature, fit = fit_temperature(logits, truth, np.ones_like(truth), True)
    logits, truth = collect("decision")
    patients = np.array([rows[i]["patient_id"] for i in parts["decision"].tolist()])
    thresholds, support = fit_thresholds(LABELS5, truth, probabilities(logits, temperature, True), patients)
    metadata = dict(config=list(config), seed=seed, seeds=seeds, mask_seed=seed+200, plan=digest_json(plan),
                    dataset=manifest["recipe"], dataset_id=manifest["dataset_id"], labels=LABELS5,
                    preprocessing=contract(rate), metadata_schema=schema, training=history, selected=selected,
                    parameters=sum(p.numel() for p in model.parameters()), criterion=plan["selection"],
                    temperature=temperature, calibration=fit, thresholds=thresholds, support=support,
                    batch=batch, accumulation=64 // batch, precision="float32", runtime=runtime_settings(device, 2, 0),
                    peak_bytes=torch.cuda.max_memory_allocated(device) if device.type == "cuda" else None)
    temporary = path / "training.tmp"
    torch.save(dict(metadata=metadata, weights={k: t.cpu() for k, t in weights.items()}), temporary)
    temporary.replace(checkpoint)
    write_once(path / "identity.json", dict(checkpoint=digest_file(checkpoint), plan=digest_json(plan)))


def train(device):
    smoke = json.loads((ROOT / "smoke.json").read_bytes())
    if (smoke["preflight"]["device"] != str(device) or smoke["model_code"] != digest_file(Path("src/study/models.py"))
            or {(x["arch"], x["rate"]) for x in smoke["steps"]} != {(a,r) for a,r,m in CONFIGS}):
        raise ValueError("Run all six smoke checks on the selected device first")
    manifest, paired = load()
    rows = [r for r in paired if r["partition"] != "test"]
    plan = protocol(manifest, rows)
    write_once(ROOT / "protocol.json", plan)
    for rate in RATES:
        print("Loading verified training and development records", rate, flush=True)
        x = signals(rows, rate)
        estimates = None
        if rate == 100:
            seed_runtime(42, threads=2, device=device)
            estimates, coefficients = regression(rows, x, device)
            write_once(ROOT / "regressors.json", coefficients)
            write_once(ROOT / "oof.json", {r["ecg_id"]: {f: v[i].tolist() for f,v in estimates.items()}
                                           for i,r in enumerate(rows) if r["partition"] == "train"})
        for seed in SEEDS:
            for config in CONFIGS:
                if config[1] == rate:
                    train_one(config, seed, rows, x, estimates, manifest, plan, device)
        del x


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="auto")
    try:
        train(preflight(parser.parse_args().device)[0])
    except torch.cuda.OutOfMemoryError as exc:
        raise SystemExit(f"CUDA out of memory. Free VRAM and resume the same budget. {exc}")
