"""The optional services beside delta, and whether each is up. delta needs none of them.

    PostgreSQL  delta's own, on 5439 (accounts, infrastructure); or the one DATABASE_URL names
    Qdrant      QDRANT_URL, default http://localhost:6333: vectors of filings, transcripts and news
    Neo4j       NEO4J_HTTP, default http://localhost:7474: who owns, runs and supplies whom
    Kafka       KAFKA_BOOTSTRAP, default localhost:9092: live ticks, news and signals as events

docker/docker-compose.yml in the delta folder starts them (Qdrant by default; Neo4j and Kafka with --profile graph and
--profile stream). Settings come from the environment, or from a .env file in the delta folder. No password is kept in code.
"""
from __future__ import annotations

import json
import os
import socket
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

COLLECTIONS = {"filings": 384, "news": 384, "transcripts": 384}  # 384: all-MiniLM-L6-v2, a small local embedding model


def env_file() -> Path:
    from . import app
    return app.PROJECT / ".env"


def setting(key: str, default: str = "") -> str:
    if os.environ.get(key):
        return os.environ[key]
    try:
        for line in env_file().read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() == key and not line.lstrip().startswith("#"):
                return v.strip().strip('"').strip("'")
    except OSError:
        pass
    return default


def _port(host: str, port: int, wait: float = 0.6) -> bool:
    try:
        with socket.create_connection((host, port), timeout=wait):
            return True
    except OSError:
        return False


def _local(url: str) -> str:
    """localhost as 127.0.0.1: on Windows, localhost tries IPv6 first and waits a second or two when nothing listens."""
    return url.replace("//localhost", "//127.0.0.1")


def _get(url: str, wait: float = 0.8):
    url = _local(url)
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "HedgeDelta/1.0"}), timeout=wait) as f:
        return f.status, f.read()


def qdrant(bootstrap: bool = True) -> tuple[str, str]:
    url = setting("QDRANT_URL", f"http://localhost:{setting('QDRANT_PORT', '6333')}").rstrip("/")
    try:
        _, body = _get(url + "/collections")
        have = {c["name"] for c in json.loads(body)["result"]["collections"]}
    except Exception:
        return "down", url
    made = []
    if bootstrap:
        for name, size in COLLECTIONS.items():
            if name in have:
                continue
            req = urllib.request.Request(_local(f"{url}/collections/{name}"), method="PUT", data=json.dumps({"vectors": {"size": size, "distance": "Cosine"}}).encode(),
                                         headers={"Content-Type": "application/json", "User-Agent": "HedgeDelta/1.0"})
            try:
                urllib.request.urlopen(req, timeout=3).close()
                made.append(name)
            except Exception:
                pass
    note = f"{url}, collections: {', '.join(sorted(have | set(made))) or 'none'}" + (f" (made {', '.join(made)})" if made else "")
    return "up", note


def neo4j() -> tuple[str, str]:
    url = setting("NEO4J_HTTP", "http://localhost:7474")
    try:
        _get(url)
        return "up", url
    except Exception:
        return "down", url


def kafka() -> tuple[str, str]:
    boot = setting("KAFKA_BOOTSTRAP", "localhost:9092")
    host, _, port = boot.split(",")[0].rpartition(":")
    host = "127.0.0.1" if host in ("", "localhost") else host
    return ("up" if _port(host, int(port or 9092)) else "down"), boot


def postgres() -> tuple[str, str]:
    url = setting("DATABASE_URL")
    if url:
        u = urlparse(url)
        where = f"{u.hostname}:{u.port or 5432}/{u.path.lstrip('/')}"  # never the password
        return ("up" if _port("127.0.0.1" if u.hostname in (None, "localhost") else u.hostname, u.port or 5432) else "down"), f"DATABASE_URL {where}"
    return ("up" if _port("127.0.0.1", 5439) else "down"), "delta's own, 127.0.0.1:5439"


def check(bootstrap: bool = True) -> list[tuple[str, str, str]]:
    """(service, up or down, where) for each, checked side by side; a service not running is reported, never an error."""
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(4) as pool:
        got = [pool.submit(f) for f in (postgres, lambda: qdrant(bootstrap), neo4j, kafka)]
        return [(n, *g.result()) for n, g in zip(("PostgreSQL", "Qdrant", "Neo4j", "Kafka"), got)]


def feed() -> str:
    """For the status line: delayed while delta's own live prices are coming, live only with a real exchange feed (not yet)."""
    return "offline" if kafka()[0] == "down" else "delayed"


def lines(bootstrap: bool = True):
    from rich.text import Text

    from . import app

    out = [Text("Services beside delta (optional; docker/docker-compose.yml starts them)", "bold")]
    for name, state, where in check(bootstrap):
        out.append(Text.assemble((f"  {name:<11}", "dim"), (f"{state:<5}", f"bold {app.GAIN}" if state == "up" else "dim"), (f"  {where}", "dim")))
    return out
