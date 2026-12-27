"""Embed code and docs so search can match meaning as well as words.

Vectors are cached by content, so later runs only embed new or changed text. An interrupted run
continues where it stopped.
"""

from contextlib import closing
import fcntl
import hashlib
import os
import sqlite3
import time

import numpy as np

import config
from core import embed

KINDS = ("code", "docs")
BATCH = 32
EXPORT_EVERY = 1200


def shorten(v):
    """Qwen3 embeddings can be cut to their first dimensions and normalised again."""
    v = np.asarray(v, dtype="float32")[..., : config.CFG.vector_dims or None]
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def files():
    """Where the current snapshot's vectors and chunk ids belong, or None without an index."""
    d = config.CFG.data_dir
    if not (d / "live.db").exists():
        return None
    with closing(sqlite3.connect(f"file:{d}/live.db?mode=ro", uri=True)) as db:
        stamp = int(db.execute("select stamp from info").fetchone()[0] * 1000)
    return d / f"meaning-{stamp}.npy", d / f"meaning-{stamp}.ids.npy"


def passages():
    """Yield (chunk id, kind, key, text), smallest repositories first so most are ready early."""
    cfg = config.CFG
    salt = f"{cfg.embed_model} {cfg.vector_dims}\n"
    with closing(sqlite3.connect(f"file:{cfg.data_dir}/live.db?mode=ro", uri=True)) as db:
        owner = {}
        for project, path, h, kind in db.execute("select project,path,hash,kind from files order by rowid"):
            if kind in KINDS:
                owner.setdefault(h, (project, path, KINDS.index(kind)))
        size = {}
        for h, n in db.execute("select hash,count(*) from chunks group by hash"):
            if h in owner:
                size[owner[h][0]] = size.get(owner[h][0], 0) + n
        for project in sorted(size, key=size.get):
            for cid, h, part, body in db.execute(
                "select id,hash,part,body from chunks where hash in (select hash from files where project=?) order by id",
                (project,),
            ):
                if h not in owner or owner[h][0] != project or not body.strip():
                    continue
                text = f"{owner[h][1]} {part}\n{body}"[:1400]
                yield cid, owner[h][2], hashlib.blake2b((salt + text).encode(), digest_size=16).digest(), text


def export(cache):
    """Write the vectors that exist so far, for the web server to load."""
    d = config.CFG.data_dir
    out, table = files()
    rows = [r[:3] for r in passages()]
    have = {k for (k,) in cache.execute("select k from vectors")}
    ready = [r for r in rows if r[2] in have]
    if not ready:
        return

    def vector(key):
        row = cache.execute("select v from vectors where k=?", (key,)).fetchone()
        return np.frombuffer(row[0], dtype="float16")

    mat = np.lib.format.open_memmap(
        d / "meaning.tmp", mode="w+", dtype="float32", shape=(len(ready), len(vector(ready[0][2])))
    )
    for i, (_, _, key) in enumerate(ready):
        mat[i] = vector(key)
    mat.flush()
    del mat
    with open(d / "ids.tmp", "wb") as f:
        np.save(f, np.array([r[:2] for r in ready], dtype="int32"))
    os.replace(d / "meaning.tmp", out)
    os.replace(d / "ids.tmp", table)
    for old in d.glob("meaning-*.npy"):
        if old not in (out, table):
            old.unlink()
    print(f"searchable by meaning: {len(ready)} of {len(rows)} chunks", flush=True)


def update(cache):
    cfg = config.CFG
    cache.execute("create table if not exists vectors(k blob primary key,v blob) without rowid")
    have = {k for (k,) in cache.execute("select k from vectors")}
    wanted = {}
    current = set()
    for _, _, key, text in passages():
        current.add(key)
        if key not in have:
            wanted[key] = text
    print("chunks to embed:", len(wanted), flush=True)
    items = list(wanted.items())
    exported = time.monotonic()
    for i in range(0, len(items), BATCH):
        batch = items[i : i + BATCH]
        found = shorten(
            embed([t for _, t in batch], timeout=600, url=cfg.index_url, num_gpu=cfg.index_num_gpu)
        )
        cache.executemany(
            "insert or replace into vectors values(?,?)",
            [(k, v.astype("float16").tobytes()) for (k, _), v in zip(batch, found, strict=True)],
        )
        cache.commit()
        if time.monotonic() - exported > EXPORT_EVERY:
            export(cache)
            exported = time.monotonic()
    cache.executemany("delete from vectors where k=?", [(k,) for k in have - current])
    cache.commit()
    if items or not files()[1].exists():
        export(cache)


def main():
    os.umask(0o077)
    d = config.ensure_data_dir()
    if files() is None:
        raise SystemExit("Index not built yet. Run `python refresh.py` first.")
    with open(d / "meaning.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("already running")
            return
        with closing(sqlite3.connect(d / "vectors.sqlite")) as cache:
            update(cache)


if __name__ == "__main__":
    main()
