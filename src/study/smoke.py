"""Verify real training batches before full runs."""
import argparse
import csv
import json
from pathlib import Path

import numpy as np
import torch
from torch import nn

from src.data.signal_contract import PTBXL_LEADS, normalize_waveform
from src.study.device import preflight
from src.study.models import ARCHS, Classifier
from src.study.paired import BASE, RAW, RATES, contract, inspect_source, read_array
from src.training.trainer import run_epoch, runtime_settings, seed_runtime
from src.utils.provenance import canonical_json, digest_file

BATCH = {100: 64, 500: 32}
ROOT = Path("runs/ptbxl/paired-v1")


def verify_batch(model, batch):
    device = next(model.parameters()).device
    if any(t.device != device for t in batch):
        raise RuntimeError("Model/batch device mismatch")


def smoke(device, report):
    result = dict(preflight=report, precision="float32", steps=[], settings=runtime_settings(device, 2, 0),
                  model_code=digest_file(Path("src/study/models.py")))
    with (BASE / "examples.jsonl").open() as stream:
        examples = {r["ecg_id"]: r for r in map(json.loads, stream) if r["included"] and r["partition"] == "train"}
    inventory = {name: sha for sha, name in (s.split(maxsplit=1) for s in (RAW / "SHA256SUMS.txt").read_text().splitlines())}
    with (RAW / "ptbxl_database.csv").open(encoding="utf-8-sig") as stream:
        records = []
        for row in csv.DictReader(stream):
            if row["ecg_id"] in examples and not inspect_source(row["filename_hr"], 500, inventory)["reason"]:
                records.append(row)
                if len(records) == 64:
                    break
    if len(records) != 64:
        raise ValueError("Need 64 paired training ECGs for smoke testing.")
    for rate in RATES:
        signals = []
        for row in records:
            path = row["filename_hr" if rate == 500 else "filename_lr"]
            source = inspect_source(path, rate, inventory)
            if source["reason"]:
                raise ValueError(source["reason"])
            signals.append(normalize_waveform(read_array(source, rate), channels=PTBXL_LEADS,
                                              units=["mV"] * 12, rate=rate, contract=contract(rate), input_mode="record"))
        x = torch.from_numpy(np.stack(signals))
        y = torch.tensor([examples[r["ecg_id"]]["target"] for r in records], dtype=torch.float)
        for arch in ARCHS:
            seeds = seed_runtime(42, threads=2, device=device)
            if device.type == "cuda":
                torch.cuda.reset_peak_memory_stats(device)
            model = Classifier(arch, rate, "waveform").to(device)
            model.register_forward_pre_hook(verify_batch)
            batch = BATCH[rate]
            optimizer = torch.optim.Adam(model.parameters(), lr=0.001)
            before = model.head.weight.detach().clone()
            step = run_epoch(model, zip(x.split(batch), y.split(batch)), nn.BCEWithLogitsLoss(), device,
                             optimizer=optimizer, accumulation_steps=64 // batch)
            if step.optimizer_steps != 1 or torch.equal(before, model.head.weight):
                raise RuntimeError("Expected one successful optimizer update")
            peak = torch.cuda.max_memory_allocated(device) if device.type == "cuda" else None
            item = dict(arch=arch, rate=rate, model_device=str(model.head.weight.device),
                        batch_device=str(device), peak_bytes=peak, batch=batch, accumulation=64 // batch,
                        seeds=seeds, loss=step.loss)
            print(item, flush=True)
            result["steps"].append(item)
    ROOT.mkdir(parents=True, exist_ok=True)
    (ROOT / "smoke.json").write_bytes(canonical_json(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="auto")
    try:
        smoke(*preflight(parser.parse_args().device))
    except torch.cuda.OutOfMemoryError as exc:
        raise SystemExit(f"CUDA out of memory during preflight. Free VRAM and rerun all checks. {exc}")
