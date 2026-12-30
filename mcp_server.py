"""Zero-dependency stdio MCP server exposing the local SQLite index to coding agents.

Run:
    .venv/bin/python mcp_server.py
"""

from collections import defaultdict
from contextlib import closing
import json
import re
import sqlite3
import sys

from flask import g

import app as app_mod
import config
from features import allowed, wiki_page

SUPPORTED_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")

TOOLS = [
    {
        "name": "list_projects",
        "description": "List indexed local Git repositories with optional filters.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Optional name or summary substring filter."},
                "category": {
                    "type": "string",
                    "description": "Optional ownership filter: team, original, fork, external, dependency, research, unknown.",
                },
                "domain": {"type": "string", "description": "Optional domain filter (e.g. Robotics)."},
                "tool": {"type": "string", "description": "Optional language or library filter (e.g. PyTorch)."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 30},
            },
        },
    },
    {
        "name": "search",
        "description": "Search across indexed repositories, code, docs, dependencies, commits, or contributors. Supports inline filters: repo:, path:, ext:/lang:, author:.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query (supports repo:, path:, ext:, author:)."},
                "mode": {
                    "type": "string",
                    "enum": ["auto", "projects", "code", "docs", "config", "history", "people"],
                    "default": "auto",
                },
                "project": {"type": "string", "description": "Optional project id, uid, or exact name."},
                "category": {"type": "string"},
                "domain": {"type": "string"},
                "tool": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 30, "default": 12},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_repo_map",
        "description": "Return a compact, PageRank-ranked structural map of a repository's key files and class/function signatures.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Project id, 16-char uid, or exact repository name."},
                "max_chars": {"type": "integer", "minimum": 500, "maximum": 16000, "default": 4000},
            },
            "required": ["project"],
        },
    },
    {
        "name": "get_project_wiki",
        "description": "Get a project's overview, architecture, methods, setup notes, key files, and recent commits.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Project id, 16-char uid, or exact repository name."},
            },
            "required": ["project"],
        },
    },
    {
        "name": "list_files",
        "description": "List indexed files in a project, optionally filtered by path substring.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Project id, 16-char uid, or exact repository name."},
                "query": {"type": "string", "description": "Optional case-insensitive path substring."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 100},
            },
            "required": ["project"],
        },
    },
    {
        "name": "read_file",
        "description": "Read indexed contents of a file in a project (redacted at index time).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Project id, 16-char uid, or exact repository name."},
                "path": {"type": "string", "description": "Repository-relative file path."},
                "start_line": {"type": "integer", "minimum": 1, "default": 1},
                "max_chunks": {"type": "integer", "minimum": 1, "maximum": 40, "default": 12},
            },
            "required": ["project", "path"],
        },
    },
]


def _resolve_project(ref, es):
    if ref is None or ref == "":
        return None
    if isinstance(ref, int) and ref in es:
        return ref
    s = str(ref).strip()
    if s.isdigit() and int(s) in es:
        return int(s)
    for pid, e in es.items():
        if e["uid"] == s:
            return pid
    matches = [e for e in es.values() if e["name"].lower() == s.lower()]
    if matches:
        matches.sort(key=lambda e: e["updated"], reverse=True)
        return matches[0]["id"]
    raise ValueError(f"Unknown project: {ref!r}")


def _summaries(es):
    wiki_db = config.CFG.data_dir / "wiki.sqlite"
    if not wiki_db.exists():
        return {}
    from wiki import key

    with closing(sqlite3.connect(f"file:{wiki_db}?mode=ro", uri=True)) as cache:
        by_key = {
            k: json.loads(content)["sections"].get("overview", {}).get("text", "")
            for k, content in cache.execute("select k,content from pages")
        }
    return {pid: by_key.get(key(e), "") for pid, e in es.items()}


