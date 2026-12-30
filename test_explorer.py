"""Self-contained end-to-end tests using temporary synthetic Git repositories."""

import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import app as app_mod
import build
import classify
import config
import features
import library
import mcp_server
import meaning
import refresh
import vectors
import wiki


def _fake_embed(texts, **_):
    """Deterministic unit-normalized bag-of-words vectors for repeatable offline ranking."""
    dim = 128
    out = []
    for text in texts:
        text = text.split("Query: ")[-1]
        vec = np.zeros(dim, dtype="float32")
        for tok in re.findall(r"[a-z0-9_]+", text.lower()):
            h = int(hashlib.blake2b(tok.encode(), digest_size=4).hexdigest(), 16)
            vec[h % dim] += 1.0
        norm = float(np.linalg.norm(vec))
        out.append((vec / norm) if norm else vec)
    return np.stack(out)


def _fake_ollama(base_url, path, body=None, timeout=90):
    if path == "ps":
        return {"models": [{"name": "mock"}]}
    if path == "chat":
        if body and body.get("format"):
            content = json.dumps(
                {
                    "overview": {"text": "Synthetic overview from repository README.", "ref": 1},
                    "architecture": {"text": "Core module implements the main algorithm.", "ref": 1},
                    "methods": {"text": "Built with Python and standard tooling.", "ref": 1},
                    "setup": {"text": "Install dependencies with pip install.", "ref": 1},
                }
            )
            return {"message": {"content": content}}
        return {"message": {"content": "Based on the indexed source [1], PPO trains the quadruped policy."}}
    raise AssertionError(f"Unexpected Ollama path: {path}")


