"""Immutable consented datasets with grouped partitions and official-source quarantine."""
import gzip
import hashlib
import hmac
import io
import json
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import wfdb

from api.waveform_upload import read_upload
from src.data.signal_contract import LABELS, UNIT_TO_MV, normalize_waveform, signal_contract
from src.study.feedback import records
from src.study.paired import PAIRED, contract, physical_hash
from src.utils.provenance import canonical_json, digest_file, digest_json

MIT = Path("prepared/285bac06e9c8addde651688a55a9e6f9f452396e58d556b671c131a889529abb")
PARTS = ("train", "selection", "calibration", "decision", "test")


def partition(subject):
    bucket = int(hashlib.sha256(("feedback-v1:" + subject).encode()).hexdigest(), 16) % 10
    return PARTS[0 if bucket < 6 else bucket-5]


def official_sources(datasets):
    known = {}
    if "ptbxl" in datasets:
        index = PAIRED / "examples.jsonl"
        metadata = json.loads((PAIRED / "dataset.json").read_bytes())
        if digest_file(index) != metadata["recipe"]["examples"]:
            raise ValueError("PTB-XL source index changed")
        with index.open() as stream:
            for row in map(json.loads, stream):
                for source in row["sources"].values():
                    if "physical_sha256" in source:
                        known[source["physical_sha256"]] = "ptbxl/" + row["partition"]
    if "mitbih" in datasets:
        file = MIT / "examples.jsonl.gz"
        recipe = json.loads((MIT / "dataset.json").read_bytes())
        if digest_file(file) != recipe["files"][file.name]:
            raise ValueError("MIT-BIH manifest changed")
        sources = json.loads((MIT / "sources.json").read_bytes())
        previous = None
        with gzip.open(file) as stream:
            for row in map(json.loads, stream):
                leads = row["acquisition"]["source_leads"]
                if set(leads) != {"MLII","V1"}:
                    continue
                recording = row["recording_id"]
                if previous != recording:
                    base = Path("data/mitbih") / recording
                    for ext in (".hea", ".dat"):
                        if digest_file(base.with_suffix(ext)) != sources[recording + ext]:
                            raise ValueError("MIT-BIH source changed")
                    signal = wfdb.rdrecord(str(base)).p_signal[:, [leads.index("MLII"), leads.index("V1")]]
                    previous = recording
                start, end = row["window_start"], row["window_end_exclusive"]
                if 0 <= start and end <= len(signal):
                    known[physical_hash(signal[start:end])] = "mitbih/" + row["partition"]
    return known


def parse_original(raw, data):
    if hashlib.sha256(raw).hexdigest() != data["sha"]:
        raise ValueError("Invalid source digest")
    info = data["input"]
    rate = info["sample_rate_hz"]
    wave = read_upload(io.BytesIO(raw), format_name=info["format"], rate=rate, mode=info["input_mode"], unit=info["units"][0])
    spec = contract(rate) if data["dataset"] == "ptbxl" else signal_contract("mitbih")
    names = [c.upper() for c in wave.channels]
    mv = np.asarray(wave.samples) * [UNIT_TO_MV[u] for u in wave.units]
    if physical_hash(mv[:, [names.index(c) for c in spec["channels"]]]) != data["physical_sha256"]:
        raise ValueError("Parsed ECG mismatch")
    return normalize_waveform(wave.samples, channels=wave.channels, units=wave.units, rate=rate,
                              contract=spec, input_mode=wave.input_mode)


def groups(items):
    # Union exact files, equivalent physical samples and independently verified cross-rate keys.
    parent = {}
    def find(k):
        while parent.setdefault(k, k) != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    for row in items:
        data = row["payload"]
        for kind, value in (("bytes", data["sha"]), ("physical", data["physical_sha256"]), ("ecg", row["recording"])):
            if value:
                parent[find((kind, value))] = find(row["id"])
    result = defaultdict(list)
    for row in items:
        result[find(row["id"])].append(row)
    return result.values()


