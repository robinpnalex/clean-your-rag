"""Evidence selection for discovery, the project wiki and cross-index queries."""

from contextlib import closing
import datetime
import functools
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from flask import abort, g
import numpy as np

import config
from library import policy
from meaning import suits
from wiki import evidence


@functools.lru_cache(maxsize=3)
def metadata(lib_path, libstamp, override):
    return json.loads(Path(lib_path).read_text(encoding="utf-8"))["items"], policy()


def annotate(es):
    cfg = config.CFG
    d = cfg.data_dir
    lib_file = d / "library.json"
    file = d / "ownership.json"
    if lib_file.exists():
        items, custom = metadata(
            str(lib_file),
            lib_file.stat().st_mtime_ns,
            file.stat().st_mtime_ns if file.exists() else 0,
        )
    else:
        items, custom = {}, policy()
    labels = cfg.labels
    out = {}
    for i, e in es.items():
        row = items.get(e["root"], {})
        if row.get("key") != _wiki_key(e):
            row = dict(
                label="unknown",
                reason="Metadata refresh pending",
                domains=["Other"],
                tools={},
                first=0,
                folders=[],
                origin="",
            )
        label = custom.get(e["root"])
        out[i] = {
            **e,
            **row,
            "uid": hashlib.sha256(e["root"].encode()).hexdigest()[:16],
            "manual": label in labels,
        }
        if label in labels:
            out[i].update(label=label, reason="Manually classified by an administrator")
    return out


def _wiki_key(e):
    from wiki import key

    return key(e)


def saved(e):
    d = config.CFG.data_dir
    if not (d / "wiki.sqlite").exists():
        return
    with closing(sqlite3.connect(f"file:{d}/wiki.sqlite?mode=ro", uri=True)) as c:
        r = c.execute("select content from pages where k=?", (_wiki_key(e),)).fetchone()
        if r:
            return json.loads(r[0])


def wiki_page(e, es, vs, db):
    cache = saved(e)
    if cache is None:
        sources, paths = evidence(db, e)
        cache = dict(sources=sources, paths=paths, sections={})
    ids = list(es)
    scores = vs @ vs[ids.index(e["id"])]
    near = []
    names = {e["name"].lower()}
    for j in np.argsort(-scores):
        x = es[ids[j]]
        if x["name"].lower() in names or scores[j] < 0.39:
            continue
        names.add(x["name"].lower())
        near.append(x["id"])
        if len(near) >= 4:
            break
    recent = [
        dict(r)
        for r in db.execute(
            "select day,author,sha,subject from commits where project=? order by day desc,id limit 4",
            (e["id"],),
        )
    ]
    # Only present setup steps when the cited passage actually documents use.
    setup = cache["sections"].get("setup")
    if setup:
        excerpt = cache["sources"][setup["ref"] - 1]
        if not re.search(
            r"(?i)install|usage|quick.?start|getting started|prerequis|setup|how to run|pip |conda |python[3 ]|npm |docker |colcon |ros2 launch|make ",
            excerpt["text"][:1250],
        ):
            cache["sections"].pop("setup")
    return dict(**cache, related=near, recent=recent)


def allowed(es, body):
    if any(not isinstance(body.get(k, ""), str) for k in ("category", "domain", "tool")):
        abort(400)
    label = body.get("category")
    domain = body.get("domain")
    tool = body.get("tool")
    return {
        i: e
        for i, e in es.items()
        if (not domain or domain in e["domains"])
        and (not tool or tool in e["tools"])
        and (not label or (label == "team" and e["label"] in ("original", "fork")) or e["label"] == label)
    }


def prefer(e):
    return 0.04 if e["label"] in ("original", "fork") else -0.012 if e["label"] == "dependency" else 0


