"""Discover Git repositories and stage tracked files and commit history."""

import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess as sp

import config

skip = set(
    "miniconda3 miniforge3 pkgs uv_cache tmp envs conda_envs conda_pkgs node_modules build install log venv docker datasets data cache downloads".split()
)
excluded = set(
    "vendor third_party thirdparty build node_modules external venv dist datasets logs generated deps binaries __pycache__ credentials secrets private .git .ssh".split()
)
code = set(
    "py pyx cpp cc h hpp c cxx cu cuh go rs js jsx ts tsx java sh bash lua m swift cs rb kt scala vue sql proto msg srv action launch xacro urdf ipynb pyi php jl r hxx inline inl mm dart".split()
)
cfg_ext = set("yaml yml toml xml cmake gradle".split())
docs = set("md mdx rst txt tex org adoc pdf".split())


def discovery():
    cfg = config.CFG
    audited = cfg.audited
    for r in audited:
        path = Path(r)
        if path.resolve() != path or not (path / ".git").exists():
            print("Skipping missing or redirected audited repository", r, flush=True)
            continue
        yield r
    for base in cfg.roots:
        if not os.path.isdir(base):
            print("Skipping missing scan root", base, flush=True)
            continue
        for root, ds, fs in os.walk(base):
            repo = ".git" in ds or ".git" in fs
            ds[:] = sorted(
                d
                for d in ds
                if not d.startswith(".") and d.lower() not in skip and root[len(base) :].count("/") < 3
            )
            if repo and root not in audited:
                yield root


def git(root, *args):
    return [
        "git",
        "--no-pager",
        "--no-replace-objects",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "log.showSignature=false",
        "-c",
        "core.hooksPath=/dev/null",
        "-C",
        root,
        *args,
    ]


env = dict(
    os.environ, GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL=""
)


def cmd(root, *args):
    return sp.check_output(git(root, *args), env=env, stderr=sp.DEVNULL, timeout=120)


def choose(p, simulation=False):
    parts = p.casefold().split("/")
    n = parts[-1]
    ext = n.rsplit(".", 1)[-1]
    if (
        set(parts) & excluded
        or n.startswith(".")
        or re.search(
            r"(^|[_.-])(secrets?|credentials?|passwd|tokens?|id_rsa|auth_keys|kubeconfig|passwords?|private_key)([_.-]|$)|\.min\.js$",
            n,
        )
    ):
        return
    if simulation and ext in ("world", "sdf"):
        return "config"
    if (
        n
        in [
            "cmakelists.txt",
            "makefile",
            "dockerfile",
            "package.json",
            "pipfile",
            "cargo.toml",
            "go.mod",
            "environment.yml",
            "pom.xml",
            "setup.cfg",
        ]
        or n.startswith("requirements")
        or ext in cfg_ext
    ):
        return "config"
    if n.startswith("readme") or ext in docs:
        return "docs"
    if ext in code:
        return "code"


def decode(b):
    return b.decode("utf8", "replace").replace("\x00", " ")


def scan():
    cfg = config.CFG
    d = config.ensure_data_dir(cfg)
    if cfg.min_free_gb > 0 and shutil.disk_usage(d).free <= cfg.min_free_gb * 1024**3:
        raise RuntimeError(f"Less than {cfg.min_free_gb} GB free on {d}")
    db = sqlite3.connect(d / "stage.sqlite")
    db.executescript("""pragma journal_mode=delete;
 create table if not exists projects(root primary key,head,files,commits,errors);
 create table if not exists files(root,path,hash,kind,primary key(root,path));
 create table if not exists blobs(hash primary key,body blob);
 create table if not exists history(root,sha,day,author,subject);
 create index if not exists hr on history(root);""")
    audited = cfg.audited
    found = list(discovery())
    ok = []
    failed = []
    print("discovered", len(found), flush=True)
    for i, root in enumerate(found):
        try:
            head = cmd(root, "rev-parse", "--verify", "HEAD^{commit}").strip().decode()
            if db.execute(
                "select 1 from projects where root=? and head=? and errors=0", (root, head)
            ).fetchone():
                ok.append(root)
                continue
            tree = cmd(root, "ls-tree", "-rz", head)
            history = cmd(
                root,
                "log",
                "--no-decorate",
                "--no-notes",
                "--max-count=10000",
                "--format=%H%x00%as%x00%an%x00%s",
                head,
            )
            rows = []
            for l in history.split(b"\n"):
                fields = l.decode("utf8", "replace").split("\0", 3)
                if len(fields) == 4:
                    rows.append((root, *fields))
            with db:
                db.execute("delete from files where root=?", (root,))
                db.execute("delete from history where root=?", (root,))
                db.executemany("insert into history values(?,?,?,?,?)", rows)
                count = errors = 0
                with sp.Popen(
                    git(root, "cat-file", "--batch"),
                    env=env,
                    stdin=sp.PIPE,
                    stdout=sp.PIPE,
                    stderr=sp.DEVNULL,
                ) as cat:
                    try:
                        for item in tree.split(b"\0"):
                            if not item:
                                continue
                            meta, name = item.split(b"\t", 1)
                            mode, t, h = meta.split()
                            p = decode(name)
                            kind = choose(p, root in audited)
                            if not kind or mode not in (b"100644", b"100755"):
                                continue
                            key = h.decode()
                            if not db.execute("select 1 from blobs where hash=?", (key,)).fetchone():
                                cat.stdin.write(h + b"\n")
                                cat.stdin.flush()
                                hdr = cat.stdout.readline().split()
                                if len(hdr) != 3:
                                    errors += 1
                                    continue
                                size = int(hdr[2])
                                limit = 20 * 1024**2 if p.lower().endswith(".pdf") else 1048576
                                if size > limit:
                                    while size:
                                        n = min(65536, size)
                                        cat.stdout.read(n)
                                        size -= n
                                    cat.stdout.read(1)
                                    continue
                                body = cat.stdout.read(size)
                                cat.stdout.read(1)
                                if not body or (b"\0" in body and not body.startswith(b"%PDF")):
                                    continue
                                db.execute("insert into blobs values(?,?)", (key, body))
                            db.execute("insert or ignore into files values(?,?,?,?)", (root, p, key, kind))
                            count += 1
                    finally:
                        cat.stdin.close()
                db.execute(
                    "insert or replace into projects values(?,?,?,?,?)",
                    (root, head, count, len(rows), errors),
                )
            ok.append(root)
            print(i, Path(root).name, count, len(rows), errors, flush=True)
        except (sp.SubprocessError, OSError, ValueError) as ex:
            failed.append(root)
            print("skipped", root, type(ex).__name__, flush=True)
    if len(ok) < cfg.min_projects:
        raise RuntimeError(f"Unexpectedly few projects ({len(ok)} < {cfg.min_projects})")
    with db:
        for (root,) in db.execute("select root from projects").fetchall():
            if root not in ok:
                for table in ("projects", "files", "history"):
                    db.execute("delete from " + table + " where root=?", (root,))
        db.execute("delete from blobs where hash not in (select hash from files)")
    db.close()
    print("complete", len(ok), len(failed), flush=True)


if __name__ == "__main__":
    scan()
