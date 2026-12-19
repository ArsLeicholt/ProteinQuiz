"""Shared helpers for the ProteinQuiz data pipeline.

- Paths are project-relative (resolved from this file), never from the working directory.
- Every remote record is cached under input/databases/<source>/ with its SHA-256, so a later
  run reproduces the same inputs and the provenance table can name the exact bytes used.
- Every table written to the working database gets a provenance row.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import sqlite3
import time
import urllib.parse
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "tools" / "data_protein_quiz.sqlite"
CACHE = ROOT / "input" / "databases"
SEED = 18122068  # 18 Dec 2026 as DDMMYYYY + 42 (project rule)

_session = requests.Session()
_session.headers["User-Agent"] = "ProteinQuiz-data-pipeline/0.1 (educational, non-commercial)"
_last_call: dict[str, float] = {}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def cached_get(source: str, url: str, *, min_interval: float = 0.25, refresh: bool = False,
               allow_404: bool = False) -> bytes | None:
    """GET a URL once and keep the bytes under input/databases/<source>/.

    The file name is the SHA-256 of the URL, and a sidecar .json records URL, retrieval time
    and content hash. A 404 is returned as None only when allow_404 is set; every other
    failure raises, so a failed download can never pass as an empty record.
    """
    folder = CACHE / source
    folder.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(url.encode()).hexdigest()[:24]
    body_path = folder / f"{key}.bin"
    meta_path = folder / f"{key}.json"
    if body_path.exists() and meta_path.exists() and not refresh:
        meta = json.loads(meta_path.read_text())
        data = body_path.read_bytes()
        if sha256_bytes(data) != meta["sha256"]:
            raise RuntimeError(f"cache file {body_path} does not match its recorded hash")
        return data
    if meta_path.exists() and not refresh:
        meta = json.loads(meta_path.read_text())
        if meta.get("status") == 404:
            if allow_404:
                return None
            raise RuntimeError(f"404 for {url}")
    wait = min_interval - (time.time() - _last_call.get(source, 0.0))
    if wait > 0:
        time.sleep(wait)
    for attempt in range(4):
        resp = _session.get(url, timeout=120)
        _last_call[source] = time.time()
        if resp.status_code in (429, 500, 502, 503, 504):
            time.sleep(2 ** attempt * 2)
            continue
        break
    meta = {"url": url, "status": resp.status_code,
            "retrieved": _dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    if resp.status_code == 404:
        meta_path.write_text(json.dumps(meta, indent=1))
        if allow_404:
            return None
        raise RuntimeError(f"404 for {url}")
    resp.raise_for_status()
    data = resp.content
    expected = resp.headers.get("Content-Length")
    if expected is not None and "gzip" not in resp.headers.get("Content-Encoding", "") \
            and int(expected) != len(data):
        raise RuntimeError(f"short download for {url}: {len(data)} of {expected} bytes")
    meta["sha256"] = sha256_bytes(data)
    meta["bytes"] = len(data)
    body_path.write_bytes(data)
    meta_path.write_text(json.dumps(meta, indent=1))
    return data


def get_json(source: str, url: str, **kw):
    data = cached_get(source, url, **kw)
    return None if data is None else json.loads(data)


def quote(s: str) -> str:
    return urllib.parse.quote(s, safe="")


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("""CREATE TABLE IF NOT EXISTS provenance (
        table_name TEXT NOT NULL, producing_script TEXT NOT NULL, input_files TEXT NOT NULL,
        parameters TEXT NOT NULL, row_count INTEGER NOT NULL, timestamp TEXT NOT NULL)""")
    return con


def write_table(con: sqlite3.Connection, name: str, rows: list[dict], *, script: str,
                inputs: list[str], params: dict) -> None:
    """Write rows to table `name`. An existing table of that name is renamed to
    `<name>__v<timestamp>` first (never silently overwritten), and a provenance row is added."""
    if not rows:
        raise ValueError(f"refusing to write empty table {name}")
    cols = list(rows[0].keys())
    for r in rows:
        if list(r.keys()) != cols:
            raise ValueError(f"row keys differ in table {name}: {list(r.keys())} vs {cols}")
    exists = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
    if exists:
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        con.execute(f'ALTER TABLE "{name}" RENAME TO "{name}__v{stamp}"')
    con.execute(f'CREATE TABLE "{name}" ({", ".join(chr(34) + c + chr(34) for c in cols)})')
    con.executemany(
        f'INSERT INTO "{name}" VALUES ({", ".join("?" for _ in cols)})',
        [[json.dumps(v) if isinstance(v, (list, dict)) else v for v in r.values()] for r in rows])
    con.execute("INSERT INTO provenance VALUES (?,?,?,?,?,?)",
                (name, script, json.dumps(inputs), json.dumps(params, sort_keys=True), len(rows),
                 _dt.datetime.now().astimezone().isoformat(timespec="seconds")))
    con.commit()
