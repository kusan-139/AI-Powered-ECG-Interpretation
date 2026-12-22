"""Read verified prepared waveforms and targets without touching historical caches."""

import csv
import gzip
import hashlib
import io
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import torch
import wfdb
from torch.utils.data import Dataset

from src.data.prepare import PARTITIONS, _relative_file, example_manifest, ptbxl_native_waveform, verify_prepared
from src.data.partitions import PTBXL_OFFICIAL_METADATA, PartitionAudit, mitbih_partition
from src.data.signal_contract import digital_to_physical, normalize_waveform
from src.utils.provenance import digest_file


class PreparedDataset:
    def __init__(self, path, *, raw_dir=None):
        self.path = Path(path)
        self.metadata, self.split = verify_prepared(self.path)
        self.recipe = self.metadata["recipe"]
        self.multilabel = self.recipe["dataset"] == "ptbxl"
        self.raw_dir = Path(raw_dir).resolve(strict=True) if raw_dir is not None else None
        self.sources = json.loads((self.path / "sources.json").read_bytes())
        official_rows = None
        if self.recipe["official_ptbxl_metadata"] and self.raw_dir is not None:
            raw_metadata = (self.raw_dir / "ptbxl_database.csv").read_bytes()
            if hashlib.sha256(raw_metadata).hexdigest() != PTBXL_OFFICIAL_METADATA:
                raise ValueError("PTB-XL release metadata differs from the verified official source.")
            official_rows = {
                row["ecg_id"]: (str(int(float(row["patient_id"]))), int(row["strat_fold"]), row["filename_lr"])
                for row in csv.DictReader(io.StringIO(raw_metadata.decode("utf-8-sig")))
            }
        self.rows = {part: [] for part in PARTITIONS}
        self.by_id = {}
        groups = {part: set(self.split["assignments"][part]) for part in PARTITIONS}
        audit = PartitionAudit(self.recipe["dataset"])
        self.manifest_path = example_manifest(self.path, self.recipe["dataset"])
        opener = open if self.multilabel else gzip.open
        with opener(self.manifest_path, "rt", encoding="utf-8") as manifest:
            for line in manifest:
                row = json.loads(line)
                identifier = row["example_id"]
                if identifier in self.by_id or row["dataset_id"] != self.metadata["dataset_id"]:
                    raise ValueError(f"Duplicate or incompatible manifest example: {identifier}")
                if official_rows is not None and (
                    identifier != f"ptbxl:{row['ecg_id']}"
                    or official_rows.pop(row["ecg_id"], None) != (row["patient_id"], row["strat_fold"], row["source_path"])
                ):
                    raise ValueError(f"PTB-XL manifest differs from official release membership: {identifier}")
                part = row["partition"]
                group = row.get("subject_id", row.get("patient_id"))
                if part not in groups or group not in groups[part]:
                    raise ValueError(f"Example partition conflicts with the split manifest: {identifier}")
                audit.add(row)
                if not self.multilabel and (
                    row["source_path"] != row["recording_id"]
                    or row["canonical_recording_id"] != row["recording_id"]
                    or row["source_offset_samples"] != 0
                    or part != mitbih_partition(row["recording_id"])
                ):
                    raise ValueError(f"MIT-BIH example differs from the frozen canonical protocol: {identifier}")
                self.by_id[identifier] = row
                if row["included"]:
                    if self.multilabel and (
                        len(row["eligibility_mask"]) != len(self.recipe["labels"])
                        or not all(row["eligibility_mask"])
                        or len(row["target"]) != len(self.recipe["labels"])
                        or not set(row["target"]) <= {0, 1}
                        or not any(row["target"])
                    ):
                        raise ValueError(f"PTB-XL eligible example has an invalid target or mask: {identifier}")
                    partition_rows = self.rows[part]
                    if row["cache_row"] is not None:
                        raise ValueError(f"Invalid waveform row for {identifier}")
                    partition_rows.append(row)
        if {part: len(rows) for part, rows in self.rows.items()} != self.split["counts"]:
            raise ValueError("Example counts do not match the split manifest.")
        if official_rows:
            raise ValueError("PTB-XL manifest is missing records from the official release.")
        audit.finish()

    @property
    def lineage(self):
        return {
            "name": self.recipe["dataset"],
            "version": self.recipe["dataset_version"],
            "dataset_id": self.metadata["dataset_id"],
            "split_sha256": self.metadata["files"]["split.json"],
            "examples_sha256": self.metadata["files"][self.manifest_path.name],
            "source_sha256": self.recipe["source_sha256"],
        }

    def partition(self, name):
        return PreparedPartition(self, name)

    def development_fold(self, fold, partition):
        if self.recipe["dataset"] != "mitbih" or partition not in ("train", "validation"):
            raise ValueError("MIT-BIH development folds expose train and validation only.")
        folds = self.split["development_folds"]
        if type(fold) is not int or not 1 <= fold <= len(folds):
            raise ValueError("Unknown MIT-BIH development fold.")
        subjects = set(folds[fold - 1][f"{partition}_subjects"])
        primary_train = self.partition("train")
        indices = [index for index, row in enumerate(primary_train.rows) if row["subject_id"] in subjects]
        return torch.utils.data.Subset(primary_train, indices)


