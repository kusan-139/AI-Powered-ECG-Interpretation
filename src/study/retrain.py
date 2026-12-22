"""Evaluate a supervised fine-tuning candidate. No automatic promotion."""
import argparse
import copy
import hmac
import os
from pathlib import Path

import numpy as np
import torch
from torch import nn

from src.data.signal_contract import LABELS
from src.inference.predict import load_predictor
from src.study.curate import PARTS, parse_original, partition
from src.study.device import preflight
from src.study.evaluate import ROOT, load_bundle, read
from src.study.feedback import PRIVATE, authorize
from src.study.models import ARCHS, key
from src.study.train import write_once
from src.training.benchmark_metrics import discrimination, fit_temperature, probabilities, probability_metrics
from src.training.fit_ptbxl_thresholds import fit_thresholds
from src.training.trainer import run_epoch, seed_runtime
from src.utils.provenance import canonical_json, digest_json, digest_file, is_digest

MINIMUM = dict(train=10, selection=5, calibration=5, decision=20, test=10)


def eligible(rows, dataset, rate, *, summary=None):
    groups = {part: [] for part in PARTS}
    unique = set()
    for row in rows:
        if row["dataset"] != dataset or row["rate"] != rate:
            continue
        if (row["partition"] != partition(row["subject"]) or not is_digest(row["subject"])
                or not row["reviews"] or row["recording"] in unique or not any(row["mask"])):
            raise ValueError("Unverified group, duplicate or empty review")
        unique.add(row["recording"])
        if dataset == "ptbxl" and row["partition"] != "train" and not all(row["mask"]):
            continue
        groups[row["partition"]].append(row)
    counts = {part: len({r["subject"] for r in group}) for part, group in groups.items()}
    minimum = dict(MINIMUM)
    if dataset == "mitbih":
        minimum["decision"] = 0
    if summary is not None:
        summary.update(patients=counts, minimum=minimum, examples={k:len(v) for k,v in groups.items()})
    if any(counts[k] < v for k, v in minimum.items()):
        raise ValueError(f"Insufficient approved feedback. Patients {counts}. Required {minimum}.")
    for part in ("train","test"):
        for index, label in enumerate(LABELS[dataset]):
            if dataset == "ptbxl":
                support = {r["target"][index] for r in groups[part] if r["mask"][index]}
                if support != {0, 1}:
                    raise ValueError(f"Need both outcomes for {label} in {part}.")
            elif not any(r["target"] == index for r in groups[part]):
                raise ValueError(f"Need class {label} in {part}.")
    if dataset == "ptbxl":
        for i in range(5):
            for value in (0,1):
                if len({r["subject"] for r in groups["decision"] if r["target"][i] == value}) < 10:
                    raise ValueError("Need ten patients per outcome and label in the decision partition.")
    return groups, counts


def baseline(dataset, rate, arch):
    if dataset == "ptbxl":
        name = key(arch, rate, "waveform", 42)
        sha = read(ROOT / "lock.json")["checkpoints"][name]
        model, meta = load_bundle(ROOT, name, sha)
        return model, sha, meta["temperature"], meta["thresholds"]
    root = Path("runs/mitbih/benchmark-v1/fitted")
    sha = read(root / "lock.json")["artifacts"]["42"]["checkpoint.pth"]
    checkpoint = load_predictor(root / "seed-42/checkpoint.pth", dataset=dataset).checkpoint
    if checkpoint.checkpoint_sha256 != sha:
        raise ValueError("Reference checkpoint changed")
    return checkpoint.model, sha, checkpoint.metadata["calibration"]["parameters"]["temperature"], {}


