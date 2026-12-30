"""Deep research tests with a scripted model. They run offline on the index from test_explorer."""

import json
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import app as app_mod
import config
import mcp_server
import research
from test_explorer import IndexTest

REPO = "quadruped_rl"


def say(text):
    return [{"message": {"content": text}}]


def call(name, **args):
    return [{"message": {"content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}}]


def ready(url, path, body=None, timeout=90):
    return {"models": []} if path == "ps" else {"capabilities": ["completion", "tools"]}


class ResearchTest(IndexTest):
    def setUp(self):
        self.bodies = []
        self.gaps = []
        self.ids = {e["name"]: i for i, e in self.es.items()}
        for name, fake in (("app.ollama", ready), ("app.embed", self.no_model)):
            patcher = patch(name, side_effect=fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def no_model(*_, **__):
        raise OSError("offline")

    def ask(self, model, q="How does PPO compute observations?", **body):
        def stream(url, path, sent):
            self.bodies.append(json.loads(json.dumps(sent)))
            yield from model(sent)

        with patch("research.ollama_stream", side_effect=stream):
            with self.c.post("/research", json={"q": q, **body}) as r:
                self.assertEqual(r.status_code, 200)
                frames = [
                    f.split("\n") for f in r.get_data(as_text=True).strip().split("\n\n") if f[0] != ":"
                ]
        self.assertFalse(app_mod.research_gate.locked())
        return [(event[7:], json.loads(data[6:])) for event, data in frames]

    def script(self, tool, tasks=1, project=REPO):
        def model(sent):
            if "format" in sent and sent["messages"][0]["content"] == research.REVIEW:
                return say(json.dumps({"tasks": self.gaps}))
            if "format" in sent:
                plan = [{"question": f"Part {n}", "project": project} for n in range(tasks)]
                return say(json.dumps({"tasks": plan}))
            if "tools" not in sent:
                return say("The state is ") + say("doubled [1].")
            if sent["messages"][-1]["role"] == "user" and sent["messages"][-1]["content"] != research.NUDGE:
                return tool
            return say("- It is doubled [S999, S1]")

        return model

    def run_for(self, question, emit=None):
        return research.Run(question, self.es, None, {}, emit, threading.Event())

    def test_answer(self):
        events = self.ask(self.script(call("read_file", project="Quadruped-RL", path="train.py"), tasks=3))
        names = [e for e, _ in events]
        self.assertEqual(names[0], "plan")
        self.assertEqual(names[-5:], ["writing", "sources", "token", "token", "done"])
        steps = [d for e, d in events if e == "step"]
        self.assertEqual(len({s["id"] for s in steps}), 6)
        self.assertEqual({s["task"] for s in steps}, {0, 1, 2})
        self.assertTrue(all(s["state"] != "failed" for s in steps))
        hits = dict(events)["sources"]["hits"]
        self.assertEqual(len(hits), 1)
        self.assertIn(hits[0]["id"], self.es)
        self.assertIn("- It is doubled [1]", self.bodies[-1]["messages"][1]["content"])
        self.assertEqual({b["model"] for b in self.bodies}, {config.CFG.answer_model})
        self.assertEqual({b["options"]["num_ctx"] for b in self.bodies}, {16384})

    def test_follow_up(self):
        self.gaps = [{"question": "Which clip value?", "project": REPO}]
        events = self.ask(self.script(call("list_files", project=REPO), tasks=2))
        self.assertEqual([len(d["tasks"]) for e, d in events if e == "plan"], [2, 1])
        self.assertEqual([d["task"] for e, d in events if e == "task"][-1], 2)

    def test_sources_are_shared(self):
        events = []
        run = self.run_for("ppo", lambda *event: events.append(event))
        for n in range(40):
            run.notebook.add(dict(id=self.ids[REPO], label=str(n), text="", kind="code"))
        greedy = " ".join(f"[S{n}]" for n in range(1, 31))
        with patch("research.ollama_stream", side_effect=lambda *a: say("ok")):
            run.write([{"question": "a"}, {"question": "b"}], [greedy, "- Seen in [S39, S40]"])
        labels = [h["label"] for h in events[0][1]["hits"]]
        self.assertEqual((len(labels), labels[:4]), (research.SOURCES, ["0", "38", "1", "39"]))

    def test_named_projects_and_paths(self):
        run = self.run_for("Compare quadruped_rl and FED_SIM")
        self.assertEqual({self.es[i]["name"] for i in run.named()}, {REPO, "fed_sim"})
        self.assertEqual(run.path(self.ids[REPO], "wrong/test_ppo.py"), "tests/test_ppo.py")

    def test_scope_and_filters(self):
        listing = self.script(call("list_files", project="fed_sim"))
        events = self.ask(listing, project=self.ids[REPO])
        listed = next(m["content"] for m in self.bodies[2]["messages"] if m["role"] == "tool")
        self.assertIn("train.py", listed)
        self.assertTrue(all(h["id"] == self.ids[REPO] for h in dict(events)["sources"]["hits"]))

        real = mcp_server.call_tool
        with patch("mcp_server.call_tool", side_effect=real) as used:
            self.ask(self.script(call("search", query="PPO"), project=""), q="ext:py How does PPO work?")
        queries = [c.args[1]["query"] for c in used.call_args_list if c.args[0] == "search"]
        self.assertTrue(queries and all(q.startswith("ext:py ") for q in queries))
        self.assertTrue(self.bodies[-1]["messages"][1]["content"].endswith("Question: How does PPO work?"))

    def test_bad_calls(self):
        for tool in (
            call("delete_file", path="x"),
            call("read_file", project="nope", path="x"),
            call("search"),
        ):
            events = self.ask(self.script(tool, project=""))
            self.assertEqual(events[-1][0], "done")
            self.assertIn("failed", [d.get("state") for e, d in events if e == "step"])

    def test_steps_are_limited(self):
        turns = iter(range(100))
        plan = self.script(None)

        def model(sent):
            return call("search", query=f"ppo {next(turns)}") if "tools" in sent else plan(sent)

        events = self.ask(model)
        self.assertEqual(events[-1][0], "done")
        self.assertEqual(events[-1][1]["steps"], research.STEPS + 1)

    def test_old_results_are_dropped(self):
        messages = [dict(role="user", content="x")] * 2
        messages += [dict(role="tool", content="y" * 9000) for _ in range(8)]
        research.Run.fit(messages)
        self.assertLess(sum(len(m["content"]) for m in messages), 16384 * 3)
        self.assertEqual(len(messages[-1]["content"]), 9000)

    def test_garbled_call(self):
        plan = self.script(None)

        def model(sent):
            if "tools" in sent:
                raise HTTPError("", 500, "error parsing tool call", {}, None)
            return plan(sent)

        self.assertEqual(self.ask(model)[-1][0], "done")

    def test_failure_and_closing(self):
        with self.assertLogs("app", "ERROR"):
            self.assertEqual(self.ask(self.no_model)[-1][0], "error")

        def endless(url, path, sent):
            while True:
                time.sleep(0.01)
                yield {"message": {"content": "x"}}

        with patch("research.ollama_stream", side_effect=endless):
            r = self.c.post("/research", json={"q": "ppo"}, buffered=False)
            next(r.response)
            reserve = app_mod.reserve
            with patch("app.reserve", side_effect=lambda lock, wait: reserve(lock)):
                self.assertEqual(self.c.post("/research", json={"q": "ppo"}).status_code, 429)
            next(r.response)
            r.close()
            self.assertFalse(app_mod.research_gate.locked())
            time.sleep(0.5)
        self.assertNotIn("research", [t.name for t in threading.enumerate()])

    def test_unavailable(self):
        missing = HTTPError("", 404, "not found", {}, None)
        for problem, words in (
            (missing, "ollama pull"),
            (URLError("refused"), "Ollama is not running"),
            ([{"capabilities": ["completion"]}], "can use tools"),
        ):
            with self.subTest(words), patch("app.ollama", side_effect=problem):
                with patch.object(app_mod.app.logger, "exception"):
                    r = self.c.post("/research", json={"q": "ppo"})
                self.assertEqual(r.status_code, 503)
                self.assertIn(words, r.json["error"])
                self.assertFalse(app_mod.research_gate.locked())
                self.assertTrue(self.search("PPO", mode="code")["hits"])

    def test_busy_gpu(self):
        with (
            patch.object(config.CFG, "research_gpu_index", 0),
            patch("app.subprocess.check_output", return_value=b"900\n"),
        ):
            r = self.c.post("/research", json={"q": "ppo"})
        self.assertEqual(r.status_code, 503)
        self.assertIn("GPU is busy", r.json["error"])

    def test_turned_off(self):
        self.assertTrue(self.catalog["ui"]["research"])
        with patch.object(config.CFG, "research", False):
            self.assertFalse(self.c.get("/catalog").json["ui"]["research"])
            self.assertEqual(self.c.post("/research", json={"q": "ppo"}).status_code, 404)

    def test_ask_keeps_the_context_size_during_research(self):
        def size():
            with patch("app.ollama", return_value={"message": {"content": "Yes [1]."}}) as chat:
                self.assertEqual(
                    self.c.post("/ask", json={"q": "class PPO", "mode": "code"}).status_code, 200
                )
            return chat.call_args.args[2]["options"]["num_ctx"]

        self.assertEqual(size(), 4096)
        with app_mod.research_gate:
            self.assertEqual(size(), 16384)
            with patch.object(config.CFG, "research_url", "http://127.0.0.1:1"):
                self.assertEqual(size(), 4096)


if __name__ == "__main__":
    unittest.main()
