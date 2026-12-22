"""Verify the completed metadata experiment from saved predictions and write the readable comparison."""
import csv
import gzip
import json

import numpy as np
from scipy.special import expit

from src.study import evaluate, fusion
from src.study.fusion_report import render_html
from src.study.fusion import MODES, OLD, OUT, PAIRS, RATES, SEEDS, key, read
from src.study.paired import LABELS5, load
from src.study.train import write_once
from src.utils.provenance import digest_file, digest_json

NAMES = {"transformer":"CNN + Transformer", "resnet1d":"ResNet1D", "bilstm":"CNN + BiLSTM"}
FIELDS = {"age_sex":"Age + sex", "height":"Age + sex + height", "weight":"Age + sex + weight",
          "both":"All four", "estimated":"All four, estimates"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_fits(manifest, paired, lock, plan):
    dev = [r for r in paired if r["partition"] != "test"]
    require(plan == fusion.plan_for(manifest, dev, plan), "Training plan changed")
    require(lock["protocol"] == digest_json(plan), "Protocol mismatch")
    train_ids = {r["ecg_id"] for r in dev if r["partition"]=="train"}
    ndev = sum(plan["roles"].get(r["patient_id"])=="selection" for r in dev)
    names = {key(*c,s) for c in fusion.CONFIGS for s in SEEDS}
    require(set(lock["checkpoints"]) == set(lock["validation"]) == names, "Missing configuration")
    for rate in RATES:
        group = lock["regressors"][str(rate)]
        folder = OUT/str(rate)
        require(group["parameters"] == digest_file(folder/"regressors.json")
                and group["training_predictions"] == digest_file(folder/"oof.json")
                and set(read(folder/"oof.json")) == train_ids, "Invalid imputer or out-of-fold membership")
    selected = {}
    with fusion.study_scope():
        for name,sha in lock["checkpoints"].items():
            _, meta = evaluate.load_bundle(OUT,name,sha)
            val = read(OUT/name/"validation.json")
            rate = meta["config"][1]
            require(read(OUT/name/"identity.json") == dict(checkpoint=sha,plan=lock["protocol"])
                    and meta["dataset_id"]==manifest["dataset_id"] and meta["dataset"]==manifest["recipe"]
                    and meta["plan"]==lock["protocol"] and meta["runtime"]["device"]==plan["device"]
                    and meta["runtime"]["deterministic_algorithms"] and meta["precision"]=="float32"
                    and meta["batch"]*meta["accumulation"]==64 and meta["batch"]==plan["physical_batch"][str(rate)]
                    and len(meta["training"])==plan["epochs"]
                    and all(h["steps"]==264 and h["observations"]==len(train_ids) for h in meta["training"])
                    and meta["selected"]==min(meta["training"], key=lambda h:h["selection_loss"])["epoch"]
                    and val==lock["validation"][name] and val["ecgs"]==ndev, "Training record mismatch "+name)
            selected[name] = meta
    require(fusion.choose(lock["validation"]) == lock["winners"], "Winner mismatch")
    return selected


def decisions(folder, rows, digest, sha, meta):
    path = folder/"test.jsonl.gz"
    require(digest_file(path)==digest, "Prediction file changed")
    with gzip.open(path) as f:
        saved = list(map(json.loads,f))
    rate = meta["config"][1]
    for entry,row in zip(saved,rows,strict=True):
        require(all(entry[k]==row[k] for k in ("patient_id","ecg_id","target","mask"))
                and entry["checkpoint"]==sha and entry["thresholds"]==meta["thresholds"]
                and entry["rate"]==rate and entry["source_sha256"]==row["sources"][str(rate)]["dat"]
                and entry["labels"]==LABELS5, "Prediction pairing failed")
    scores = np.array([r["scores"] for r in saved])
    predictions = np.array([r["decisions"] for r in saved],bool)
    logits = np.array([r["logits"] for r in saved])
    np.testing.assert_allclose(scores,expit(logits/meta["temperature"]),rtol=0,atol=1e-12)
    np.testing.assert_array_equal(predictions,scores >= [meta["thresholds"][k] for k in LABELS5])
    return predictions,scores


def verify_scores(lock, index, metadata, rows):
    winners = lock["winners"]
    expected = {key(a,r,m,s) for a,r in PAIRS for s in SEEDS
                for m in (winners["common"],winners["by_pair"][f"{a}-{r}"])}
    require(index["lock"] == digest_json(lock) and index["winners"]==winners
            and expected==set(index["reports"]) and len(expected)==len(index["results"]), "Incomplete test index")
    patients = np.array([row["patient_id"] for row in rows])
    y = np.array([row["target"] for row in rows],bool)
    weights = fusion.bootstrap_weights(patients)
    controls = {}
    for row in index["results"]:
        a,r,m,s = (row[k] for k in ("architecture","rate","mode","seed"))
        name = key(a,r,m,s)
        expected.remove(name)
        folder = OUT/name
        sha = lock["checkpoints"][name]
        report = read(folder/"report.json")
        require(report["comparison"]==row and report["lock"]==index["lock"]
                and digest_json(report)==index["reports"][name] and row["checkpoint_sha256"]==sha
                and row["pair_winner"]==(winners["by_pair"][f"{a}-{r}"]==m)
                and row["common_winner"]==(winners["common"]==m)
                and row["ecgs"]==len(rows) and row["patients"]==len(set(patients)), "Report mismatch "+name)
        flags, scores = decisions(folder,rows,report["predictions"],sha,metadata[name])
        require(digest_json(evaluate.metrics(y,scores,flags,patients,True))==digest_json(report["metrics"]),
                "Mismatch in aggregate metrics "+name)
        control = key(a,r,"waveform",s)
        if control not in controls:
            before_sha, before = fusion.reference(control,rows,r)
            _, old_meta = evaluate.load_bundle(OLD,control,before_sha)
            old_report = read(OLD/control/"report.json")
            verified,_ = decisions(OLD/control,rows,old_report["predictions"],before_sha,old_meta)
            np.testing.assert_array_equal(verified,before)
            controls[control] = before_sha,before
        base_sha, base = controls[control]
        require(row["baseline_sha256"]==base_sha, "Baseline identity changed")
        for metric,value in fusion.compare(y,base,flags,weights).items():
            np.testing.assert_allclose(row[metric],value,rtol=0,atol=1e-10)
    for group in ("pair","common"):
        with (OUT/(group+"-accuracy.csv")).open(newline="") as stream:
            actual = list(csv.DictReader(stream))
        target = [{k:str(v) for k,v in r.items()} for r in index["results"] if r[group+"_winner"]]
        require(actual==target and len(target)==12,"CSV comparison mismatch")
    return (len(index["reports"])+len(controls))*len(rows)


def render(index,lock):
    lines = ["# PTB-XL accuracy with and without patient metadata","",
             "Official fold 10 covers 2,121 paired ECGs from 1,843 patients. The waveform controls are the original "
             "paired-v1 checkpoints. Each new fit used the same training patients, preprocessing, two-epoch budget "
             "and development roles. Seed 42 is primary. Seed 43 repeats the comparison on the same patients.","",
             "Labelwise accuracy counts correct decisions across all 10,605 binary label slots. Exact match requires "
             "the full set of five decisions to agree for one ECG. Empty predictions count in both measures. "
             "Changes use unrounded percentages. Brackets give pointwise 95% intervals in percentage points from "
             "500 paired patient bootstrap draws. An interval spanning zero leaves the direction uncertain.","",
             "All variants use age at recording and recorded sex. All four adds height and weight with independent "
             "missingness indicators. The experimental estimates variant also fills missing measurements with "
             "patient-grouped supervised predictions. No candidate has been promoted.",""]
    for mode,title in (("pair","Best development configuration by architecture and rate"),
                       ("common","One shared configuration across all architectures and rates")):
        lines.extend(["## "+title,""])
        if mode=="common":
            lines.extend(["The highest pooled validation accuracy used **"+FIELDS[index["winners"]["common"]]+"**.",""])
        lines.extend(["| Architecture | Hz | Seed | Context | Labelwise before → after | Change in pp [95% interval] | Exact before → after | Change in pp [95% interval] |",
                      "| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |"])
        for row in index["results"]:
            if not row[mode+"_winner"]:
                continue
            a,r,m,s = (row[k] for k in ("architecture","rate","mode","seed"))
            cells = [f"[{NAMES[a]}]({key(a,r,m,s)}/report.json)",str(r),str(s),FIELDS[m]]
            for k in ("labelwise","exact"):
                cells.append(f"{row[k+'_before_pct']:.2f}% → {row[k+'_after_pct']:.2f}%")
                cells.append(f"{row[k+'_change_pp']:+.2f} [{row[k+'_low_pp']:+.2f}, {row[k+'_high_pp']:+.2f}]")
            lines.append("| "+" | ".join(cells)+" |")
        lines.append("")
    lines.extend(["## Development selection","",
                  "Each value below averages per-label accuracy over both seeds on the same 708 ECGs from "
                  "628 selection patients in fold 9. Ties use exact match and then column order. "
                  "Each pair uses its winning configuration for both seeds. The shared choice pools all six pairs.","",
                  "| Architecture | Hz | "+" | ".join(FIELDS[m] for m in MODES)+" |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for a,r in PAIRS:
        values = []
        for m in MODES:
            results = [lock["validation"][key(a,r,m,s)] for s in SEEDS]
            value = 100*sum(i["labels_correct"] for i in results)/(5*sum(i["ecgs"] for i in results))
            text = f"{value:.3f}%"
            values.append("**"+text+"**" if m==index["winners"]["by_pair"][f"{a}-{r}"] else text)
        lines.append(f"| {NAMES[a]} | {r} | "+" | ".join(values)+" |")
    lines.extend(["","Fold 10 was previously examined in paired-v1. These related comparisons are exploratory, "
                  "without multiple-comparison correction or external clinical validation. The two seeds share "
                  "the same patients. The short matched budget does not establish model convergence.","",
                  "[Protocol](protocol.json) · [Locked candidates](lock.json) · [Results](results.json) · "
                  "[Per-pair CSV](pair-accuracy.csv) · [Common CSV](common-accuracy.csv)",""])
    return "\n".join(lines)


def main():
    manifest, paired = load()
    lock = read(OUT/"lock.json")
    index = read(OUT/"results.json")
    metadata = verify_fits(manifest,paired,lock,read(OUT/"protocol.json"))
    count = verify_scores(lock,index,metadata,[r for r in paired if r["partition"]=="test"])
    for filename, text in (("RESULTS.md",render(index,lock)), ("accuracy.html",render_html(index,NAMES,FIELDS))):
        result = OUT/filename
        content = text.encode("utf-8")
        if result.exists():
            require(result.read_bytes()==content,"Readable comparison changed")
        else:
            temporary = result.with_suffix(".tmp")
            temporary.write_bytes(content)
            temporary.rename(result)
    verification = dict(verified_fits=len(metadata),verified_predictions=count,verified_waveform_controls=12,
                        verified_fusion_reports=len(index["reports"]),
                        files={p:digest_file(OUT/p) for p in ("protocol.json","lock.json","results.json",
                               "pair-accuracy.csv","common-accuracy.csv","RESULTS.md","accuracy.html")})
    write_once(OUT/"verification.json",verification)
    print(json.dumps(verification,indent=2))


if __name__ == "__main__":
    main()
