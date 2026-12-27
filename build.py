"""Build the FTS5 and embedding SQLite snapshot from staged repositories."""

import ast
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
import warnings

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


BRACE_EXT = {
    ".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".cu", ".cuh",
    ".js", ".jsx", ".ts", ".tsx", ".rs", ".go", ".java", ".cs", ".kt", ".swift",
}
BRACE_DEF = re.compile(
    r"^(?:export\s+(?:default\s+)?)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?"
    r"(?:class|struct|interface|enum|namespace|impl|trait|fn|func|function)\s+([A-Za-z_]\w*)"
)


def _emit_window(lines, start_idx, end_idx, scope):
    i = start_idx
    while i < end_idx:
        j = i
        n = 0
        while j < end_idx and n < 1450 and j - i < 58:
            n += len(lines[j]) + 1
            j += 1
        s = "\n".join(lines[i:j])
        if s.strip():
            for a in range(0, len(s), 3000):
                yield scope, i + 1, j, s[a : a + 3000]
        i = j


def _emit_span(lines, start_idx, end_idx, scope):
    if start_idx >= end_idx:
        return
    s = "\n".join(lines[start_idx:end_idx])
    if not s.strip():
        return
    if end_idx - start_idx <= 65 and len(s) <= 1800:
        yield scope, start_idx + 1, end_idx, s
    else:
        yield from _emit_window(lines, start_idx, end_idx, scope)


def _node_start(node):
    starts = [node.lineno] + [d.lineno for d in getattr(node, "decorator_list", ())]
    return max(0, min(starts) - 1)


def _python_chunks(lines, text):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        # ast counts a bare \r as a line break, but lines is split on \n only
        tree = ast.parse(re.sub(r"\r(?!\n)", " ", text))
    if len(lines) <= 58 and len(text) <= 1450:
        tops = [n for n in tree.body if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))]
        scope = ""
        if len(tops) == 1:
            n = tops[0]
            scope = f"class {n.name}" if isinstance(n, ast.ClassDef) else n.name
        yield from _emit_span(lines, 0, len(lines), scope)
        return
    spans = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            spans.append((_node_start(node), node.end_lineno or node.lineno, node.name))
        elif isinstance(node, ast.ClassDef):
            s0 = _node_start(node)
            e0 = node.end_lineno or node.lineno
            body_text = "\n".join(lines[s0:e0])
            methods = [m for m in node.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
            if (e0 - s0 <= 65 and len(body_text) <= 1800) or not methods:
                spans.append((s0, e0, f"class {node.name}"))
            else:
                cur = s0
                for m in methods:
                    ms = _node_start(m)
                    me = m.end_lineno or m.lineno
                    if ms > cur:
                        spans.append((cur, ms, f"class {node.name}"))
                    spans.append((ms, me, f"{node.name}.{m.name}"))
                    cur = me
                if cur < e0:
                    spans.append((cur, e0, f"class {node.name}"))
    spans.sort()
    cursor = 0
    for s0, e0, scope in spans:
        if s0 > cursor:
            yield from _emit_window(lines, cursor, s0, "")
        if e0 > cursor:
            yield from _emit_span(lines, max(s0, cursor), min(e0, len(lines)), scope)
            cursor = max(cursor, min(e0, len(lines)))
    if cursor < len(lines):
        yield from _emit_window(lines, cursor, len(lines), "")


def _markdown_chunks(lines):
    stack = []
    fence = None
    sec_start = 0
    sec_scope = ""
    for idx, line in enumerate(lines):
        stripped = line.lstrip()
        if stripped.startswith(("```", "~~~")):
            marker = stripped[:3]
            fence = None if fence == marker else (marker if fence is None else fence)
            continue
        if fence is not None:
            continue
        m = re.match(r"^(#{1,3})\s+(.+?)\s*#*$", line)
        if m:
            if idx > sec_start:
                yield from _emit_span(lines, sec_start, idx, sec_scope)
            level = len(m.group(1))
            title = re.sub(r"[`*_]", "", m.group(2)).strip()[:48]
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            sec_scope = " > ".join(t for _, t in stack)[:80]
            sec_start = idx
    if sec_start < len(lines):
        yield from _emit_span(lines, sec_start, len(lines), sec_scope)


def _brace_chunks(lines):
    sec_start = 0
    sec_scope = ""
    chars = 0
    for idx, line in enumerate(lines):
        m = BRACE_DEF.match(line)
        if m and idx > sec_start and (idx - sec_start >= 8 or chars >= 350):
            yield from _emit_span(lines, sec_start, idx, sec_scope)
            sec_start = idx
            sec_scope = m.group(1)
            chars = len(line) + 1
        else:
            if m and not sec_scope:
                sec_scope = m.group(1)
            chars += len(line) + 1
    if sec_start < len(lines):
        yield from _emit_span(lines, sec_start, len(lines), sec_scope)


def chunks(text, path="", base_part=""):
    lines = text.split("\n")
    if base_part:
        yield from _emit_window(lines, 0, len(lines), base_part)
        return
    ext = Path(path).suffix.lower()
    if ext == ".py":
        try:
            yield from _python_chunks(lines, text)
            return
        except (SyntaxError, ValueError, RecursionError):
            pass
    elif ext in (".md", ".mdx"):
        yield from _markdown_chunks(lines)
        return
    elif ext in BRACE_EXT:
        yield from _brace_chunks(lines)
        return
    yield from _emit_window(lines, 0, len(lines), "")


def norm(t):
    t = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", t)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", t)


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
            for base_part, t in extract(path, b):
                for part, start, end, s in chunks(t, path=path, base_part=base_part):
                    defs = re.findall(
                        r"(?m)^\s*(?:async\s+def|def|class|function|fn|struct|interface|enum|func)\s+(\w+)",
                        s,
                    )
                    sym = " ".join(dict.fromkeys(([part] if part else []) + defs))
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
