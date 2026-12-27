"""Find code and docs by meaning, using the vectors written by vectors.py."""

import functools
import re
import threading

import numpy as np

from core import embed
from vectors import KINDS, files, shorten

TASK = (
    "Instruct: Given a question about software, retrieve the code or documentation that answers it\nQuery: "
)
DECLARATION = re.compile(r"^\s*(?:class|def|fn|func|function|struct|interface|enum)\s+\S+\s*$", re.I)
FLOOR = 0.3
loaded = (None, None)
loading = threading.Lock()


def load():
    """Read the current vectors into memory. Search keeps using words until this finishes."""
    global loaded
    with loading:
        found = files()
        if not found or not found[1].exists():
            return
        out, table = found
        tag = (str(table), table.stat().st_mtime_ns)
        if loaded[0] != tag:
            ids = np.load(table)
            mat = np.load(out)
            if len(ids) == len(mat):
                loaded = (tag, (ids[:, 0], ids[:, 1], mat))


def current(wait=False):
    found = files()
    if not found or not found[1].exists():
        return None
    table = found[1]
    tag, value = loaded
    if tag != (str(table), table.stat().st_mtime_ns):
        if wait:
            load()
        elif not loading.locked():
            threading.Thread(target=load, daemon=True).start()
        tag, value = loaded
    # Chunk ids only make sense for the snapshot they were made from.
    return value if tag and tag[0] == str(table) else None


@functools.lru_cache(maxsize=512)
def question(q):
    return shorten(embed([TASK + q], timeout=4)[0])


def suits(q):
    """Plain questions gain from meaning. Exact names and declarations do not."""
    return len(q.split()) > 1 and not DECLARATION.match(q) and not re.search(r"\w_\w|\w\.\w|::|\(\)", q)


def nearest(q, kind, only=None, limit=400, wait=False):
    """Return [(chunk id, similarity)], best first. `only` limits the search to some chunk ids."""
    if kind not in KINDS or not suits(q):
        return []
    index = current(wait)
    if index is None:
        return []
    ids, kinds, mat = index
    scores = mat @ question(q)
    keep = kinds == KINDS.index(kind)
    if only is not None:
        keep &= np.isin(ids, only)
    scores = np.where(keep, scores, -1)
    top = np.argpartition(-scores, min(limit, len(scores) - 1))[:limit]
    top = top[np.argsort(-scores[top])]
    return [(int(ids[i]), float(scores[i])) for i in top if scores[i] >= FLOOR]
