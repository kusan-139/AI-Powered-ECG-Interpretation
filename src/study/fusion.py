"""Standalone patient-matched fusion experiment. Never change the serving registry on disk."""
import csv
import gzip
import io
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch

from src.study import context, evaluate, models, train
from src.study.device import preflight
from src.study.models import ARCHS, key
from src.study.paired import LABELS5, RATES, load
from src.study.smoke import BATCH, verify_batch
from src.study.train import SEEDS, signals, write_once
from src.training.benchmark_metrics import probabilities
from src.training.trainer import run_epoch, seed_runtime
from src.utils.provenance import canonical_json, digest_file, digest_json

OLD = Path("runs/ptbxl/paired-v1")
OUT = Path("runs/ptbxl/fusion-v2")
MODES = ("age_sex", "height", "weight", "both", "estimated")
CONFIGS = [(a, r, m) for r in RATES for a in ARCHS for m in MODES]
PAIRS = [(a, r) for r in RATES for a in ARCHS]
INDEX_SHA = "4f59a015b9c6d3e55bab21016fdcf2344e9e5062a267da33d92ee03e62459960"
read = evaluate.read


def status(stage, **details):
    data = dict(stage=stage, updated=datetime.now(timezone.utc).isoformat(), pid=os.getpid(),
                fitted=len(list(OUT.glob("*/identity.json"))), total=len(CONFIGS)*len(SEEDS), **details)
    temp = OUT / "status.tmp"
    temp.write_bytes(canonical_json(data))
    temp.replace(OUT / "status.json")
    print(data, flush=True)


@contextmanager
def study_scope():
    # Process-local extension of the frozen v1 classifier's configuration allowlist.
    # Bind the original trainer to a new output directory. Do not mutate its shared list.
    original, previous = models.CONFIGS, train.ROOT
    models.CONFIGS = list(dict.fromkeys(original + CONFIGS))
    train.ROOT = OUT
    try:
        yield
    finally:
        models.CONFIGS, train.ROOT = original, previous


def plan_for(manifest, rows, gpu):
    old = read(OLD / "protocol.json")
    if old != train.protocol(manifest, rows) or digest_file(OLD / "reports.json") != INDEX_SHA:
        raise ValueError("Reference protocol or report index changed")
    if read(OLD / "reports.json")["lock"] != digest_file(OLD / "lock.json"):
        raise ValueError("Reference lock changed")
    return dict(version=2, dataset_id=manifest["dataset_id"], roles=old["roles"],
                reference=INDEX_SHA, training_code=old["code"], runner=digest_file(Path(__file__)),
                scoring=digest_file(Path(evaluate.__file__)), configs=[list(c) for c in CONFIGS],
                seeds=list(SEEDS), primary=42, epochs=old["epochs"], lr=old["lr"], optimizer=old["optimizer"],
                physical_batch=old["physical_batch"], effective_batch=64, precision="float32",
                torch=gpu["torch"], cuda=gpu["cuda"], device=gpu["device"],
                selection=old["selection"], calibration=old["calibration"],
                masking="independent 25% height and weight during training", imputation=old["imputation"],
                winner="highest mean labelwise accuracy over both seeds on fold-9 selection patients, "
                       "then exact match, then listed order. One winner per pair and a pooled secondary winner.",
                mode_order=list(MODES), metrics=["labelwise_accuracy", "exact_match_accuracy"],
                bootstrap=dict(unit="patient", draws=500, seed=808, interval="percentile 95%"),
                scope="Exploratory extension. Fold 10 was evaluated previously in paired-v1.")


