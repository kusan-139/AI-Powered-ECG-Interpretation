"""Canonical, versioned training requests shared by the dashboard and worker."""
from collections import Counter
from pathlib import Path
from psycopg.types.json import Jsonb
from src.study import curate, retrain
from src.utils.provenance import is_digest
from src.utils.provenance import digest_json

CONFIGS = {f"{arch}-{rate}":("ptbxl",rate,arch) for arch in ("transformer","resnet1d","bilstm") for rate in (100,500)}
CONFIGS["mitbih-360"] = ("mitbih",360,"mitbih")


def baseline_hash(config):
    dataset, rate, arch = CONFIGS[config]
    if dataset=="ptbxl":
        sha = retrain.read(retrain.ROOT/"lock.json")["checkpoints"][retrain.key(arch,rate,"waveform",42)]
    else:
        sha = retrain.read(Path("runs/mitbih/benchmark-v1/fitted/lock.json"))["artifacts"]["42"]["checkpoint.pth"]
    if not is_digest(sha):
        raise ValueError("Invalid baseline identity")
    return sha


def readiness(rows, quarantined, dataset, rate):
    summary = dict(exclusions=dict(Counter(r["reason"] for r in quarantined)), blocked=None)
    try:
        retrain.eligible(rows,dataset,rate,summary=summary)
    except ValueError as exc:
        summary["blocked"] = str(exc)
    return summary


def previews(db):
    """Upper bound only. The worker checks signed originals and official overlap."""
    result = {}
    for dataset,rates in (("ptbxl",(100,500)),("mitbih",(360,))):
        items = db.execute("SELECT * FROM ecg_accounts.batch_inputs WHERE payload->>'dataset'=%s "
                           "ORDER BY id LIMIT 2001",(dataset,)).fetchall()
        if len(items)>2000:
            for rate in rates:
                result[rate] = dict(blocked="Need a smaller batch. Review limit is 2000.")
            continue
        rows, excluded = curate.curate(items,{},preview=True)
        for rate in rates:
            result[rate] = readiness(rows,excluded,dataset,rate)
    return result


def current_inputs(db,config):
    rows = db.execute("SELECT id,seq FROM ecg_accounts.approved WHERE payload->>'dataset'=%s ORDER BY id LIMIT 2001",
                      (CONFIGS[config][0],)).fetchall()
    if len(rows)>2000:
        raise ValueError("Need a smaller batch. Review limit is 2000.")
    return {r["id"]:r["seq"] for r in rows}


def enqueue(db,config,retry=False):
    inputs = current_inputs(db,config)
    sha = baseline_hash(config)
    identity = digest_json(["feedback-v3",config,sha,inputs])
    db.execute("INSERT INTO ecg_accounts.jobs(id,config,baseline_hash,inputs) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
               (identity,config,sha,Jsonb(inputs)))
    if retry:
        db.execute("UPDATE ecg_accounts.jobs SET state='queued',failure=NULL WHERE id=%s "
                   "AND state IN ('failed','blocked') AND NOT invalidated",(identity,))
    return identity
