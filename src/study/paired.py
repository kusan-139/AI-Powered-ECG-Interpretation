"""Join two WFDB representations against the corrected, pinned release manifest."""
import csv
import hashlib
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import wfdb

from src.data.partitions import PTBXL_OFFICIAL_METADATA, ptbxl_partition
from src.data.signal_contract import LABELS, PTBXL_LEADS, normalize_waveform, signal_contract
from src.utils.provenance import canonical_json, digest_file, digest_json

RAW = Path("data/ptbxl")
BASE = Path("prepared/cd7689eb6bb99e9934d6b8e655d349178d27b8ddd27cf68af68abfa4761c1ab7")
PAIRED = Path("prepared/paired-v1")
FIELDS = ("age", "sex", "height", "weight")
RATES = (100, 500)
LABELS5 = list(LABELS["ptbxl"])


def contract(rate):
    if rate not in RATES:
        raise ValueError("Expected native 100 or 500 Hz.")
    return dict(signal_contract("ptbxl", normalization="centered_mv"), sample_rate_hz=rate,
                window_samples=10 * rate, version="paired-centered-mv-v1")


def validate_header(header, base, rate):
    if (header.fs != rate or header.sig_len != rate * 10 or header.n_sig != 12
            or set(header.file_name) != {base.name + ".dat"} or header.fmt != ["16"] * 12
            or sorted(header.sig_name) != sorted(PTBXL_LEADS) or header.units != ["mV"] * 12
            or header.adc_gain != [1000.] * 12 or header.baseline != [0] * 12):
        raise ValueError("invalid_native_header")


def read_array(source, rate):
    data = (RAW / (source["path"] + ".dat")).read_bytes()
    if hashlib.sha256(data).hexdigest() != source["dat"]:
        raise ValueError("source_hash_mismatch")
    digital = np.frombuffer(data, dtype="<i2").reshape(10 * rate, 12)
    if np.any(digital == -32768):
        raise ValueError("nonfinite_signal")
    return digital[:, source["order"]].astype(np.float64) / 1000


def inspect_source(path, rate, hashes):
    base = RAW / path
    source = dict(path=path, rate=rate, samples=rate * 10, reason=None)
    try:
        if not path.startswith(f"records{rate}/"):
            raise ValueError("invalid_native_source")
        source.update(hea=hashes[path + ".hea"], dat=hashes[path + ".dat"])
        if digest_file(base.with_suffix(".hea")) != source["hea"]:
            raise ValueError("header_hash_mismatch")
        header = wfdb.rdheader(str(base))
        validate_header(header, base, rate)
        source["order"] = [header.sig_name.index(lead) for lead in PTBXL_LEADS]
        x = read_array(source, rate)
        source["physical_sha256"] = physical_hash(x)
        normalize_waveform(x, channels=PTBXL_LEADS, units=["mV"] * 12, rate=rate,
                           contract=contract(rate), input_mode="record")
    except (FileNotFoundError, KeyError):
        source["reason"] = "missing_native_source"
    except ValueError as exc:
        source["reason"] = str(exc)
    return source


def physical_hash(x):
    return hashlib.sha256(np.rint(np.asarray(x) * 1e6).astype("<i8").tobytes()).hexdigest()


def audit(rows):
    patients, ecgs = {}, set()
    for row in rows:
        part = ptbxl_partition(row["fold"])
        if (row["ecg_id"] in ecgs or row["partition"] != part
                or patients.setdefault(row["patient_id"], part) != part):
            raise ValueError("Duplicate ECG or patient leakage")
        ecgs.add(row["ecg_id"])
    result = {}
    for part in ("train", "validation", "test"):
        group = [r for r in rows if r["partition"] == part]
        eligible = [r for r in group if r["paired"]]
        result[part] = dict(records=len(group), paired=len(eligible),
                            patients=len({r["patient_id"] for r in eligible}),
                            coverage=len(eligible) / len(group) if group else None,
                            recorded={f: sum(r["context"][f] is not None for r in group) for f in FIELDS},
                            missing={f: sum(r["context"][f] is None for r in group) for f in FIELDS},
                            age_90plus=sum(r["context"]["age"] == 300 for r in group))
        for rate in RATES:
            reasons = Counter(r["sources"][str(rate)]["reason"] or
                              ("eligible" if any(r["target"]) else "no_label") for r in group)
            result[part][str(rate)] = dict(reasons, coverage=reasons["eligible"] / len(group) if group else None)
    return result


