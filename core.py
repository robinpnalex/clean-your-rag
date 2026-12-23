"""Local Ollama clients and text cleanup."""

import json
import re
import urllib.request as http

import numpy as np

import config


def ollama(base_url, path, body=None, timeout=90):
    url = f"{base_url.rstrip('/')}/api/{path}"
    req = http.Request(
        url, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with http.urlopen(req, timeout=timeout) as res:
        return json.load(res)


def ollama_stream(base_url, path, body, timeout=360):
    url = f"{base_url.rstrip('/')}/api/{path}"
    req = http.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with http.urlopen(req, timeout=timeout) as res:
        for raw in res:
            line = raw.strip()
            if line:
                yield json.loads(line)


def embed(xs, timeout=90):
    cfg = config.CFG
    return np.array(
        ollama(
            cfg.embed_url,
            "embed",
            dict(
                model=cfg.embed_model,
                input=xs,
                keep_alive=-1,
                options=dict(
                    num_ctx=cfg.embed_num_ctx,
                    num_gpu=cfg.embed_num_gpu,
                    num_thread=cfg.embed_num_thread,
                ),
            ),
            timeout=timeout,
        )["embeddings"],
        dtype="float32",
    )


def clean(t):
    t = re.sub(r"(?is)<!--.*?-->|-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----", " ", t)
    t = re.sub(
        r"(?im)^.*(?:password|secret|api[_-]?key|access[_-]?token|bearer\s|ghp_|github_pat_|sk-[\w-]{16}).*$",
        " ",
        t,
    )
    t = re.sub(r"!\[.*?\]\(.*?\)|https?://\S+|<[^>]+>|\[!\[.*", " ", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    return " ".join(t.replace("**", "").split())