def targets(dataset, labels):
    if dataset == "mitbih":
        if labels.get("beat") not in LABELS["mitbih"]:
            return None
        return LABELS["mitbih"].index(labels["beat"]), [True]
    mask = [labels.get(k) in ("present", "absent") for k in LABELS["ptbxl"]]
    if not any(mask):
        return None
    return [int(labels.get(k) == "present") for k in LABELS["ptbxl"]], mask


def curate(items, known, *, preview=False):
    accepted, quarantine = [], []
    for group in groups([r for r in items if r["action"] != "reject"]):
        ids = [r["id"] for r in group]
        subjects = {r["subject"] for r in group}
        recordings = {r["recording"] for r in group}
        datasets = {r["payload"]["dataset"] for r in group}
        overlap = {known[r["payload"]["physical_sha256"]] for r in group if r["payload"]["physical_sha256"] in known}
        reason = None
        if overlap:
            reason = "benchmark overlap " + ",".join(sorted(overlap))
        elif any(r["action"] != "approve" for r in group):
            reason = "pending or unresolved review"
        elif (not all(r["independent"] for r in group) or len(subjects) != 1 or None in subjects
              or len(recordings) != 1 or None in recordings or len(datasets) != 1):
            reason = "unverified patient, recording or source"
        elif any(r["payload"]["quality"]["status"] != "passed" for r in group):
            reason = "quality exclusion"
        merged = {}
        by_rate = {}
        for row in group:
            # Validate every contributing file even when another review supplies
            # the selected sample for this rate. Previews never create snapshots.
            if not preview and not reason:
                parse_original(row["raw"], row["payload"])
            for label, value in row["labels"].items():
                if value != "uncertain" and merged.setdefault(label, value) != value:
                    reason = "conflicting approved targets"
            data = row["payload"]
            rate = int(data["input"]["sample_rate_hz"])
            if rate in by_rate and by_rate[rate]["payload"]["physical_sha256"] != data["physical_sha256"]:
                reason = "different waveforms for one recording and rate"
            by_rate[rate] = row
        dataset = group[0]["payload"]["dataset"]
        target = targets(dataset, merged)
        if reason or target is None:
            quarantine.append(dict(reviews=ids, reason=reason or "no explicitly reviewed target"))
            continue
        subject = group[0]["subject"]
        for rate, row in by_rate.items():
            payload = row["payload"]
            accepted.append(dict(subject=subject, recording=row["recording"], partition=partition(subject),
                                 reviews=ids, review_versions=[r["seq"] for r in group], dataset=dataset,
                                 target=target[0], mask=target[1], rate=rate, source=payload,
                                 original_predictions=[r["payload"]["request_id"] for r in group]))
    return accepted, quarantine


def snapshot(root, directory, *, approved=None, signing_key=None):
    items = list(records(root)) if approved is None else approved
    if approved is not None and not signing_key:
        raise ValueError("Missing private training key")
    known = official_sources({r["payload"]["dataset"] for r in items})
    accepted, quarantine = curate(items, known)
    recipe = dict(version=1, labels=LABELS, policy="feedback-v1 patient hash 60/10/10/10/10",
                  rows=accepted, quarantine=quarantine, official_index=digest_json(known))
    manifest = dict(snapshot_id=digest_json(recipe), recipe=recipe)
    key = signing_key or (root / "curator.key").read_bytes()
    manifest["signature"] = hmac.new(key, canonical_json(recipe), "sha256").hexdigest()
    directory = Path(directory)
    if directory.exists():
        raise FileExistsError(directory)
    directory.parent.mkdir(parents=True, exist_ok=True)
    raw = {r["payload"]["sha"]: r["raw"] for r in items}
    with TemporaryDirectory(dir=directory.parent) as temp:
        stage = Path(temp) / "snapshot"
        stage.mkdir()
        for row in accepted:
            sha = row["source"]["sha"]
            (stage / sha).write_bytes(raw[sha])
        (stage / "manifest.json").write_bytes(canonical_json(manifest))
        stage.rename(directory)
    print(manifest["snapshot_id"], "eligible", len(accepted), "quarantined", len(quarantine))
    return manifest
