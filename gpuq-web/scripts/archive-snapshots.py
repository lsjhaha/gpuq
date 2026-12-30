#!/usr/bin/env python3
"""Lossless, read-only export of historical external Run and Stage rows.

Use a database backup as input. No pruning or migration. External TensorBoard
files live separately and should remain in the normal filesystem backup.
"""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from ledger_status import mark_current

FORMAT = "gpuq-external-history-v1"


def historical_ids(db):
    rows = db.execute("""
        SELECT id, json_extract(plan,'$.project'), json_extract(plan,'$.protocol'),
               json_extract(plan,'$.experiment'), json_extract(plan,'$.snapshot.source'),
               json_extract(plan,'$.snapshot.as_of')
        FROM run WHERE json_type(plan,'$.snapshot.source')='text' ORDER BY id DESC
    """)
    entries = [dict(id=key,source=src,as_of=stamp,family=(project,protocol or "default",name,src))
               for key,project,protocol,name,src,stamp in rows if src]
    mark_current(entries)
    return [entry["id"] for entry in entries if not entry["current"]]


def records(db, keys):
    for key in keys:
        run = db.execute("SELECT * FROM run WHERE id=?", (key,)).fetchone()
        if run is None:
            raise ValueError(f"source run {key} disappeared")
        yield {"run": dict(run)}
        for stage in db.execute("SELECT * FROM stage WHERE run_id=? ORDER BY id", (key,)):
            yield {"stage": dict(stage)}


def encode(item):
    return (json.dumps(item, separators=(",", ":"), ensure_ascii=False)+"\n").encode()


def write(path, rows):
    digest = hashlib.sha256()
    counts = {"run":0,"stage":0}
    with gzip.open(path, "xb", compresslevel=6) as out:
        out.write(encode({"format": FORMAT}))
        for item in rows:
            line = encode(item)
            counts[next(iter(item))] += 1
            out.write(line)
            digest.update(line)
        out.write(encode({"summary":dict(counts, sha256=digest.hexdigest())}))


def verify(path, expected=None):
    digest = hashlib.sha256()
    counts = {"run":0,"stage":0}
    with gzip.open(path, "rb") as src:
        if json.loads(src.readline()) != {"format": FORMAT}:
            raise ValueError("unknown archive format")
        for line in src:
            item = json.loads(line)
            if "summary" in item:
                if src.read(1) or item["summary"] != dict(counts,sha256=digest.hexdigest()):
                    raise ValueError("archive checksum or row count mismatch")
                if expected is not None and next(expected,None) is not None:
                    raise ValueError("archive is missing rows")
                return item["summary"]
            if expected is not None and line != encode(next(expected,None)):
                raise ValueError("archive differs from database")
            counts[next(iter(item))] += 1
            digest.update(line)
    raise ValueError("archive missing footer")


def archive(database, dest):
    if dest.exists():
        raise FileExistsError(dest)
    db = sqlite3.connect(database.resolve().as_uri()+"?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA query_only=ON")
        keys = historical_ids(db)
        with TemporaryDirectory(dir=dest.parent) as tmp:
            path = Path(tmp)/"history.jsonl.gz"
            write(path, records(db,keys))
            path.chmod(0o600)
            result = verify(path, records(db,keys))
            os.link(path, dest)  # Atomic publication, never replace a concurrent backup.
            return result
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path, metavar="ARCHIVE")
    parser.add_argument("database", type=Path, nargs="?")
    parser.add_argument("output", type=Path, nargs="?")
    args = parser.parse_args()
    if args.verify and not args.database:
        result = verify(args.verify)
    elif args.database and args.output and not args.verify:
        result = archive(args.database, args.output)
    else:
        parser.error("specify DATABASE OUTPUT.jsonl.gz or --verify OUTPUT.jsonl.gz")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
