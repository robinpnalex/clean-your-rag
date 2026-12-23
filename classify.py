"""Durable, admin-only classification corrections for the local index."""

import argparse
from contextlib import closing
import fcntl
import hashlib
import json
import os
import sqlite3

import config
from library import policy


def main(argv=None):
    os.umask(0o077)
    cfg = config.CFG
    d = cfg.data_dir
    p = argparse.ArgumentParser(
        description="Use the 16-character ID after #wiki/ in the explorer, or the exact repository root."
    )
    p.add_argument("project")
    p.add_argument("label", choices=[*cfg.labels, "auto"])
    args = p.parse_args(argv)
    with closing(sqlite3.connect(f"file:{d}/live.db?mode=ro", uri=True)) as c:
        roots = [
            r
            for (r,) in c.execute("select root from projects")
            if args.project in (r, hashlib.sha256(r.encode()).hexdigest()[:16])
        ]
    if len(roots) != 1:
        p.error("Unknown project. Check the wiki URL or repository root.")
    with open(d / "ownership.lock", "a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        data = policy()
        if args.label == "auto":
            data.pop(roots[0], None)
        else:
            data[roots[0]] = args.label
        tmp = d / "ownership.tmp"
        tmp.write_text(json.dumps(data, indent=2))
        os.replace(tmp, d / "ownership.json")
    print("Updated", roots[0], args.label)


if __name__ == "__main__":
    main()