def smoke(rows, device):
    examples = [r for r in rows if r["partition"] == "train"][:64]
    y = torch.tensor([r["target"] for r in examples], dtype=torch.float32)
    ctx = context.context_tensor(examples, context.scale(rows), "both")
    steps = []
    for rate in RATES:
        x = signals(examples, rate)
        for arch in ARCHS:
            seed_runtime(42, threads=2, device=device)
            torch.cuda.reset_peak_memory_stats(device)
            model = models.Classifier(arch, rate, "both").to(device)
            model.register_forward_pre_hook(verify_batch)
            opt = torch.optim.Adam(model.parameters(), lr=.001)
            before = model.context[0].weight.detach().clone()
            batches = train.batches(x, y, ctx, torch.arange(64), BATCH[rate])
            run = run_epoch(model, batches, torch.nn.BCEWithLogitsLoss(), device, optimizer=opt,
                            accumulation_steps=64//BATCH[rate])
            if run.optimizer_steps != 1 or torch.equal(before, model.context[0].weight):
                raise RuntimeError("Metadata branch failed GPU optimizer check")
            steps.append(dict(architecture=arch, rate=rate, batch=BATCH[rate], accumulation=64//BATCH[rate],
                              loss=run.loss, peak_bytes=torch.cuda.max_memory_allocated(device),
                              device=str(model.head.weight.device)))
    return steps


def score(model, meta, rows, x, estimates, device):
    ctx = context.context_tensor(rows, meta["metadata_schema"], meta["config"][2], estimates)
    logits = evaluate.infer(model.to(device), x, ctx, device)
    scores = probabilities(logits, meta["temperature"], True)
    flags = scores >= np.array([meta["thresholds"][k] for k in LABELS5])
    return logits, scores, flags, ctx


def correct(y, flags):
    match = y == flags
    return np.column_stack((match.mean(1), match.all(1)))


def choose(validation):
    def best(pairs):
        def rank(mode):
            data = [validation[key(a,r,mode,s)] for a,r in pairs for s in SEEDS]
            return tuple(sum(v[k] for v in data) for k in ("labels_correct", "exact_correct"))
        return max(MODES, key=rank)
    return dict(by_pair={f"{a}-{r}":best([(a,r)]) for a,r in PAIRS}, common=best(PAIRS))


def fit(manifest, rows, plan, device):
    indices = [i for i,r in enumerate(rows) if plan["roles"].get(r["patient_id"]) == "selection"]
    dev = [rows[i] for i in indices]
    if not dev or any(row["fold"] != 9 for row in dev) or any(row["fold"] == 10 for row in rows):
        raise ValueError("Non-development data in selection or test leakage")
    y = np.array([row["target"] for row in dev], bool)
    validation, hashes, regressors = {}, {}, {}
    for rate in RATES:
        status("loading training and development ECGs", rate=rate)
        x = signals(rows, rate)
        xdev = x[indices]
        seed_runtime(42, threads=2, device=device)
        estimates, params = context.regression(rows, x, device)
        directory = OUT / str(rate)
        directory.mkdir(exist_ok=True)
        write_once(directory / "regressors.json", params)
        oof = {r["ecg_id"]:{f:v[i].tolist() for f,v in estimates.items()}
               for i,r in enumerate(rows) if r["partition"] == "train"}
        write_once(directory / "oof.json", oof)
        regressors[str(rate)] = dict(parameters=digest_json(params), training_predictions=digest_json(oof))
        dev_est = {f:v[indices] for f,v in estimates.items()}
        for a in ARCHS:
            for mode in MODES:
                config = (a,rate,mode)
                for seed in SEEDS:
                    name = key(*config, seed)
                    status("training and calibration", candidate=name)
                    train.train_one(config, seed, rows, x, estimates, manifest, plan, device)
                    sha = read(OUT/name/"identity.json")["checkpoint"]
                    model, meta = evaluate.load_bundle(OUT, name, sha)
                    if (meta["plan"] != digest_json(plan) or meta["dataset_id"] != manifest["dataset_id"]
                            or meta["runtime"]["device"] != str(device) or len(meta["training"]) != plan["epochs"]
                            or any(h["observations"] != manifest["coverage"]["train"]["paired"] for h in meta["training"])):
                        raise ValueError("Incomplete or mismatched fit " + name)
                    _, _, pred, _ = score(model, meta, dev, xdev, dev_est, device)
                    validation[name] = dict(labels_correct=int((y==pred).sum()),
                                            exact_correct=int((y==pred).all(1).sum()), ecgs=len(dev))
                    write_once(OUT/name/"validation.json", validation[name])
                    hashes[name] = sha
                    del model
        del x, xdev
    if len(hashes) != 60:
        raise ValueError("Missing trained candidates")
    return dict(protocol=digest_json(plan), checkpoints=hashes, regressors=regressors,
                validation=validation, winners=choose(validation))


def bootstrap_weights(patients):
    groups, ix = np.unique(patients, return_inverse=True)
    rng = np.random.default_rng(808)
    counts = rng.multinomial(len(groups), np.full(len(groups),1/len(groups)),500)[:,ix]
    return counts/counts.sum(1,keepdims=True)


def reference(name, rows, rate):
    sha = read(OLD/"lock.json")["checkpoints"][name]
    folder = OLD/name
    report = read(folder/"report.json")
    if (digest_json(report) != read(OLD/"reports.json")["reports"][name]
            or digest_file(folder/"checkpoint.pth") != sha or sha != report["checkpoint"]
            or digest_file(folder/"test.jsonl.gz") != report["predictions"]):
        raise ValueError("Waveform reference changed")
    decisions = []
    with gzip.open(folder/"test.jsonl.gz") as f:
        for rec,row in zip(map(json.loads,f),rows,strict=True):
            if (any(rec[k]!=row[k] for k in ("patient_id","ecg_id","target","mask")) or rec["checkpoint"]!=sha
                    or rec["source_sha256"]!=row["sources"][str(rate)]["dat"] or rec["labels"]!=LABELS5):
                raise ValueError("Inconsistent reference pairing")
            decisions.append(rec["decisions"])
    return sha, np.asarray(decisions, bool)


def save_predictions(name, rows, meta, sha, outputs):
    logits, scores, flags, ctx = outputs
    rate = meta["config"][1]
    path = OUT/name/"test.jsonl.gz"
    stream = io.BytesIO()
    with gzip.GzipFile(fileobj=stream, mode="wb", mtime=0) as out:
        for i,r in enumerate(rows):
            record = {k:r[k] for k in ("patient_id","ecg_id","target","mask")}
            record.update(rate=rate, labels=LABELS5, checkpoint=sha, logits=logits[i].tolist(),
                          scores=scores[i].tolist(), decisions=flags[i].tolist(), thresholds=meta["thresholds"],
                          source_sha256=r["sources"][str(rate)]["dat"], encoded_context=ctx[i].tolist())
            out.write(canonical_json(record)+b"\n")
    data = stream.getvalue()
    if path.exists() and path.read_bytes()!=data:
        raise ValueError("Refusing to replace existing predictions")
    if not path.exists():
        temp = path.with_suffix(".tmp")
        temp.write_bytes(data)
        temp.rename(path)
    return digest_file(path)


def compare(y, baseline, fusion, weights):
    left, right = correct(y, baseline), correct(y, fusion)
    diff = right-left
    ci = np.quantile(weights@diff*100, [.025,.975], axis=0)
    result = {}
    for i,k in enumerate(("labelwise", "exact")):
        result.update({k+"_before_pct":float(left[:,i].mean()*100), k+"_after_pct":float(right[:,i].mean()*100),
                       k+"_change_pp":float(diff[:,i].mean()*100), k+"_low_pp":float(ci[0,i]),
                       k+"_high_pp":float(ci[1,i])})
    return result


def test(manifest, rows, lock, device):
    if any(r["fold"] != 10 or not all(r["mask"]) for r in rows):
        raise ValueError("Invalid test cohort")
    patients = np.array([r["patient_id"] for r in rows])
    y = np.array([r["target"] for r in rows], bool)
    weights = bootstrap_weights(patients)
    winners = lock["winners"]
    results, reports = [], {}
    for rate in RATES:
        status("scoring frozen selections", rate=rate)
        x = signals(rows, rate)
        folder = OUT / str(rate)
        if digest_file(folder/"regressors.json") != lock["regressors"][str(rate)]["parameters"]:
            raise ValueError("Changed imputer")
        previous = evaluate.ROOT
        try:
            evaluate.ROOT = folder
            estimates, errors = evaluate.regression_test(rows, x)
            write_once(folder/"regression-test.json", errors)
        finally:
            evaluate.ROOT = previous
        for a in ARCHS:
            winner = winners["by_pair"][f"{a}-{rate}"]
            for seed in SEEDS:
                base_name = key(a,rate,"waveform",seed)
                base_sha, base = reference(base_name, rows, rate)
                for mode in dict.fromkeys([winner, winners["common"]]):
                    name = key(a,rate,mode,seed)
                    sha = lock["checkpoints"][name]
                    model, meta = evaluate.load_bundle(OUT, name, sha)
                    outputs = score(model, meta, rows, x, estimates, device)
                    pred_sha = save_predictions(name, rows, meta, sha, outputs)
                    summary = evaluate.metrics(y,outputs[1],outputs[2],patients,True)
                    row = dict(architecture=a,rate=rate,seed=seed,mode=mode,pair_winner=mode==winner,
                               common_winner=mode==winners["common"],ecgs=len(rows),patients=len(set(patients)),
                               **compare(y,base,outputs[2],weights),baseline_sha256=base_sha,checkpoint_sha256=sha)
                    report = dict(version=2, lock=digest_json(lock), predictions=pred_sha, comparison=row,
                                  metrics=summary, cohort=manifest["coverage"]["test"], selected_epoch=meta["selected"])
                    write_once(OUT/name/"report.json",report)
                    reports[name] = digest_json(report)
                    results.append(row)
                    print(name, row["labelwise_change_pp"], row["exact_change_pp"], flush=True)
        del x
    for prefix in ("pair","common"):
        table = io.StringIO(newline="")
        writer = csv.DictWriter(table,fieldnames=list(results[0]))
        writer.writeheader()
        selected = [r for r in results if r[prefix+"_winner"]]
        if len(selected)!=12:
            raise ValueError("Incomplete comparison")
        writer.writerows(selected)
        path = OUT/(prefix+"-accuracy.csv")
        data = table.getvalue().encode()
        if path.exists() and path.read_bytes()!=data:
            raise ValueError("Existing comparison changed")
        temp = path.with_suffix(".tmp")
        temp.write_bytes(data)
        temp.replace(path)
    write_once(OUT/"results.json",dict(lock=digest_json(lock),winners=winners,results=results,reports=reports))


def main():
    if (OUT/"results.json").exists():
        print("Already completed", OUT)
        return
    status("preflight")
    device,gpu = preflight()
    manifest, paired = load()
    rows = [r for r in paired if r["partition"]!="test"]
    plan = plan_for(manifest, rows, gpu)
    write_once(OUT/"protocol.json",plan)
    with study_scope():
        status("six fusion smoke checks")
        attempt = OUT/("smoke-"+str(os.getpid())+"-"+datetime.now().strftime("%Y%m%d%H%M%S")+".json")
        write_once(attempt,dict(gpu=gpu,steps=smoke(rows,device)))
        if not (OUT/"lock.json").exists():
            lock = fit(manifest,rows,plan,device)
            write_once(OUT/"lock.json",lock)
        lock = read(OUT/"lock.json")
        if (lock["protocol"]!=digest_json(plan) or lock["winners"]!=choose(lock["validation"])
                or len(lock["checkpoints"])!=60):
            raise ValueError("Invalid selection lock")
        for name,sha in lock["checkpoints"].items():
            if digest_file(OUT/name/"checkpoint.pth")!=sha:
                raise ValueError("Changed checkpoint "+name)
        status("frozen", winners=lock["winners"])
        test(manifest,[r for r in paired if r["partition"]=="test"],lock,device)
    status("complete",results_sha256=digest_file(OUT/"results.json"))


if __name__ == "__main__":
    import msvcrt
    OUT.mkdir(parents=True,exist_ok=True)
    with (OUT/"process.lock").open("a+b") as mutex:
        mutex.seek(0)
        msvcrt.locking(mutex.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            main()
        except BaseException as error:
            status("failed", reason=str(error), out_of_memory=isinstance(error,torch.cuda.OutOfMemoryError))
            raise