def intent(q):
    s = q.lower()
    if re.search(
        r"\b(changed|recent|commits?|updates?|yesterday|this (week|month)|last (week|month)|activity)\b", s
    ):
        return "history"
    if re.search(r"\b(who|authors?|maintainers?|contributors?|worked on|wrote)\b", s):
        return "people"
    if re.search(
        r"\b(install|getting started|tutorial|instructions|setup|set up|run|build|documentation|guide)\b",
        s,
    ):
        return "docs"
    if re.search(
        r"\b(depend\w*|libraries|requirements|packages?|imports?|uses?|using|require|frameworks?|tensorrt|opencv|pytorch|torch)\b",
        s,
    ):
        return "config"
    if re.search(
        r"\b(implemented|implementation|implement|function|reward|class|def|source|code|defined|method|algorithm|ppo)\b|\w_\w|\.(py|cpp|ts|js|hpp|cu)\b",
        s,
    ):
        return "code"
    if re.match(r"\s*(how|where)\b", s) and suits(q):
        return "code"
    return "projects"


def within(q):
    today = datetime.date.today()
    start = None
    end = today + datetime.timedelta(days=1)
    if "this month" in q:
        start = today.replace(day=1)
    elif "last month" in q:
        end = today.replace(day=1)
        start = (end - datetime.timedelta(days=1)).replace(day=1)
    elif "this week" in q:
        start = today - datetime.timedelta(days=today.weekday())
    elif "last week" in q:
        end = today - datetime.timedelta(days=today.weekday())
        start = end - datetime.timedelta(days=7)
    elif "today" in q:
        start = today
    elif "yesterday" in q:
        end = today
        start = end - datetime.timedelta(days=1)
    return (str(start), str(end)) if start else None


def subject(q):
    q = re.sub(
        r"(?i)\b(this month|last month|last week|this week|yesterday|today|recently|recent|changes?|changed|week|month|authors?|contributors?|wrote|commits?|updates?|did|has|have|had|been|worked|work|on|what|which|who|how|do|does|i|we|you|can|show|me|is|there|any|anyone|are|the|a|an|where|find|uses?|using|use|implemented|implementations?|from|scratch|projects?|repos?|our|setup|run|to|in|for|of|and|with|here|please|give|dependencies|about|tell|similar|like)\b",
        " ",
        q,
    )
    return " ".join(q.strip(" ?!.,").split())


DOC_EXTS = {"md", "mdx", "rst", "txt", "tex", "org", "adoc", "pdf"}
CFG_EXTS = {"yaml", "yml", "toml", "xml", "cmake", "gradle", "json"}