def load(path=PAIRED):
    manifest = json.loads((path / "dataset.json").read_bytes())
    if digest_json(manifest["recipe"]) != manifest["dataset_id"] or (
            digest_file(path / "examples.jsonl") != manifest["recipe"]["examples"]):
        raise ValueError("Paired dataset hash mismatch")
    with (path / "examples.jsonl").open() as stream:
        rows = [json.loads(line) for line in stream]
    if audit(rows) != manifest["coverage"]:
        raise ValueError("Membership changed")
    return manifest, [r for r in rows if r["paired"]]


def prepare():
    if (PAIRED / "dataset.json").exists():
        print(load()[0])
        return
    if (digest_file(BASE / "examples.jsonl") != "c64e6d98eaee2cd0a73893f4c8e3e0b99b7fd8e900c4ade4132a7e8b4ac052e8"
            or digest_file(RAW / "ptbxl_database.csv") != PTBXL_OFFICIAL_METADATA):
        raise ValueError("Expected verified PTB-XL v1.0.3 and corrected targets")
    with (BASE / "examples.jsonl").open() as stream:
        targets = {r["ecg_id"]: r for r in map(json.loads, stream)}
    hashes = {name: sha for sha, name in (s.split(maxsplit=1) for s in (RAW / "SHA256SUMS.txt").read_text().splitlines())}

    def pair(meta):
        ecg = meta["ecg_id"]
        row = targets[ecg]
        fold = int(meta["strat_fold"])
        if (str(int(float(meta["patient_id"]))) != row["patient_id"] or fold != row["strat_fold"]
                or meta["filename_lr"] != row["source_path"]):
            raise ValueError("Mismatched patient, ECG or fold")
        sources = {str(hz): inspect_source(meta[key], hz, hashes)
                   for hz, key in ((100, "filename_lr"), (500, "filename_hr"))}
        context = {f: float(meta[f]) if meta[f] else None for f in FIELDS}
        paired = any(row["target"]) and all(s["reason"] is None for s in sources.values())
        return dict(ecg_id=ecg, patient_id=row["patient_id"], partition=row["partition"], fold=fold,
                    target=row["target"], mask=row["eligibility_mask"], context=context, sources=sources, paired=paired)

    PAIRED.mkdir(exist_ok=True)
    rows = []
    with (RAW / "ptbxl_database.csv").open(encoding="utf-8-sig", newline="") as stream, ThreadPoolExecutor(6) as pool:
        for row in pool.map(pair, csv.DictReader(stream)):
            rows.append(row)
            if len(rows) % 2000 == 0:
                print(len(rows), flush=True)
    if len(rows) != len(targets):
        raise ValueError("Incomplete membership")
    coverage = audit(rows)
    if not all(s["paired"] for s in coverage.values()):
        raise ValueError(coverage)
    path = PAIRED / "examples.jsonl"
    with path.open("wb") as out:
        for row in rows:
            out.write(canonical_json(row) + b"\n")
    recipe = dict(release="1.0.3", labels=LABELS5, corrected_manifest=BASE.name,
                  metadata=PTBXL_OFFICIAL_METADATA, inventory=digest_file(RAW / "SHA256SUMS.txt"),
                  contracts={str(hz): contract(hz) for hz in RATES}, examples=digest_file(path),
                  split=digest_json([(r["ecg_id"], r["patient_id"], r["fold"], r["paired"]) for r in rows]),
                  code=digest_file(Path(__file__)))
    result = dict(dataset_id=digest_json(recipe), recipe=recipe, coverage=coverage)
    (PAIRED / "dataset.json").write_bytes(canonical_json(result))
    print(result["dataset_id"], coverage, flush=True)


if __name__ == "__main__":
    prepare()
