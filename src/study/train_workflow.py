"""Fit the configured seed-42 PTB-XL workflow using official patient partitions."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import torch

from src.study import train, workflow
from src.study.device import preflight
from src.study.fusion import study_scope
from src.study.paired import load
from src.utils.provenance import digest_file, digest_json


def fit(args):
    if (args.architecture is None) != (args.rate is None):
        raise ValueError("Specify both --architecture and --rate, or omit both to train all defaults.")
    if args.architecture:
        chosen = workflow.select(args.architecture,args.rate,"weight" if args.research_metadata else None)
        if args.research_metadata and (args.architecture,args.rate) not in workflow.OPTIONAL:
            raise ValueError("Research opt-in is only supported for bilstm at 500 Hz.")
        selections = [chosen]
    else:
        selections = workflow.selections(args.research_metadata)
    device, _ = preflight(args.device)
    manifest, paired = load()
    rows = [r for r in paired if r["partition"] != "test"]
    base = train.protocol(manifest,rows)
    root = args.output
    root.mkdir(parents=True,exist_ok=True)
    for rate in sorted({s.rate for s in selections}):
        batch = [s for s in selections if s.rate==rate]
        pending = []
        for spec in batch:
            path = root/spec.name
            if (path/"identity.json").exists():
                import json
                identity = json.loads((path/"identity.json").read_bytes())
                if (identity["checkpoint"] != digest_file(path/"checkpoint.pth")
                        or identity["protocol"] != digest_file(path/"protocol.json")):
                    raise ValueError("Checkpoint integrity check failed")
                workflow.load_checkpoint(path/"checkpoint.pth",spec)
            else:
                pending.append(spec)
        if not pending:
            continue
        waves = train.signals(rows,rate)
        for spec in pending:
            output = root/spec.name
            output.mkdir(exist_ok=True)
            plan = dict(base, configs=[list(spec.config)], seeds=[42], workflow=spec.descriptor(),
                        fusion="independent 25% masking of enabled height/weight inputs",
                        imputation="none", runner=digest_file(Path(__file__)), policy=digest_file(Path(workflow.__file__)))
            train.write_once(output/"protocol.json",plan)
            with TemporaryDirectory(dir=output) as tmp, study_scope():
                train.ROOT = Path(tmp)
                # This trainer fits scales on folds 1–8 and accepts precomputed estimates only for mode estimated.
                train.train_one(spec.config,42,rows,waves,None,manifest,plan,device)
                payload = torch.load(Path(tmp)/spec.name/"checkpoint.pth",map_location="cpu",weights_only=True)
                payload["metadata"]["workflow"] = spec.descriptor()
                workflow.validate(payload["metadata"],spec)
                stage = Path(tmp)/"bundle.pth"
                torch.save(payload,stage)
                stage.replace(output/"checkpoint.pth")
            train.write_once(output/"identity.json",dict(checkpoint=digest_file(output/"checkpoint.pth"),
                                                        protocol=digest_json(plan)))
        del waves


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--architecture", choices=("transformer","bilstm","resnet1d"))
    parser.add_argument("--rate", type=int, choices=(100,500))
    parser.add_argument("--research-metadata", action="store_true",
                        help="Explicitly include the optional 500 Hz BiLSTM weight checkpoint.")
    parser.add_argument("--device",default="auto")
    parser.add_argument("--output",type=Path,default=workflow.ROOT)
    try:
        fit(parser.parse_args())
    except torch.cuda.OutOfMemoryError as exc:
        raise SystemExit(f"GPU memory exhausted. Free GPU memory and repeat to resume completed fits. {exc}")