def smart(q, pid, es, vs, rank, overview, search_files, git_results, db, fast_rank=None):
    qfilters = getattr(g, "qfilters", {}) or {}
    if qfilters.get("author") and not qfilters.get("path") and not qfilters.get("exts"):
        route = "history"
    elif qfilters.get("path") or qfilters.get("exts"):
        exts = set(qfilters.get("exts") or ())
        if exts and exts <= DOC_EXTS:
            route = "docs"
        elif exts and exts <= CFG_EXTS:
            route = "config"
        else:
            route = "code"
    else:
        route = "projects" if any(e["name"].lower() == q.lower() for e in es.values()) else intent(q)
    focus = subject(q)
    if route == "config" and re.match(r"(?i)\s*(which|what)\b.*\bprojects?\b", q) and len(focus.split()) > 3:
        route = "projects"
    g.route = route
    if not es:
        return []
    named = [
        i
        for i in es
        if len(es[i]["name"]) > 2 and re.search(r"(?<!\w)" + re.escape(es[i]["name"]) + r"(?!\w)", q, re.I)
    ]
    named.sort(key=lambda i: -len(es[i]["name"]))
    ranker = (fast_rank or rank) if route in ("code", "config", "history", "people") else rank
    order = [pid] if pid else ranker(focus or q, es, vs)
    if named and not pid:
        order = list(dict.fromkeys(named + order))
    top = pid or (
        named[0]
        if named
        and (
            focus.lower() == es[named[0]]["name"].lower()
            or re.search("[_0-9-]", es[named[0]]["name"])
            or es[named[0]]["name"] in q
        )
        else None
    )
    if (
        route == "code"
        and not pid
        and top
        and not re.search(r"[_0-9-]", es[top]["name"])
        and not re.search(r"(?i)\b(?:in|inside|within|of)\s+" + re.escape(es[top]["name"]) + r"\b", q)
    ):
        top = None
    if route == "projects" and "similar" in q.lower() and named and not pid:
        reference = vs[list(es).index(named[0])]
        order = [
            i
            for i, v in sorted(zip(es, vs @ reference), key=lambda pair: -pair[1])
            if es[i]["name"].lower() != es[named[0]]["name"].lower()
        ]
    if not pid:
        seen = set()
        order = [
            i for i in order if es[i]["name"].lower() not in seen and not seen.add(es[i]["name"].lower())
        ]

    projects = [overview(es[i]) for i in order[:8]]
    if route == "people":
        persons = git_results(focus, "people", pid, es) if focus and not top else []
        if persons:
            return persons[:12] + projects[:2]
        found = []
        for i in order[: 1 if top else 4]:
            found += git_results("", "people", i, es)[:4]
        return found + projects[: 1 if top else 2]
    if route == "history":
        dates = within(q.lower())
        if dates and not qfilters.get("author"):
            sql = (
                "select * from commits where day>=? and day<? and project in ("
                + ",".join(map(str, [top] if top else list(es)))
                + ") order by day desc,id limit 30"
            )
            return [
                dict(
                    id=r["project"],
                    kind="history",
                    label=r["day"] + " · " + r["author"] + " · " + r["sha"][:10],
                    text=r["subject"],
                    sha=r["sha"],
                )
                for r in db.execute(sql, dates)
            ]
        return git_results("" if top else focus, "history", top, es)[:20]
    if route == "docs":
        if qfilters.get("path") or qfilters.get("exts"):
            docs = search_files(focus or q, "docs", top, es)
            return docs[:12] + projects[:3]
        docs = []
        for i in order[: 1 if top else 3]:
            for term in ["installation", "getting started", "usage", "setup"]:
                hits = search_files(term, "docs", i, es)
                if hits:
                    docs.extend(hits[:2])
                    break
        return docs + projects[:4]
    if route in ("code", "config"):
        needle = focus or q
        if top:
            needle = re.sub(re.escape(es[top]["name"]), "", needle, flags=re.I).strip()
        needle = re.sub(r"(?i)\b(function|library|framework|defined|source code)\b", " ", needle).strip()
        if route == "code" and len(needle.split()) > 1 and " for " in needle.lower():
            needle = re.split(" for ", needle, flags=re.I)[0].strip()
        if route == "code" and "reward" in needle.lower() and "function" in q.lower():
            needle = "reward"
        hits = search_files(needle, route, top, es, ask=q)
        if route == "code" and suits(q) and not qfilters:
            hits = hits[:9] + search_files(needle, "docs", top, es, ask=q)[:3]
        if route == "config":
            hits += search_files(needle, "code", top, es)[:5]
        if route == "code" and not hits and not qfilters.get("exts"):
            hits = search_files(needle, "docs", top, es)
        if "reward" in needle.lower() and re.search("(?i)quadruped|locomotion|legged|robot", q):
            hits.sort(
                key=lambda h: (
                    "robot" not in h["label"].lower() and "legged" not in h["label"].lower(),
                    -prefer(es[h["id"]]),
                )
            )
        else:
            hits.sort(key=lambda h: h["kind"] != route)
        seen = set()
        unique = []
        more = []
        for hit in hits:
            (more if hit["id"] in seen else unique).append(hit)
            seen.add(hit["id"])
        hits = unique + more
        return hits[:12] + projects[:3]
    if not focus or "similar" in q.lower():
        return projects
    docs = search_files(focus, "docs", pid, es, ask=q)
    code = search_files(focus, "code", pid, es, ask=q)
    # A sentence describing behaviour is usually about code, unless it asks for projects.
    if len(q.split()) > 4 and suits(q) and not re.search(r"(?i)\b(projects?|repos?|repositor(y|ies))\b", q):
        return projects[:2] + code[:5] + docs[:3] + projects[2:]
    return projects[:3] + docs[:2] + code[:2] + projects[3:]