def _make_repo(root: Path, files: dict[str, str], author="Alice", message="Initial commit", origin=""):
    root.mkdir(parents=True, exist_ok=True)
    env = dict(
        os.environ,
        GIT_AUTHOR_NAME=author,
        GIT_AUTHOR_EMAIL="dev@example.invalid",
        GIT_COMMITTER_NAME=author,
        GIT_COMMITTER_EMAIL="dev@example.invalid",
    )
    run = lambda *args: subprocess.check_call(
        ["git", "-C", str(root), *args], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    run("init", "-b", "main")
    if origin:
        run("remote", "add", "origin", origin)
    for rel, content in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    run("add", ".")
    run("commit", "-m", message)


class IndexTest(unittest.TestCase):
    """Builds an index of three small repositories."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        ws = base / "workspace"
        data_dir = base / "data"

        _make_repo(
            ws / "quadruped_rl",
            {
                "README.md": (
                    "# Quadruped RL\n\n"
                    "Reinforcement learning locomotion controller for quadruped robots.\n\n"
                    "## Setup\n\nRun `pip install -r requirements.txt` to get started.\n"
                ),
                "core_policy.py": (
                    "class PPOTrainer:\n"
                    "    def reset_policy(self):\n"
                    + "".join(f"        x_{i} = {i} * 2  # buffer padding line\n" for i in range(60))
                    + "        return 0\n\n"
                    "    def compute_observations(self, state):\n"
                    "        return state * 2\n"
                ),
                "train.py": (
                    "from core_policy import PPOTrainer\n\n"
                    "class PPO:\n"
                    "    def compute_observations(self, state):\n"
                    "        return PPOTrainer().compute_observations(state)\n"
                    "\n"
                    "API_KEY = 'sk-secretvalue1234567890abcdef'\n"
                ),
                "tests/test_ppo.py": (
                    "from core_policy import PPOTrainer\n\n"
                    "def test_obs():\n"
                    "    assert PPOTrainer().compute_observations(1) == 2\n"
                ),
                "requirements.txt": "torch==2.4.0\nnumpy==1.26.4\n",
                "secrets.env": "PASSWORD=should_never_be_indexed\n",
            },
            author="Alice",
            message="Add PPO training loop and reward tuning",
            origin="https://github.com/acme-lab/quadruped_rl.git",
        )
        _make_repo(
            ws / "fed_sim",
            {
                "README.md": (
                    "# FedSim\n\n"
                    "Studies slow clients and straggler mitigation in federated learning.\n\n"
                    "## Usage\n\nRun `python simulate.py`.\n"
                ),
                "simulate.py": "def aggregate_updates(weights):\n    return sum(weights)\n",
                "analysis.ipynb": json.dumps(
                    {"cells": [{"cell_type": "code", "source": ["print('federated stragglers')\n"]}]}
                ),
            },
            author="Bob",
            message="Implement straggler benchmark",
            origin="https://github.com/acme-lab/fed_sim.git",
        )
        _make_repo(
            ws / "unitree_ref",
            {
                "README.md": (
                    "# Unitree Reference\n\n"
                    "Upstream simulator assets and terrain navigation guide.\n"
                ),
                "docs/terrain.md": "# Terrain\n\nConfigure rough terrain grids for simulation.\n",
                "CMakeLists.txt": "project(unitree_ref)\n# Uses TensorRT for inference\n",
            },
            author="Upstream Dev",
            message="Import simulator terrain configuration",
            origin="https://github.com/unitreerobotics/unitree_ref.git",
        )

        cfg_path = base / "summer.toml"
        cfg_path.write_text(
            f"""
[brand]
name = "TestLab"
team = "Acme"
headline = "Explore Acme projects"
footer = "Runs locally"
assistant = "Gemma"

[index]
data_dir = {json.dumps(str(data_dir))}
roots = [{json.dumps(str(ws))}]
min_free_gb = 0
min_projects = 3
min_files = 3
min_chunks = 3
min_commits = 3
smoke_query = "quadruped"

[server]
host = "127.0.0.1"
port = 8765
allowed_hosts = ["summer.local", "summer.local:8765"]

[ownership]
team_orgs = ["acme-lab"]
""",
            encoding="utf-8",
        )

        cls.prev_cfg = os.environ.get("SUMMER_CONFIG")
        os.environ["SUMMER_CONFIG"] = str(cfg_path)
        config.reload(cfg_path)
        app_mod.data.cache_clear()
        app_mod.vector.cache_clear()
        features.metadata.cache_clear()

        with (
            patch("build.embed", side_effect=_fake_embed),
            patch("core.embed", side_effect=_fake_embed),
            patch("vectors.embed", side_effect=_fake_embed),
            patch("wiki.ollama", side_effect=_fake_ollama),
        ):
            refresh.main([])
            library.generate()
            wiki.main()
            vectors.main()

        # Questions are embedded by meaning.py. Never reach a real Ollama from the tests.
        fake = patch("meaning.embed", side_effect=_fake_embed)
        fake.start()
        cls.addClassCleanup(fake.stop)
        meaning.load()
        app_mod.app.testing = True
        cls.c = app_mod.app.test_client()
        cls.catalog = cls.c.get("/catalog").get_json()
        cls.es = {p["id"]: p for p in cls.catalog["entries"]}

    @classmethod
    def tearDownClass(cls):
        if cls.prev_cfg is None:
            os.environ.pop("SUMMER_CONFIG", None)
        else:
            os.environ["SUMMER_CONFIG"] = cls.prev_cfg
        config.reload()
        cls.tmp.cleanup()

    def search(self, q, mode="auto", **kw):
        with patch("app.embed", side_effect=_fake_embed), patch("core.embed", side_effect=_fake_embed):
            r = self.c.post("/search", json=dict(q=q, mode=mode, **kw))
        self.assertEqual(r.status_code, 200)
        return r.get_json()


class ExplorerTest(IndexTest):
    def test_catalog_and_ui_config(self):
        self.assertEqual(len(self.es), 3)
        self.assertEqual(self.catalog["ui"]["team"], "Acme")
        self.assertEqual(self.catalog["labels"]["original"], "Acme original")
        by_name = {e["name"]: e for e in self.es.values()}
        self.assertEqual(by_name["quadruped_rl"]["label"], "original")
        self.assertEqual(by_name["unitree_ref"]["label"], "external")
        self.assertIn("Robotics", by_name["quadruped_rl"]["domains"])
        self.assertIn("PyTorch", by_name["quadruped_rl"]["tools"])

    def test_project_and_code_search(self):
        res = self.search("Which project studies slow clients in federated learning?", mode="projects")
        self.assertEqual(self.es[res["hits"][0]["id"]]["name"], "fed_sim")

        for q in ("class PPO", "compute_observations"):
            hit = self.search(q, mode="code")["hits"][0]
            self.assertEqual(self.es[hit["id"]]["name"], "quadruped_rl")
            self.assertIn(q, hit["text"])

    def test_search_by_meaning(self):
        q = "sum weights to aggregate the updates"
        with app_mod.app.app_context():
            (cid, _), *_ = meaning.nearest(q, "code")
            body = app_mod.db().execute("select body from chunks where id=?", (cid,)).fetchone()[0]
        self.assertIn("aggregate_updates", body)
        self.assertIn("simulate.py", [h.get("path") for h in self.search(q, mode="code")["hits"][:2]])
        pid = next(i for i, e in self.es.items() if e["name"] == "quadruped_rl")
        self.assertEqual(set(self.search(q, mode="code", project=pid)["ids"]) - {pid}, set())
        # Exact names never need the model, and words still work without it.
        with patch("meaning.embed", side_effect=AssertionError("embed should not be called")):
            self.assertTrue(self.search("class PPO", mode="code")["hits"])
            self.assertTrue(self.search("compute_observations", mode="code")["hits"])
        with patch("meaning.embed", side_effect=OSError("offline")):
            self.assertTrue(self.search("aggregate updates weights offline", mode="code")["hits"])

    def test_vectors_are_reused(self):
        with patch("vectors.embed", side_effect=AssertionError("nothing changed")):
            vectors.main()
        table = np.load(vectors.files()[1])
        self.assertEqual(len(table), len(list(vectors.passages())))

    def test_compression(self):
        plain = self.c.get("/catalog")
        small = self.c.get("/catalog", headers={"Accept-Encoding": "gzip"})
        self.assertNotIn("Content-Encoding", plain.headers)
        self.assertEqual(gzip.decompress(small.data), plain.data)
        with self.c.get("/explorer.js", headers={"Accept-Encoding": "gzip"}) as script:
            self.assertEqual(script.headers["Content-Encoding"], "gzip")
            tag = script.headers["ETag"]
        with self.c.get("/explorer.js", headers={"If-None-Match": tag}) as again:
            self.assertEqual((again.status_code, again.data), (304, b""))

    def test_chunks_with_bare_carriage_returns(self):
        body = "".join(f"def f{i}():\n    # note\r\r\n    return {i}\r\n\n" for i in range(60))
        found = [(part, text) for part, _, _, text in build.chunks(body, path="a.py") if part]
        self.assertEqual([part for part, _ in found], [f"f{i}" for i in range(60)])
        self.assertTrue(all(f"def {part}()" in text for part, text in found))

    def test_redaction_and_exclusion(self):
        # Secret values inside tracked files are redacted; secret-named files are excluded.
        self.assertEqual(self.search("secretvalue1234567890abcdef", mode="code")["hits"], [])
        self.assertEqual(self.search("should_never_be_indexed", mode="config")["hits"], [])
        pid = next(i for i, e in self.es.items() if e["name"] == "quadruped_rl")
        files = self.c.post("/files", json={"project": pid}).get_json()["files"]
        paths = {f["path"] for f in files}
        self.assertNotIn("secrets.env", paths)
        sections = self.c.post("/files", json={"project": pid, "path": "train.py"}).get_json()["sections"]
        joined = "\n".join(s["body"] for s in sections)
        self.assertIn("[redacted]", joined)
        self.assertNotIn("sk-secretvalue", joined)

    def test_notebook_and_metadata_search(self):
        self.assertTrue(self.search("training", mode="history")["hits"])
        self.assertTrue(self.search("Bob", mode="people")["hits"])
        self.assertTrue(self.search("TensorRT", mode="config")["hits"])
        self.assertTrue(self.search("terrain", mode="docs")["hits"])
        self.assertTrue(self.search("stragglers", mode="code")["hits"])

    def test_routing_and_scope(self):
        for q, expected in [
            ("class PPO", "code"),
            ("Who worked on fed_sim?", "people"),
            ("Which projects use TensorRT?", "config"),
            ("What changed this month?", "history"),
            ("How do I run quadruped_rl?", "docs"),
            ("quadruped_rl", "projects"),
        ]:
            with self.subTest(q=q):
                r = self.search(q)
                self.assertEqual(r["route"], expected)
                self.assertTrue(r["hits"])

        scoped = self.search("PPO", category="team")
        self.assertTrue(scoped["ids"])
        self.assertTrue(all(self.es[i]["label"] in ("original", "fork") for i in scoped["ids"]))
        self.assertEqual(self.search("PPO", domain="NonExistentDomain")["ids"], [])

    def test_wiki_and_ask(self):
        for e in self.es.values():
            page = self.c.post("/wiki", json={"project": e["id"]}).get_json()
            self.assertIn("overview", page["sections"])
            for sec in page["sections"].values():
                self.assertTrue(1 <= sec["ref"] <= len(page["sources"]))

        with (
            patch("app.embed", side_effect=_fake_embed),
            patch("core.embed", side_effect=_fake_embed),
            patch("app.ollama", side_effect=_fake_ollama),
        ):
            r = self.c.post("/ask", json={"q": "How is PPO implemented?", "mode": "code"})
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertIn("[1]", body["answer"])
        self.assertTrue(body["hits"])

    def test_ask_streaming_sse(self):
        def fake_stream(base_url, path, body, timeout=360):
            self.assertTrue(body["stream"])
            yield {"message": {"content": "PPO "}, "done": False}
            yield {"message": {"content": "trains [1]."}, "done": False}
            yield {"message": {"content": ""}, "done": True}

        with (
            patch("app.embed", side_effect=_fake_embed),
            patch("core.embed", side_effect=_fake_embed),
            patch("app.ollama_stream", side_effect=fake_stream),
        ):
            with self.c.post("/ask", json={"q": "How is PPO implemented?", "mode": "code", "stream": True}) as r:
                self.assertEqual(r.status_code, 200)
                self.assertIn("text/event-stream", r.content_type)
                raw = r.get_data(as_text=True)

        events = []
        for frame in raw.strip().split("\n\n"):
            ev, data = "", ""
            for line in frame.splitlines():
                if line.startswith("event: "):
                    ev = line[7:]
                elif line.startswith("data: "):
                    data = line[6:]
            events.append((ev, json.loads(data)))

        self.assertEqual([ev for ev, _ in events], ["sources", "token", "token", "done"])
        self.assertTrue(events[0][1]["hits"])
        self.assertEqual("".join(d["text"] for ev, d in events if ev == "token"), "PPO trains [1].")
        self.assertFalse(app_mod.gate.locked())

    def test_mcp_server(self):
        init = mcp_server.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}
        )
        self.assertEqual(init["result"]["protocolVersion"], "2025-03-26")
        self.assertIsNone(mcp_server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}))

        tools = mcp_server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
        self.assertEqual(
            {t["name"] for t in tools},
            {"list_projects", "search", "get_repo_map", "get_project_wiki", "list_files", "read_file"},
        )

        def call(tool_name, arguments):
            resp = mcp_server.handle_message(
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": tool_name, "arguments": arguments}}
            )["result"]
            return resp["isError"], json.loads(resp["content"][0]["text"]) if not resp["isError"] else resp["content"][0]["text"]

        err, listed = call("list_projects", {"category": "team"})
        self.assertFalse(err)
        self.assertEqual(listed["total"], 2)

        # Verify search works even when Ollama embedding fails (lexical fallback).
        with patch("app.embed", side_effect=OSError("ollama offline")):
            err, found = call("search", {"query": "federated learning", "mode": "projects"})
        self.assertFalse(err)
        self.assertEqual(found["hits"][0]["project"], "fed_sim")

        err, code_hits = call("search", {"query": "class PPO", "mode": "code"})
        self.assertFalse(err)
        self.assertEqual(code_hits["hits"][0]["project"], "quadruped_rl")

        err, wiki_data = call("get_project_wiki", {"project": "quadruped_rl"})
        self.assertFalse(err)
        self.assertIn("overview", wiki_data["sections"])

        err, files_data = call("list_files", {"project": "quadruped_rl"})
        self.assertFalse(err)
        self.assertIn("train.py", {f["path"] for f in files_data["files"]})

        err, file_data = call("read_file", {"project": "quadruped_rl", "path": "train.py"})
        self.assertFalse(err)
        self.assertIn("[redacted]", "\n".join(s["body"] for s in file_data["sections"]))

        err, msg = call("read_file", {"project": "missing_repo", "path": "x.py"})
        self.assertTrue(err)
        self.assertIn("Unknown project", msg)

        err, rmap = call("get_repo_map", {"project": "quadruped_rl"})
        self.assertFalse(err)
        self.assertIn("core_policy.py", rmap["map"])
        self.assertIn("class PPOTrainer:", rmap["map"])
        self.assertLess(rmap["map"].index("core_policy.py"), rmap["map"].index("tests/test_ppo.py"))

    def test_ast_chunking_filters_and_fast_routing(self):
        # Large Python class splits on methods and preserves enclosing scope in `part`.
        hits = self.search("PPOTrainer compute_observations", mode="code")["hits"]
        self.assertTrue(hits)
        self.assertTrue(any("PPOTrainer.compute_observations" in h["label"] for h in hits))
        # Implementation files rank ahead of tests/ unless tests are queried.
        self.assertFalse(hits[0]["path"].startswith("tests/"))

        # Markdown headings are preserved in chunk labels.
        doc_hits = self.search("pip install", mode="docs")["hits"]
        self.assertTrue(any("Setup" in h["label"] for h in doc_hits))

        # Zoekt-style inline filters narrow search cleanly.
        self.assertTrue(all(self.es[h["id"]]["name"] == "fed_sim" for h in self.search("repo:fed_sim aggregate")["hits"] if h["kind"] == "code"))
        self.assertTrue(all(h["path"].endswith(".py") for h in self.search("lang:python compute_observations")["hits"] if h["kind"] == "code"))
        self.assertTrue(all("docs/" in h["path"] for h in self.search("path:docs/ terrain")["hits"] if h["kind"] == "docs"))
        author_hits = self.search("author:Bob straggler")["hits"]
        self.assertTrue(author_hits and all("Bob" in h["label"] for h in author_hits))

        # Auto routing for code/config/history/people does NOT block on Ollama embed.
        app_mod.vector.cache_clear()
        with patch("app.embed", side_effect=AssertionError("embed should not be called")):
            for q, expected in [
                ("class PPO", "code"),
                ("Which projects use TensorRT?", "config"),
                ("What changed this month?", "history"),
                ("Who worked on fed_sim?", "people"),
            ]:
                r = self.c.post("/search", json={"q": q, "mode": "auto"}).get_json()
                self.assertEqual(r["route"], expected)
                self.assertTrue(r["hits"])

    def test_manual_classify_cli(self):
        target = next(e for e in self.es.values() if e["name"] == "unitree_ref")
        classify.main([target["uid"], "fork"])
        updated = {e["id"]: e for e in self.c.get("/catalog").get_json()["entries"]}
        self.assertEqual(updated[target["id"]]["label"], "fork")
        self.assertTrue(updated[target["id"]]["manual"])
        classify.main([target["uid"], "auto"])
        reverted = {e["id"]: e for e in self.c.get("/catalog").get_json()["entries"]}
        self.assertEqual(reverted[target["id"]]["label"], "external")
        self.assertFalse(reverted[target["id"]]["manual"])

    def test_missing_index_error(self):
        missing_dir = Path(self.tmp.name) / "empty_data"
        with patch.object(config.CFG, "data_dir", missing_dir):
            r = self.c.get("/catalog")
            self.assertEqual(r.status_code, 503)
            self.assertIn("refresh.py", r.get_json()["error"])

    def test_security_guards(self):
        for base in ("http://127.0.0.1:8765", "http://summer.local", "http://summer.local:8765"):
            with self.c.get("/", base_url=base) as home_res:
                self.assertEqual(home_res.status_code, 200)
            for origin, status in [(base, 200), ("http://evil.local:8765", 403)]:
                r = self.c.post(
                    "/search",
                    base_url=base,
                    headers={"Origin": origin},
                    json={"mode": "code", "q": "PPO"},
                )
                self.assertEqual(r.status_code, status)
        with self.c.get("/", base_url="http://summer.local:9999") as bad_port:
            self.assertEqual(bad_port.status_code, 403)
        self.assertEqual(self.c.get("/catalog", headers={"Host": "foo.invalid"}).status_code, 403)
        self.assertEqual(self.c.post("/search", json={"stamp": -1}).status_code, 409)
        self.assertEqual(self.c.post("/search", json={"project": -1}).status_code, 400)
        self.assertEqual(self.c.post("/search", json={"mode": "invalid"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
