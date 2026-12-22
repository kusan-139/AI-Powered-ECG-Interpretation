"""Consent-only SQLite store and local curator operations."""
import argparse
import csv
import hashlib
import json
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from src.data.signal_contract import LABELS
from src.utils.provenance import canonical_json, digest_json, is_digest

PRIVATE = Path(".runtime/research")
STATUS = {"approve", "correct", "reject", "uncertain"}


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def initialize(root):
    root.mkdir(parents=True, exist_ok=True)
    for role in ("reviewer", "curator"):
        path = root / (role + ".key")
        if not path.exists():
            with path.open("x") as out:
                out.write(secrets.token_hex(32))
    with database(root):
        pass


def authorize(root, role, credential):
    path = root / (role + ".key")
    if not path.exists() or not credential or not secrets.compare_digest(path.read_bytes().strip(), credential.encode()):
        raise PermissionError("Research access required")


@contextmanager
def database(root):
    connection = sqlite3.connect(root / "feedback.sqlite3", timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        connection.executescript("""
            PRAGMA foreign_keys=ON;
            PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS originals(sha TEXT PRIMARY KEY, raw BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS predictions(id TEXT PRIMARY KEY, sha TEXT REFERENCES originals, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS reviews(id TEXT PRIMARY KEY, prediction TEXT REFERENCES predictions ON DELETE CASCADE,
                created TEXT NOT NULL, reviewer TEXT NOT NULL, verdict TEXT NOT NULL, labels TEXT NOT NULL, subject TEXT);
            CREATE TABLE IF NOT EXISTS history(seq INTEGER PRIMARY KEY, review TEXT REFERENCES reviews ON DELETE CASCADE,
                created TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, labels TEXT NOT NULL,
                subject TEXT, recording TEXT, independent INTEGER NOT NULL);
        """)
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
    finally:
        connection.close()


def validate_labels(dataset, labels):
    if not isinstance(labels, dict):
        raise ValueError("Invalid label object")
    if dataset == "ptbxl":
        if set(labels) - set(LABELS[dataset]) or any(v not in ("present","absent","uncertain") for v in labels.values()):
            raise ValueError("Invalid PTB-XL review")
    elif dataset != "mitbih" or set(labels) - {"beat"} or labels.get("beat", "uncertain") not in (*LABELS["mitbih"], "uncertain"):
        raise ValueError("Invalid beat review")
    return labels


def alias(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{2,40}", value):
        raise ValueError("Use a pseudonymous reviewer code")
    return value


def save(root, original, payload, review):
    sha = hashlib.sha256(original).hexdigest()
    if sha != payload["sha"]:
        raise ValueError("File differs from reviewed upload")
    if set(review) - {"reviewer", "verdict", "labels", "subject"}:
        raise ValueError("Unsupported review field")
    reviewer = alias(review.get("reviewer"))
    subject = review.get("subject") or None
    if subject is not None and not is_digest(subject):
        raise ValueError("Use a de-identified SHA-256 subject key")
    verdict = review.get("verdict")
    labels = validate_labels(payload["dataset"], review.get("labels", {}))
    if verdict not in ("correct", "incorrect", "unsure") or (verdict == "incorrect" and not labels):
        raise ValueError("Incorrect predictions require explicit label review")
    request_id = payload["request_id"]
    identity = digest_json([request_id, reviewer, verdict, labels, subject])
    encoded = canonical_json(payload).decode()
    with database(root) as db:
        db.execute("INSERT OR IGNORE INTO originals VALUES (?,?)", (sha, original))
        db.execute("INSERT OR IGNORE INTO predictions VALUES (?,?,?)", (request_id, sha, encoded))
        if db.execute("SELECT payload FROM predictions WHERE id=?", (request_id,)).fetchone()[0] != encoded:
            raise ValueError("Conflicting request identity")
        inserted = db.execute("INSERT OR IGNORE INTO reviews VALUES (?,?,?,?,?,?,?)",
                              (identity, request_id, timestamp(), reviewer, verdict, json.dumps(labels), subject))
        if inserted.rowcount:
            db.execute("INSERT INTO history(review,created,actor,action,labels,subject,independent) VALUES (?,?,?,?,?,?,0)",
                       (identity, timestamp(), reviewer, "pending", json.dumps(labels), subject))
        status = db.execute("SELECT action FROM history WHERE review=? ORDER BY seq DESC LIMIT 1", (identity,)).fetchone()[0]
    return dict(review_id=identity, status=status, saved=True)


def adjudicate(root, review, actor, action, *, labels=None, subject=None, recording=None, independent=False):
    if action not in STATUS or (action == "correct" and not labels):
        raise ValueError("Choose approve, correct with labels, reject or uncertain")
    if any(v is not None and not is_digest(v) for v in (subject, recording)):
        raise ValueError("Only de-identified SHA-256 keys are accepted")
    with database(root) as db:
        row = db.execute("""SELECT p.payload, h.* FROM predictions p JOIN reviews r ON r.prediction=p.id
                          JOIN history h ON h.review=r.id WHERE r.id=? ORDER BY h.seq DESC LIMIT 1""", (review,)).fetchone()
        if row is None:
            raise ValueError("Unknown review")
        if labels is not None and action != "correct":
            raise ValueError("Use correct to amend targets before approval")
        labels = validate_labels(json.loads(row["payload"])["dataset"], labels if labels is not None else json.loads(row["labels"]))
        db.execute("""INSERT INTO history(review,created,actor,action,labels,subject,recording,independent)
                    VALUES (?,?,?,?,?,?,?,?)""", (review, timestamp(), alias(actor), action, json.dumps(labels),
                    subject or row["subject"], recording or row["recording"], int(independent)))


def delete(root, review):
    with database(root) as db:
        if not db.execute("DELETE FROM reviews WHERE id=?", (review,)).rowcount:
            raise ValueError("Unknown review")
        db.execute("DELETE FROM predictions WHERE id NOT IN (SELECT prediction FROM reviews)")
        db.execute("DELETE FROM originals WHERE sha NOT IN (SELECT sha FROM predictions)")


def records(root):
    with database(root) as db:
        for item in db.execute("""SELECT r.id,r.created,r.reviewer,r.verdict,r.labels AS submitted,p.payload,o.raw,
                            h.action,h.subject,h.recording,h.labels,h.independent,h.actor,h.seq
                            FROM reviews r JOIN predictions p ON r.prediction=p.id JOIN originals o ON p.sha=o.sha
                            JOIN history h ON h.review=r.id WHERE h.seq=(SELECT MAX(seq) FROM history WHERE review=r.id)
                            ORDER BY r.id"""):
            row = dict(item)
            row["payload"] = json.loads(row["payload"])
            row["labels"] = json.loads(row["labels"])
            if hashlib.sha256(row["raw"]).hexdigest() != row["payload"]["sha"]:
                raise ValueError("Stored original failed integrity verification")
            yield row


def export(root, destination):
    destination.mkdir(parents=True, exist_ok=False)
    with (destination / "feedback.csv").open("x", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(["review_id","created_utc","reviewer","verdict","submitted","current_labels","status",
                         "subject_key","recording_key","curator","source_file","sha256","prediction_json"])
        for row in records(root):
            data = row["payload"]
            path = destination / (data["sha"] + "." + data["input"]["format"])
            if not path.exists():
                path.write_bytes(row["raw"])
            writer.writerow([row["id"], row["created"], row["reviewer"], row["verdict"], row["submitted"],
                             json.dumps(row["labels"]), row["action"], row["subject"], row["recording"], row["actor"],
                             path.name, data["sha"], json.dumps(data)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init")
    for name in ("export", "snapshot"):
        item = sub.add_parser(name)
        item.add_argument("directory", type=Path)
    sub.add_parser("delete").add_argument("id")
    review = sub.add_parser("review")
    review.add_argument("id")
    review.add_argument("action", choices=sorted(STATUS))
    review.add_argument("--actor", required=True)
    review.add_argument("--labels", type=json.loads)
    review.add_argument("--subject")
    review.add_argument("--recording")
    review.add_argument("--independent", action="store_true")
    args = parser.parse_args()
    if args.command == "init":
        initialize(PRIVATE)
        return
    authorize(PRIVATE, "curator", os.environ.get("ECG_CURATOR_KEY"))
    if args.command in ("export", "snapshot") and not args.directory.resolve().is_relative_to(PRIVATE.resolve()):
        parser.error("Choose a new directory below .runtime/research for private exports and snapshots.")
    if args.command == "export":
        export(PRIVATE, args.directory)
    elif args.command == "snapshot":
        from src.study.curate import snapshot
        snapshot(PRIVATE, args.directory)
    elif args.command == "delete":
        delete(PRIVATE, args.id)
    else:
        adjudicate(PRIVATE, args.id, args.actor, args.action, labels=args.labels, subject=args.subject,
                   recording=args.recording, independent=args.independent)


if __name__ == "__main__":
    main()
