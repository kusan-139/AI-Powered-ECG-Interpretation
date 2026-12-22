"""Audit the trained bundles on official paired data and publish checkpoint-specific evidence."""
import argparse
import gzip
from pathlib import Path

import numpy as np
import torch

from src.study import attribution, context, evaluate, workflow
from src.study.device import preflight
from src.study.fusion import study_scope
from src.study.paired import LABELS5, load
from src.study.train import signals, write_once
from src.utils.provenance import canonical_json, digest_file, digest_json


def inputs(rows, meta):
    if not meta["workflow"]["fields"]:
        return None
    return torch.cat([workflow.encode(meta,{f:r["context"][f] for f in meta["workflow"]["fields"]})[1]
                      for r in rows])


def release(root, optional, device):
    manifest, paired = load()
    specs = workflow.selections(optional)
    test = [r for r in paired if r["fold"] == 10]
    y = np.asarray([r["target"] for r in test],bool)
    patients = np.array([r["patient_id"] for r in test])
    sha_by_name = {}
    replicates = {}
    for spec in specs:
        directory = root/spec.name
        sha = digest_file(directory/"checkpoint.pth")
        plan = evaluate.read(directory/"protocol.json")
        if (evaluate.read(directory/"identity.json") != dict(checkpoint=sha, protocol=digest_json(plan))
                or plan["dataset_id"] != manifest["dataset_id"] or plan["workflow"] != spec.descriptor()):
            raise ValueError("Checkpoint or training protocol changed")
        sha_by_name[spec.name] = sha
    write_once(root/("lock-with-optional.json" if optional else "lock-defaults.json"),sha_by_name)
    for rate in sorted({s.rate for s in specs}):
        waves = signals(test,rate)
        for spec in [s for s in specs if s.rate==rate]:
            directory = root/spec.name
            model, meta = workflow.load_checkpoint(directory/"checkpoint.pth",spec)
            sha = sha_by_name[spec.name]
            if meta["plan"] != digest_file(directory/"protocol.json"):
                raise ValueError("Wrong training plan")
            encoded = inputs(test,meta)
            logits = evaluate.infer(model.to(device),waves,encoded,device)
            scores = evaluate.probabilities(logits,meta["temperature"],True)
            decisions = scores >= [meta["thresholds"][label] for label in LABELS5]
            metrics = evaluate.metrics(y,scores,decisions,patients,True)
            replicates[spec] = evaluate.bootstrap(y,scores,patients)
            differences = {}
            for other in replicates:
                if other != spec and spec.architecture == other.architecture and (
                        spec.rate == other.rate or spec.mode == other.mode):
                    differences[other.name] = evaluate.intervals(replicates[spec]-replicates[other])
            slices = {k:evaluate.metrics(y[ix],scores[ix],decisions[ix],patients[ix])
                      for k,ix in evaluate.slices(test)}
            masked = {}
            for hidden in (("height",),("weight",),("height","weight")):
                if not set(hidden).issubset(spec.descriptor()["fields"]):
                    continue
                known = np.array([all(r["context"][f] is not None for f in hidden) for r in test])
                subset = [r for r,ok in zip(test,known) if ok]
                fixed = context.context_tensor(subset,meta["metadata_schema"],spec.mode,hide=hidden)
                alternate = evaluate.probabilities(evaluate.infer(model,waves[known],fixed,device),meta["temperature"],True)
                threshold = [meta["thresholds"][l] for l in LABELS5]
                masked["+".join(hidden)] = evaluate.metrics(y[known],alternate,alternate>=threshold,patients[known])
            plan = evaluate.read(directory/"protocol.json")
            dev = [r for r in paired if r["fold"]==9 and plan["roles"][r["patient_id"]]=="selection"][:64]
            dx = signals(dev,rate)
            dc = inputs(dev,meta)
            model.cpu()
            with study_scope():
                checks = {method:attribution.validate(model,meta,dev,dx,dc,method) for method in ("ig","cam")}
            path = directory/"test.jsonl.gz"
            stage = directory/"predictions.tmp"
            with stage.open("wb") as raw, gzip.GzipFile(filename="",mode="wb",fileobj=raw,mtime=0) as out:
                for i,r in enumerate(test):
                    row = {k:r[k] for k in ("ecg_id","patient_id","target","mask")}
                    row.update(logits=logits[i].tolist(),scores=scores[i].tolist(),decisions=decisions[i].tolist(),
                               checkpoint=sha, rate=rate, labels=LABELS5, thresholds=meta["thresholds"],
                               source_sha256=r["sources"][str(rate)]["dat"])
                    if encoded is not None:
                        row["encoded_context"] = encoded[i].tolist()
                    out.write(canonical_json(row)+b"\n")
            if path.exists() and digest_file(path)!=digest_file(stage):
                raise ValueError("Existing test predictions differ")
            stage.replace(path)
            report = dict(version=1,workflow=spec.descriptor(),config=list(spec.config),seed=42,checkpoint=sha,
                          predictions=digest_file(path),dataset_id=manifest["dataset_id"],metrics=metrics,
                          protocol=meta["plan"],cohort=manifest["coverage"]["test"],selected=meta["selected"],
                          intervals=evaluate.intervals(replicates[spec]),paired_differences=differences,
                          slices=slices,masked=masked,
                          epochs=len(meta["training"]), parameters=meta["parameters"],criterion=meta["criterion"],
                          attribution=checks,attribution_code=digest_file(Path(attribution.__file__)))
            write_once(directory/"report.json", report)
            write_once(directory/"release.json", dict(checkpoint=sha,report=digest_json(report)))
            print(spec.name, metrics["labelwise_accuracy"], flush=True)
        del waves


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=workflow.ROOT)
    p.add_argument("--research-metadata",action="store_true")
    p.add_argument("--device",default="auto")
    args=p.parse_args()
    torch.set_num_threads(2)
    release(args.root,args.research_metadata,preflight(args.device)[0])
