"""Build a separate snapshot and atomically swap it after validation."""

from contextlib import closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import build
from collect import cmd, discovery, scan
import config


def manifest():
    state = {}
    for r in discovery():
        try:
            state[r] = cmd(r, "rev-parse", "--verify", "HEAD^{commit}").strip().decode()
        except (OSError, subprocess.SubprocessError):
            state[r] = ""
            for p in sorted(Path(r).iterdir()):
                if (
                    p.name.lower() in ("readme.md", "readme.rst", "readme.txt", "readme")
                    and p.is_file()
                    and not p.is_symlink()
                    and p.stat().st_size <= 1048576
                ):
                    try:
                        state[r] = hashlib.sha256(p.read_bytes()).hexdigest()
                        break
                    except OSError:
                        continue
    return state


def publish(state):
    cfg = config.CFG
    d = config.ensure_data_dir(cfg)
    with closing(sqlite3.connect(d / "candidate.db")) as c:
        assert c.execute("pragma quick_check").fetchone()[0] == "ok"
        rows = c.execute("select root,head from projects").fetchall()
        if len(rows) < cfg.min_projects or any(head and state.get(root) != head for root, head in rows):
            raise ValueError("heads changed during indexing")
        if any(
            state.get(root) and len(state[root]) == 40 and (root, state[root]) not in rows for root in state
        ):
            raise ValueError("unreadable tracked project")
        if (d / "live.db").exists():
            with closing(sqlite3.connect(d / "live.db")) as old:
                for t in ["projects", "chunks", "commits"]:
                    q = "select count(*) from " + t
                    if c.execute(q).fetchone()[0] < old.execute(q).fetchone()[0] * 0.8:
                        raise ValueError("unexpected coverage loss")
        if cfg.smoke_query and not c.execute(
            "select 1 from words where words match ? limit 1", (cfg.smoke_query,)
        ).fetchone():
            raise ValueError(f"search test failed for {cfg.smoke_query!r}")
    os.replace(d / "candidate.db", d / "live.db")
    (d / "heads.tmp").write_text(json.dumps(state))
    os.replace(d / "heads.tmp", d / "heads.json")
    print("published", len(rows), flush=True)


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    os.umask(0o077)
    d = config.ensure_data_dir()
    with open(d / "index.lock", "a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = manifest()
        if "--publish" in args:
            publish(state)
        elif (
            (d / "live.db").exists()
            and (d / "heads.json").exists()
            and state == json.loads((d / "heads.json").read_text())
            and "--force" not in args
        ):
            print("unchanged, no rebuild needed")
        else:
            try:
                scan()
                build.main()
                if state != manifest():
                    raise RuntimeError("project state changed, retry later")
                publish(state)
            finally:
                (d / "stage.sqlite").unlink(missing_ok=True)
                (d / "next.db").unlink(missing_ok=True)
        (d / "stage.sqlite").unlink(missing_ok=True)


if __name__ == "__main__":
    main()
