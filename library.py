"""Offline repository metadata. No remote fetches or Git configuration changes."""

from collections import Counter, defaultdict
import json
import os
import re
import sqlite3
import subprocess
import urllib.parse

from collect import cmd
import config
from wiki import key

TOOLS = {
    "Python": r"\.py$",
    "C++": r"\.(?:cpp|hpp|cc|cxx)$",
    "CUDA": r"\.cu[h]?$",
    "Jupyter": r"\.ipynb$",
    "ROS": r"package\.xml$|\.launch$|\.urdf$",
    "CMake": r"cmakelists\.txt$",
    "TypeScript": r"\.tsx?$",
    "Rust": r"\.rs$",
    "Go": r"\.go$",
    "JavaScript": r"\.jsx?$",
    "Docker": r"dockerfile$|docker-compose\.ya?ml$",
}
LIBS = {
    "PyTorch": r"\b(?:torch|pytorch)\b",
    "TensorFlow": r"\btensorflow\b",
    "OpenCV": r"\b(?:cv2|opencv)\b",
    "ROS 2": r"\bros ?2\b|rclpy|rclcpp",
    "MuJoCo": r"mujoco",
    "Isaac Lab": r"isaac.?lab",
    "Gazebo": r"gazebo",
    "JAX": r"\bjax\b",
    "TensorRT": r"tensorrt",
    "NumPy": r"\bnumpy\b",
    "Docker": r"\bdocker\b",
}


def remote(r, which):
    try:
        raw = cmd(r, "config", "--local", "--get", f"remote.{which}.url").decode(errors="replace").strip()
        raw = re.sub(r"^git@([^:]+):", r"https://\1/", raw)
        u = urllib.parse.urlsplit(raw)
        if u.hostname not in ("github.com", "gitlab.com", "bitbucket.org"):
            return ""
        path = u.path.strip("/").removesuffix(".git")
        if re.fullmatch(r"[\w.-]+/[\w.-]+", path):
            return path
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return ""


def classify(e, owner, upstream, nested, shared):
    cfg = config.CFG
    name = e["name"]
    intro = e["preview"][:1600]
    team_label = cfg.team or "Team"
    by_org = bool(owner) and owner.lower() in cfg.team_orgs
    by_pattern = any(re.search(pat, name, re.I) or re.search(pat, intro, re.I) for pat in cfg.team_patterns)
    if by_org or by_pattern:
        reason = (
            f"{team_label} organization in Git origin"
            if by_org
            else f"{team_label} identified in the name or documentation"
        )
        if upstream or shared or re.search(r"forked from|based on the official", intro, re.I):
            return "fork", reason + " and " + (
                "an upstream remote"
                if upstream
                else "shared commit ancestry with another origin"
                if shared
                else "an upstream attribution"
            )
        return "original", reason + "; no fork evidence detected"
    external = set(cfg.external_orgs)
    if nested and (
        owner.lower() in external or re.search("sdk|mujoco|plugin|rasterization|submodule", name, re.I)
    ):
        return "dependency", "Nested checkout with an upstream origin or dependency name"
    if owner.lower() in external:
        return "external", "Recognized upstream Git organization: " + owner
    if re.search(
        r"\b(experimental|experiment|research project|prototype|ablation|pilot study)\b", intro, re.I
    ) or re.search(r"(_exp|_pilot|_experiment)$", name, re.I):
        return "research", "Research or experiment indicators in the project description"
    return "unknown", "Insufficient evidence to assign ownership"


def policy():
    path = config.CFG.data_dir / "ownership.json"
    return json.loads(path.read_text()) if path.exists() else {}


def generate():
    os.umask(0o077)
    cfg = config.CFG
    d = config.ensure_data_dir(cfg)
    db = sqlite3.connect(f"file:{d}/live.db?mode=ro&immutable=1", uri=True)
    db.row_factory = sqlite3.Row
    try:
        stamp = db.execute("select stamp from info").fetchone()[0]
        items = list(db.execute("select * from projects"))
        path = d / "library.json"
        old = json.loads(path.read_text())["items"] if path.exists() else {}
        remotes = {e["root"]: remote(e["root"], "origin") if e["head"] else "" for e in items}
        origins = defaultdict(set)
        for e in items:
            o = remotes[e["root"]]
            if o:
                for (sha,) in db.execute("select sha from commits where project=?", (e["id"],)):
                    origins[sha].add(o)
        out = {}
        for e in items:
            i = e["id"]
            r = e["root"]
            origin = remotes[r]
            owner = origin.split("/")[0]
            shared = bool(origin) and any(
                len(origins[sha]) > 1 for (sha,) in db.execute("select sha from commits where project=?", (i,))
            )
            nested = any(r.startswith(p + "/") for p in remotes)
            upstream = remote(r, "upstream") if e["head"] else ""
            label, reason = classify(e, owner, upstream, nested, shared)
            paths = [row[0] for row in db.execute("select path from files where project=?", (i,))]
            filelist = "\n".join(paths).lower()
            tools = {
                t: next((p for p in paths if re.search(pattern, p, re.I)), None)
                for t, pattern in TOOLS.items()
                if re.search(pattern, filelist, re.M)
            }
            for p, s in db.execute(
                """select f.path,c.body from files f join chunks c on c.hash=f.hash where f.project=? and (f.kind='config' or f.path=?) order by length(f.path),c.id limit 40""",
                (i, e["readme"]),
            ):
                for t, pattern in LIBS.items():
                    if t not in tools and re.search(pattern, s, re.I):
                        tools[t] = p
            text = (e["name"] + " " + e["preview"][:1600]).lower()
            domains = [k for k, v in cfg.domains.items() if re.search(v, text)] or ["Other"]
            out[r] = dict(
                key=key(e),
                label=label,
                reason=reason,
                origin=origin,
                domains=domains,
                tools=tools,
                first=old.get(r, {}).get("first", stamp),
                folders=Counter(p.split("/")[0] + "/" for p in paths if "/" in p).most_common(8),
            )
        tmp = d / "library.tmp"
        tmp.write_text(json.dumps(dict(stamp=stamp, items=out)))
        os.replace(tmp, path)
        print("library", Counter(x["label"] for x in out.values()))
    finally:
        db.close()


if __name__ == "__main__":
    generate()
