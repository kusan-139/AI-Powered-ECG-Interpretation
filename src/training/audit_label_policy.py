"""Summarize PTB-XL annotation policies without fitting or scoring a model."""

import argparse
import ast
import csv
import hashlib
import io
from collections import Counter
from pathlib import Path

from src.data.prepared import PreparedDataset
from src.utils.provenance import canonical_json, digest_file


def audit(prepared, raw_dir):
    if prepared.lineage["name"] != "ptbxl":
        raise ValueError("This audit requires PTB-XL.")
    statements = Path(raw_dir) / "scp_statements.csv"
    if digest_file(statements) != prepared.sources["scp_statements.csv"]:
        raise ValueError("SCP statement mapping differs from the prepared dataset.")
    labels = prepared.recipe["labels"]
    database_bytes = (Path(raw_dir) / "ptbxl_database.csv").read_bytes()
    if hashlib.sha256(database_bytes).hexdigest() != prepared.sources["ptbxl_database.csv"]:
        raise ValueError("SCP source metadata differs from the prepared dataset.")
    original = {
        f"ptbxl:{int(row['ecg_id'])}": ast.literal_eval(row["scp_codes"])
        for row in csv.DictReader(io.StringIO(database_bytes.decode("utf-8-sig")))
    }
    if set(original) != set(prepared.by_id):
        raise ValueError("Prepared examples differ from the SCP source metadata.")
    with statements.open(encoding="utf-8-sig", newline="") as stream:
        mapping = {
            row[""]: row["diagnostic_class"] for row in csv.DictReader(stream)
            if row["diagnostic"] in ("1", "1.0") and row["diagnostic_class"] in labels
        }
    summary = {}
    for scope in ("all", "train", "validation", "test"):
        present, positive, alphabetical, eligible = Counter(), Counter(), Counter(), Counter()
        rows = [row for row in prepared.by_id.values() if scope == "all" or row["partition"] == scope]
        excluded = Counter()
        multilabel = 0
        unmapped_nonzero = 0
        for row in rows:
            annotations = row["scp_codes"]
            if annotations != original[row["example_id"]]:
                raise ValueError(f"Original SCP statements changed for {row['example_id']}.")
            mapped = {mapping[code] for code in annotations if code in mapping}
            with_likelihood = {mapping[code] for code, likelihood in annotations.items() if code in mapping and likelihood > 0}
            if row["target"] != [int(label in mapped) for label in labels] or row["eligibility_mask"] != [bool(mapped)] * len(labels):
                raise ValueError(f"Prepared target or mask disagrees with source annotations: {row['example_id']}")
            if row["included"]:
                if not mapped:
                    raise ValueError("An unmapped ECG cannot enter fitting or evaluation.")
                eligible.update(mapped)
            else:
                excluded[row["exclusion_reason"]] += 1
            present.update(mapped)
            positive.update(with_likelihood)
            if mapped:
                alphabetical.update([min(mapped)])
            multilabel += len(mapped) > 1
            unmapped_nonzero += bool(mapped and not with_likelihood)
        summary[scope] = {
            "records": len(rows), "records_with_multiple_superclasses": multilabel,
            "no_superclass_if_zero_likelihood_removed": unmapped_nonzero,
            "excluded": dict(excluded), "class_counts": {
                "statement_present": dict(present), "positive_likelihood_only_sensitivity_check": dict(positive),
                "historical_alphabetical": dict(alphabetical), "eligible_statement_present": dict(eligible),
            },
        }
    return {"dataset": prepared.lineage, "policy": prepared.recipe["label_policy"], "counts": summary}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--raw-dir", type=Path, default=Path("data/ptbxl"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    prepared = PreparedDataset(args.prepared, raw_dir=args.raw_dir)
    with args.out.open("xb") as stream:
        stream.write(canonical_json(audit(prepared, args.raw_dir)))
    print(args.out)


if __name__ == "__main__":
    main()
