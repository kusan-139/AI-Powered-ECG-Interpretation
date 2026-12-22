"""Canonical source coordinates and frozen ECG partition protocols."""

import json
import re
from collections import defaultdict
from pathlib import Path

from src.utils.provenance import digest_json


PARTITIONS = ("train", "validation", "test")
MITBIH_SUBJECT_ALIASES = {"202": "201"}
MITBIH_CATALOG_PATH = Path(__file__).with_name("mitbih_canonical.json")
MITBIH_CATALOG = json.loads(MITBIH_CATALOG_PATH.read_text(encoding="utf-8"))
# These assignments preserve the primary holdout established in Phase 2.
MITBIH_TEST = frozenset("103 105 117 119 122 207 209 213 215 231".split())
MITBIH_VALIDATION = frozenset("101 102 114 115 118 124 201 210 217 223 233".split())
MITBIH_DEVELOPMENT_FOLDS = 4
MITBIH_DEVELOPMENT_SEED = 42
PTBXL_OFFICIAL_METADATA = "7600de9c1b27d181d850b3c6038a35d7c3ddb6bb33b702e3a20252a6859d216b"


def mitbih_subject(record):
    if record not in MITBIH_CATALOG:
        raise ValueError(f"Unknown canonical MIT-BIH recording: {record}")
    return MITBIH_SUBJECT_ALIASES.get(record, record)


def mitbih_partition(record):
    subject = mitbih_subject(record)
    if subject in MITBIH_TEST:
        return "test"
    return "validation" if subject in MITBIH_VALIDATION else "train"


def ptbxl_partition(fold):
    if type(fold) is not int or not 1 <= fold <= 10:
        raise ValueError(f"Invalid PTB-XL strat_fold: {fold}")
    return "train" if fold <= 8 else PARTITIONS[fold - 8]


def verify_canonical_mitbih_sources(sources):
    for record, files in MITBIH_CATALOG.items():
        for suffix, expected in files.items():
            name = f"{record}.{suffix}"
            if sources.get(name) != expected:
                raise ValueError(f"MIT-BIH canonical release mismatch at {name}. Renamed or derived files are ineligible.")


def verify_mitbih_subject_metadata(headers):
    """Cross-check the documented same-subject pair against the source tape IDs."""
    tapes = defaultdict(set)
    for record, header in headers.items():
        match = re.match(r"^\s*-?\d+\s+[MF]\s+(\d+)\b", header.comments[0]) if header.comments else None
        if match:
            tapes[match[1]].add(record)
    repeated = {frozenset(group) for group in tapes.values() if len(group) > 1}
    if repeated != {frozenset(("201", "202"))}:
        raise ValueError(f"MIT-BIH source tape IDs disagree with the documented subject mapping: {repeated}")


def development_assignments():
    subjects = {mitbih_subject(record) for record in MITBIH_CATALOG if mitbih_partition(record) == "train"}
    ordered = sorted(subjects, key=lambda subject: digest_json([MITBIH_DEVELOPMENT_SEED, subject]))
    return [sorted(ordered[index::MITBIH_DEVELOPMENT_FOLDS]) for index in range(MITBIH_DEVELOPMENT_FOLDS)]


class PartitionAudit:
    """Validate manifest membership and source coordinates independently of waveform hashes."""

    def __init__(self, dataset):
        self.dataset = dataset
        self.groups = {}
        self.centers = set()
        self.intervals = defaultdict(list)
        self.records = {}

    def add(self, row):
        partition = row["partition"]
        if partition not in PARTITIONS:
            raise ValueError(f"Invalid partition: {partition}")
        if self.dataset == "ptbxl":
            group = row["patient_id"]
            if partition != ptbxl_partition(row["strat_fold"]):
                raise ValueError(f"PTB-XL ECG {row['ecg_id']} is outside its official fold partition.")
        else:
            source = row["canonical_recording_id"]
            record = row["recording_id"]
            group = row["subject_id"]
            if group != mitbih_subject(source) or group != mitbih_subject(record):
                raise ValueError(f"MIT-BIH subject identity mismatch for {record}.")
            if self.records.setdefault(record, partition) != partition:
                raise ValueError(f"MIT-BIH recording {record} appears in more than one partition.")
            if row["included"]:
                center = row["source_center"]
                start = row["source_start"]
                end = row["source_end_exclusive"]
                offset = row["source_offset_samples"]
                if not (
                    0 <= start <= center < end
                    and center == row["beat_center"] + offset
                    and start == row["window_start"] + offset
                    and end == row["window_end_exclusive"] + offset
                ):
                    raise ValueError(f"Invalid canonical window coordinates for {row['example_id']}.")
                if (source, center) in self.centers:
                    raise ValueError(f"Repeated canonical source-center pair: {source}/{center}.")
                self.centers.add((source, center))
                self.intervals[source].append((start, end, partition))
        if self.groups.setdefault(group, partition) != partition:
            raise ValueError(f"Patient/subject {group} appears in more than one partition.")

    def finish(self):
        for source, intervals in self.intervals.items():
            end_by_partition = {}
            for start, end, part in sorted(intervals):
                if any(previous_end > start for other, previous_end in end_by_partition.items() if other != part):
                    raise ValueError(f"MIT-BIH source windows overlap across partitions in recording {source}.")
                end_by_partition[part] = max(end, end_by_partition.get(part, 0))
