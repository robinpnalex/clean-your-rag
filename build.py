"""Build the FTS5 and embedding SQLite snapshot from staged repositories."""

import collections
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import time

from collect import decode, discovery
import config
from core import clean, embed

os.umask(0o077)
SENSITIVE = re.compile(
    r"(?i)password|passwd|secret|api[._-]?key|(?:auth|access|refresh)[_-]?token|bearer\s|gh[pousr]_|github_pat_|sk-[\w-]{16}|AKIA[A-Z0-9]{16}|://[^\s/]+:[^\s/]+@|(?:token|credential)\s*[:=]|[\w.+-]+@[\w.-]+\.[a-z]{2,}|[a-zA-Z0-9+/=_-]{90,}"
)


def redact(t):
    if "PRIVATE KEY-----" in t:
        return ""
    return "\n".join("[redacted]" if SENSITIVE.search(l) else l for l in t.split("\n"))


def extract(p, b):
    if b.startswith(b"%PDF"):
        try:
            pdf = subprocess.run(
                ["pdftotext", "-q", "-", "-"], input=b, stdout=subprocess.PIPE, timeout=25, check=True
            )
            for j, page in enumerate(decode(pdf.stdout).split("\f"), 1):
                if page.strip():
                    yield f"page {j}", redact(page)
        except (OSError, subprocess.SubprocessError):
            pass
    elif p.endswith(".ipynb"):
        try:
            for j, c in enumerate(json.loads(b).get("cells", []), 1):
                if c.get("cell_type") in ("code", "markdown"):
                    yield f"cell {j}", redact("".join(c["source"]))
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
    else:
        yield "", redact(decode(b))


def chunks(text):
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        j = i
        n = 0
        while j < len(lines) and n < 1450 and j - i < 58:
            n += len(lines[j]) + 1
            j += 1
        s = "\n".join(lines[i:j])
        if s.strip():
            for a in range(0, len(s), 3000):
                yield i + 1, j, s[a : a + 3000]
        i = j


def norm(t):
    return re.sub("([a-z])([A-Z])", r"\1 \2", t)