SIG_RE = re.compile(
    r"^(\s*(?:export\s+(?:default\s+)?)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?"
    r"(?:def|class|function|fn|struct|interface|enum|trait|impl|func)\s+([A-Za-z_]\w*)[^\n]{0,90})",
    re.M,
)
GENERIC_SYMS = {"main", "init", "__init__", "run", "get", "set", "test", "setup", "close", "new", "call"}
ENTRY_RE = re.compile(r"(^|/)(main|app|train|server|cli|model|env|controller|index|lib)\.", re.I)


def build_repo_map(pid, db, max_chars=4000):
    rows = db.execute(
        "select f.path, c.body from files f join chunks c on f.hash=c.hash "
        "where f.project=? and f.kind='code' order by length(f.path), f.path, c.id limit 1600",
        (pid,),
    ).fetchall()
    sigs = defaultdict(list)
    defs = defaultdict(set)
    tokens = defaultdict(set)
    for r in rows:
        path = r["path"]
        body = r["body"]
        if len(sigs) > 350 and path not in sigs:
            continue
        for m in SIG_RE.finditer(body):
            sig = " ".join(m.group(1).strip().split())
            sym = m.group(2)
            if sig not in sigs[path] and len(sigs[path]) < 24:
                sigs[path].append(sig)
            if len(sym) >= 3 and sym.lower() not in GENERIC_SYMS:
                defs[sym].add(path)
        tokens[path].update(t for t in re.findall(r"[A-Za-z_]\w{2,}", body) if t.lower() not in GENERIC_SYMS)

    files = list(sigs)
    if not files:
        return {"files_total": 0, "files_shown": 0, "map": ""}

    # Build directed reference graph (referrer -> definer) and run lightweight PageRank.
    out_edges = defaultdict(set)
    for src in files:
        for tok in tokens[src]:
            if tok in defs:
                for dst in defs[tok]:
                    if dst != src:
                        out_edges[src].add(dst)
    n = len(files)
    rank = {f: 1.0 / n for f in files}
    for _ in range(6):
        nxt = {f: 0.15 / n for f in files}
        for src, dsts in out_edges.items():
            share = 0.85 * rank[src] / len(dsts)
            for dst in dsts:
                nxt[dst] += share
        rank = nxt

    def priority(path):
        score = rank[path]
        if ENTRY_RE.search(path):
            score *= 1.35
        if app_mod.TEST_PATH_RE.search(path):
            score *= 0.55
        return (score, -path.count("/"), -len(path))

    ordered = sorted(files, key=priority, reverse=True)
    lines = []
    used = 0
    shown = 0
    for path in ordered:
        block = [path] + ["  " + s for s in sigs[path][:14]]
        text = "\n".join(block) + "\n"
        if used + len(text) > max_chars and shown > 0:
            break
        lines.append(text.rstrip("\n"))
        used += len(text)
        shown += 1
    return {"files_total": len(files), "files_shown": shown, "map": "\n".join(lines)}