class PreparedPartition(Dataset):
    def __init__(self, prepared, partition):
        self.rows = prepared.rows[partition]
        self.contract = prepared.recipe["preprocessing"]
        self.shape = (len(self.rows), len(self.contract["channels"]), self.contract["window_samples"])
        self.multilabel = prepared.multilabel
        self.raw_dir = prepared.raw_dir
        self.sources = prepared.sources
        if self.raw_dir is None:
            raise ValueError("Partition access requires raw_dir pointing to the verified native waveforms.")

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        row = self.rows[index]
        source = row["source_path"]
        base = _relative_file(self.raw_dir, source)
        meta = row["acquisition"]
        if self.multilabel:
            if digest_file(base.with_suffix(".hea")) != self.sources[source + ".hea"]:
                raise ValueError(f"PTB-XL source header changed: {base}. Rebuild the prepared bundle.")
            physical = ptbxl_native_waveform(base, meta, self.sources[source + ".dat"])
        else:
            paths = [base.with_suffix(extension) for extension in (".hea", ".dat")]
            stamps = tuple((path.stat().st_mtime_ns, path.stat().st_size) for path in paths)
            signal = _read_mitbih(base, self.sources[source + ".hea"], self.sources[source + ".dat"], stamps)
            digital = signal[row["window_start"]:row["window_end_exclusive"]]
            physical = digital_to_physical(digital, baseline=meta["baseline"], gain=meta["adc_gain"],
                                           missing_code=-2048)
        x = normalize_waveform(
            physical, channels=meta["source_leads"], units=meta["source_units"],
            rate=meta["sample_rate_hz"], contract=self.contract, input_mode=self.contract["input_mode"],
        )
        dtype = torch.float32 if self.multilabel else torch.long
        return torch.from_numpy(x), torch.tensor(row["target"], dtype=dtype), row["example_id"]


@lru_cache(maxsize=40)
def _read_mitbih(base, header_hash, waveform_hash, stamps):
    paths = [base.with_suffix(extension) for extension in (".hea", ".dat")]
    for path, expected in zip(paths, (header_hash, waveform_hash)):
        if digest_file(path) != expected:
            raise ValueError(f"MIT-BIH source changed: {path}. Rebuild the prepared bundle.")
    record = wfdb.rdrecord(str(base), physical=False, return_res=16)
    if record.fmt != ["212", "212"]:
        raise ValueError(f"Unexpected MIT-BIH waveform encoding for {base}.")
    if stamps != tuple((path.stat().st_mtime_ns, path.stat().st_size) for path in paths):
        raise ValueError(f"MIT-BIH source changed while reading {base}.")
    return record.d_signal