def main():
    cfg = config.CFG
    d = config.ensure_data_dir(cfg)
    src = sqlite3.connect(d / "stage.sqlite")
    out = d / "next.db"
    out.unlink(missing_ok=True)
    db = sqlite3.connect(out)
    db.executescript("""
 pragma journal_mode=off;pragma synchronous=off;pragma temp_store=memory;pragma cache_size=-196608;
 create table projects(id integer primary key,name,root,head,preview,readme,files,commits,updated,contributors,vector blob);
 create table files(project,path,hash,kind);
 create table chunks(id integer primary key,hash,part,start,end,body);
 create virtual table words using fts5(symbol,body,content='',tokenize='porter unicode61');
 create table commits(id integer primary key,project,sha,day,author,subject);
 create virtual table activity using fts5(author,subject,sha,content='',tokenize='porter unicode61');
 create table info(stamp);
 """)
    seen = set()
    projects = []
    cache = {}
    if (d / "live.db").exists():
        with closing(sqlite3.connect(d / "live.db")) as old:
            for name, preview, v in old.execute("select name,preview,vector from projects"):
                cache[name + " " + preview[:950]] = v
    roots = {r[0]: r[1:] for r in src.execute("select root,head,files,commits,errors from projects")}
    audited = cfg.audited
    for i, r in enumerate(sorted(set(discovery()) | set(roots)), 1):
        root = Path(r)
        name = audited.get(r, root.name)
        head, count, _, errors = roots.get(r, ("", 0, 0, 0))
        files = src.execute("select path,hash,kind from files where root=? order by path", (r,)).fetchall()
        readme = ""
        preview = ""
        fallback = None
        if not head:
            for p in sorted(root.iterdir()):
                if (
                    p.name.lower() in ("readme.md", "readme.rst", "readme.txt", "readme")
                    and p.is_file()
                    and not p.is_symlink()
                    and p.stat().st_size <= 1048576
                ):
                    try:
                        fallback = p.read_bytes()
                    except OSError:
                        continue
                    files = [(p.name, hashlib.sha256(fallback).hexdigest(), "docs")]
                    break
            if not files:
                continue
        for path, h, k in sorted(files, key=lambda f: (f[0].count("/"), len(f[0]))):
            if Path(path).name.lower().startswith("readme") and not path.lower().endswith(".pdf"):
                b = (
                    fallback
                    if fallback is not None
                    else src.execute("select body from blobs where hash=?", (h,)).fetchone()[0]
                )
                preview = clean(redact(decode(b[:32000])))[:4000]
                readme = path
                break
        if not preview:
            preview = "Tracked files: " + ", ".join(p for p, h, k in files[:30])
        history = src.execute(
            "select sha,day,author,subject from history where root=? order by day desc", (r,)
        ).fetchall()
        authors = collections.Counter()
        for sha, day, author, subject in history:
            a = redact(author)[:100]
            s = redact(subject)[:350]
            authors[a] += 1
            cur = db.execute(
                "insert into commits(project,sha,day,author,subject) values(?,?,?,?,?)", (i, sha, day, a, s)
            )
            db.execute(
                "insert into activity(rowid,author,subject,sha) values(?,?,?,?)", (cur.lastrowid, a, s, sha)
            )
        projects.append(
            (
                i,
                name,
                r,
                head,
                preview,
                readme,
                len(files),
                len(history),
                history[0][1] if history else "",
                json.dumps(authors.most_common(12)),
            )
        )
        for path, h, k in files:
            db.execute("insert into files values(?,?,?,?)", (i, path, h, k))
            if h in seen:
                continue
            seen.add(h)
            b = (
                fallback
                if fallback is not None
                else src.execute("select body from blobs where hash=?", (h,)).fetchone()[0]
            )
            for part, t in extract(path, b):
                for start, end, s in chunks(t):
                    sym = " ".join(
                        re.findall(
                            r"(?m)^\s*(?:async\s+def|def|class|function|fn|struct|interface|enum|func)\s+(\w+)",
                            s,
                        )
                    )
                    cid = db.execute(
                        "insert into chunks(hash,part,start,end,body) values(?,?,?,?,?)",
                        (h, part, start, end, s),
                    ).lastrowid
                    db.execute(
                        "insert into words(rowid,symbol,body) values(?,?,?)", (cid, norm(sym), norm(s))
                    )
        if i % 10 == 0:
            print("project", i, "unique files", len(seen), flush=True)
    db.executescript("""create index filehash on files(hash);create index fileproject on files(project,kind);
 create index chunkhash on chunks(hash);create index commitproject on commits(project,day desc);""")

    def passage(p):
        return p[1] + " " + p[4][:950]

    pending = list(dict.fromkeys(passage(p) for p in projects if passage(p) not in cache))
    print("embedding", len(pending), flush=True)
    for ix in range(0, len(pending), 4):
        xs = pending[ix : ix + 4]
        cache.update(zip(xs, [v.tobytes() for v in embed(xs)], strict=True))
    for p in projects:
        db.execute("insert into projects values(?,?,?,?,?,?,?,?,?,?,?)", (*p, cache[passage(p)]))
    db.execute("insert into info values(?)", (time.time(),))
    db.commit()
    counts = [
        db.execute("select count(*) from " + table).fetchone()[0]
        for table in ("projects", "files", "chunks", "commits")
    ]
    print("projects files chunks commits", counts, flush=True)
    floors = [cfg.min_projects, cfg.min_files, cfg.min_chunks, cfg.min_commits]
    if any(a < b for a, b in zip(counts, floors)) or db.execute("pragma quick_check").fetchone()[0] != "ok":
        raise RuntimeError(f"incomplete index: got {counts}, expected at least {floors}")
    db.close()
    src.close()
    with open(out, "rb") as f:
        os.fsync(f.fileno())
    os.replace(out, d / "candidate.db")


if __name__ == "__main__":
    main()