def call_tool(name, args):
    args = args or {}
    with app_mod.app.app_context():
        es, vs, counts, stamp = app_mod.catalog()

        if name == "list_projects":
            scope = allowed(
                es,
                {
                    "category": args.get("category", ""),
                    "domain": args.get("domain", ""),
                    "tool": args.get("tool", ""),
                },
            )
            summaries = _summaries(scope)
            q = str(args.get("query", "")).strip().lower()
            rows = []
            for pid, e in sorted(scope.items(), key=lambda kv: kv[1]["updated"], reverse=True):
                summary = summaries.get(pid, "")
                if q and q not in (e["name"] + " " + e["root"] + " " + summary + " " + e["preview"][:400]).lower():
                    continue
                rows.append(
                    {
                        "id": pid,
                        "uid": e["uid"],
                        "name": e["name"],
                        "root": e["root"],
                        "label": e["label"],
                        "domains": e["domains"],
                        "tools": sorted(e["tools"]),
                        "updated": e["updated"],
                        "files": e["files"],
                        "commits": e["commits"],
                        "summary": summary,
                    }
                )
            limit = max(1, min(int(args.get("limit", 30)), 100))
            return {"total": len(rows), "projects": rows[:limit], "counts": counts}

        if name == "search":
            raw_q = str(args.get("query", "")).strip()
            mode = str(args.get("mode", "auto"))
            if mode not in ("auto", "projects", "code", "docs", "config", "history", "people"):
                raise ValueError(f"Invalid mode: {mode!r}")
            selected = allowed(
                es,
                {
                    "category": args.get("category", ""),
                    "domain": args.get("domain", ""),
                    "tool": args.get("tool", ""),
                },
            )
            q, qfilters = app_mod.parse_filters(raw_q)
            g.qfilters = qfilters
            if qfilters.get("repo") and args.get("project") is None:
                needle = qfilters["repo"]
                selected = {i: e for i, e in selected.items() if needle in e["name"].lower()}
            pid = _resolve_project(args.get("project"), selected) if args.get("project") is not None else None
            if len(selected) != len(es):
                vs = vs[[j for j, i in enumerate(es) if i in selected]]
                g.limit_ids = ",".join(map(str, selected)) or "0"
            hits = app_mod.results(q, mode, pid, selected, vs)
            limit = max(1, min(int(args.get("limit", 12)), 30))
            enriched = [
                {
                    **h,
                    "project": selected[h["id"]]["name"],
                    "root": selected[h["id"]]["root"],
                }
                for h in hits[:limit]
            ]
            return {"route": getattr(g, "route", mode), "hits": enriched}

        if name == "get_repo_map":
            pid = _resolve_project(args.get("project"), es)
            max_chars = max(500, min(int(args.get("max_chars", 4000)), 16000))
            return {"project": es[pid]["name"], **build_repo_map(pid, app_mod.db(), max_chars=max_chars)}

        if name == "get_project_wiki":
            pid = _resolve_project(args.get("project"), es)
            e = es[pid]
            page = wiki_page(e, es, vs, app_mod.db())
            return {
                "project": {
                    "id": pid,
                    "uid": e["uid"],
                    "name": e["name"],
                    "root": e["root"],
                    "label": e["label"],
                    "domains": e["domains"],
                    "tools": sorted(e["tools"]),
                    "updated": e["updated"],
                },
                "sections": page["sections"],
                "key_files": page["paths"],
                "recent_commits": page["recent"],
                "related": [{"id": i, "name": es[i]["name"]} for i in page["related"]],
                "sources": page["sources"],
            }

        if name == "list_files":
            pid = _resolve_project(args.get("project"), es)
            q = str(args.get("query", "")).lower()
            limit = max(1, min(int(args.get("limit", 100)), 200))
            rows = (
                app_mod.db()
                .execute(
                    "select path,kind from files where project=? and instr(lower(path),?)>0 order by path limit ?",
                    (pid, q, limit + 1),
                )
                .fetchall()
            )
            return {
                "project": es[pid]["name"],
                "files": [dict(r) for r in rows[:limit]],
                "more": len(rows) > limit,
            }

        if name == "read_file":
            pid = _resolve_project(args.get("project"), es)
            path = str(args.get("path", ""))
            if not path:
                raise ValueError("path is required")
            max_chunks = max(1, min(int(args.get("max_chunks", 12)), 40))
            rows = (
                app_mod.db()
                .execute(
                    "select part,start,end,body from files f join chunks c on f.hash=c.hash where f.project=? and f.path=? and c.end>=? order by c.id limit ?",
                    (pid, path, int(args.get("start_line") or 1), max_chunks + 1),
                )
                .fetchall()
            )
            if not rows:
                raise ValueError(f"File not found in index: {path!r}")
            return {
                "project": es[pid]["name"],
                "path": path,
                "sections": [dict(r) for r in rows[:max_chunks]],
                "more": len(rows) > max_chunks,
            }

        raise ValueError(f"Unknown tool: {name!r}")


def handle_message(msg):
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        return None
    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[1]
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": config.CFG.brand_name.lower(), "version": "1.0.0"},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        try:
            result = call_tool(params.get("name"), params.get("arguments"))
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, indent=2)}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main():
    app_mod.WAIT_FOR_MEANING = True
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
        else:
            resp = handle_message(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