def experiment(groups, counts, original, dataset, directory, identity, device):
    model, sha, temperature, thresholds = original
    labels = list(LABELS[dataset])
    multi = dataset == "ptbxl"
    seed_runtime(42, threads=2, device=device)
    model.to(device)
    candidate = copy.deepcopy(model)
    # A deep copy loses the contiguous cuDNN weight buffer.
    for layer in candidate.modules():
        if isinstance(layer, nn.LSTM):
            layer.flatten_parameters()
    observed = {"training_batches": 0, "largest_batch": 0}
    def observe(module, inputs):
        if not module.training:
            return
        wave = inputs[0]
        if wave.device != device or any(p.device != device for p in module.parameters()):
            raise RuntimeError("Model and training inputs must be on the selected device")
        observed.update(training_batches=observed["training_batches"]+1,
                        largest_batch=max(observed["largest_batch"],len(wave)),
                        device=str(wave.device),precision=str(wave.dtype))
    handle = candidate.register_forward_pre_hook(observe)
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats(device)
    optimizer = torch.optim.Adam(candidate.parameters(), lr=1e-4)
    criterion = nn.BCEWithLogitsLoss() if multi else nn.CrossEntropyLoss()
    plan = dict(version=2, baseline=sha, snapshot=identity, patients=counts, epochs=2, seed=42, lr=.0001,
                primary="test log loss", device=str(device), batch=32, selection="minimum selection loss")
    directory.mkdir(parents=True, exist_ok=False)
    write_once(directory / "protocol.json", plan)

    def loader(part):
        members = groups[part]
        order = torch.randperm(len(members)) if part == "train" else torch.arange(len(members))
        for ids in order.split(32):
            batch = [members[i] for i in ids.tolist()]
            x = torch.from_numpy(np.stack([r["wave"] for r in batch]))
            y = torch.tensor([r["target"] for r in batch], dtype=torch.float if multi else torch.long)
            if multi:
                yield x, y, None, torch.tensor([r["mask"] for r in batch], dtype=torch.bool)
            else:
                yield x, y

    def measure(net, part):
        output = run_epoch(net, loader(part), criterion, device, collect=True)
        truth = output.targets.numpy()
        truth = truth.astype(bool) if multi else np.eye(len(labels), dtype=bool)[truth]
        subjects = np.array([r["subject"] for r in groups[part]])
        return output.logits.numpy().astype(float), truth, subjects

    history = []
    best = float("inf")
    for epoch in (1,2):
        training = run_epoch(candidate, loader("train"), criterion, device, optimizer=optimizer)
        loss = run_epoch(candidate, loader("selection"), criterion, device).loss
        history.append(dict(epoch=epoch, train_loss=training.loss, selection_loss=loss))
        if loss < best:
            best, selected = loss, copy.deepcopy(candidate.state_dict())
    handle.remove()
    if not observed["training_batches"]:
        raise RuntimeError("No training batches were observed")
    observed.update(torch=str(torch.__version__), cuda=torch.version.cuda, accumulation_steps=1,
                    deterministic=torch.are_deterministic_algorithms_enabled())
    if device.type == "cuda":
        observed.update(gpu=torch.cuda.get_device_name(device), peak_allocated_bytes=torch.cuda.max_memory_allocated(device))
    candidate.load_state_dict(selected)
    logits, truth, _ = measure(candidate, "calibration")
    fitted, _ = fit_temperature(logits, truth, np.ones_like(truth), multi)
    cutoffs = {}
    if multi:
        logits, truth, patients = measure(candidate, "decision")
        cutoffs, _ = fit_thresholds(labels, truth, probabilities(logits, fitted, True), patients)
    path = directory / "candidate.pth"
    torch.save(dict(weights={k:v.cpu() for k,v in selected.items()}, plan=plan, labels=labels,
                    history=history, temperature=fitted, thresholds=cutoffs, promotion="requires_review"), path)
    lock = dict(candidate=digest_file(path), reference=sha, protocol=digest_json(plan))
    write_once(directory / "lock.json", lock)
    results = {}
    for name, net, temp, policy in (("original", model, temperature, thresholds), ("candidate", candidate, fitted, cutoffs)):
        logits, truth, patients = measure(net, "test")
        scores = probabilities(logits, temp, multi)
        decisions = scores >= np.array([policy[k] for k in labels]) if multi else np.eye(5, dtype=bool)[scores.argmax(1)]
        results[name] = dict(classification=discrimination(labels, truth, scores, decisions, patients, multi),
                             calibration=probability_metrics(labels, truth, scores, np.ones_like(truth), multi, 15),
                             coverage=float(decisions.any(1).mean()))
    write_once(directory / "report.json", dict(lock=lock, results=results, protocol=plan, runtime=observed,
               selected_epoch=min(history,key=lambda x:x["selection_loss"])["epoch"],promotion="requires_review"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dataset", choices=("ptbxl", "mitbih"), required=True)
    parser.add_argument("--rate", required=True, type=int)
    parser.add_argument("--arch", choices=ARCHS, default="transformer")
    parser.add_argument("--device", default="auto")
    args = parser.parse_args()
    authorize(PRIVATE, "curator", os.environ.get("ECG_CURATOR_KEY"))
    if args.rate not in ((100,500) if args.dataset == "ptbxl" else (360,)):
        parser.error("Invalid rate for dataset")
    run(args.snapshot,args.output,args.dataset,args.rate,args.arch,args.device,(PRIVATE/"curator.key").read_bytes())


def run(directory,output,dataset,rate,arch,device_name,key,check=None):
    snapshot = read(directory / "manifest.json")
    recipe = snapshot["recipe"]
    signature = hmac.new(key, canonical_json(recipe), "sha256").hexdigest()
    if (not hmac.compare_digest(signature, snapshot["signature"]) or digest_json(recipe) != snapshot["snapshot_id"]
            or recipe["labels"] != {k:list(v) for k,v in LABELS.items()}):
        raise ValueError("Snapshot identity changed")
    groups, counts = eligible(recipe["rows"], dataset, rate)
    for group in groups.values():
        for row in group:
            sha = row["source"]["sha"]
            if not is_digest(sha):
                raise ValueError("Invalid file identity")
            row["wave"] = parse_original((directory / sha).read_bytes(), row["source"])
    device, _ = preflight(device_name)
    original = baseline(dataset,rate,arch)
    if check:
        check()
    experiment(groups, counts, original, dataset, output, snapshot["snapshot_id"], device)


if __name__ == "__main__":
    main()
