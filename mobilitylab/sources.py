"""Downloads, validation and bounded on-disk caches for public inputs."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import tempfile
from threading import Lock
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache"
CONFIG = json.loads((ROOT / "conf/sources.json").read_text())
AGENT = "GrandeRegionMobilityLab/1.0 (public transit data analysis)"


def atomic_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with file:
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            file.write(data.encode())
        os.replace(file.name, path)
    finally:
        Path(file.name).unlink(missing_ok=True)


def sha(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def download(url: str, dest: Path, *, ttl: int | None = None,
             max_bytes: int = 450_000_000, native_gzip: bool = False) -> Path:
    if dest.exists() and (ttl is None or time.time() - dest.stat().st_mtime < ttl):
        return dest
    if urlsplit(url).scheme != "https":
        raise ValueError("Source URL must use HTTPS")
    dest.parent.mkdir(parents=True, exist_ok=True)
    request = Request(url, headers={"Accept-Encoding": "gzip", "User-Agent": AGENT})
    tmp = None
    try:
        with urlopen(request, timeout=45) as response:
            if urlsplit(response.url).scheme != "https":
                raise ValueError("Non-HTTPS redirect")
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
                tmp = Path(f.name)
                size = 0
                while chunk := response.read(1024 * 1024):
                    size += len(chunk)
                    if size > max_bytes:
                        raise ValueError(f"Download exceeded {max_bytes} bytes")
                    f.write(chunk)
        with tmp.open("rb") as f:
            is_gzip = f.read(2) == b"\x1f\x8b"
        if native_gzip == is_gzip:
            os.replace(tmp, dest)
        else:
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
                converted = Path(f.name)
            try:
                reader = gzip.open if is_gzip else open
                writer = gzip.open if native_gzip else open
                with reader(tmp, "rb") as source, writer(converted, "wb") as target:
                    length = 0
                    while chunk := source.read(1024 * 1024):
                        length += len(chunk)
                        if length > max_bytes * 12:
                            raise ValueError("Uncompressed input exceeds limit")
                        target.write(chunk)
                os.replace(converted, dest)
            finally:
                converted.unlink(missing_ok=True)
        return dest
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def fetch_index(days: int, workers: int = 3) -> tuple[list[dict], list[dict]]:
    path = download(CONFIG["historical_fr"], CACHE / "nomade-index.json",
                    ttl=1800, max_bytes=2_000_000)
    entries = json.loads(path.read_text())["fichiers"]
    entries = sorted(entries, key=lambda row: row["date"])[-days:]
    lock = Lock()
    next_start = 0.0

    def pace() -> None:
        nonlocal next_start
        # The provider publishes a limit of 30 requests per ten seconds per IP.
        # Space starts even when a runner downloads files very quickly.
        with lock:
            slot = max(time.monotonic(), next_start)
            next_start = slot + 0.6
        time.sleep(max(0.0, slot - time.monotonic()))

    def fetch(row: dict) -> dict:
        day = date.fromisoformat(row["date"]).isoformat()
        url = f"https://api.trainnomade.fr/donnees/v1/retards/{day}.csv"
        filename = CACHE / "nomade" / f"{day}.csv.gz"
        for attempt in range(3):
            try:
                if not filename.exists():
                    pace()
                download(url, filename, max_bytes=70_000_000, native_gzip=True)
                return {"date":day,"file":str(filename),"sha256":sha(filename),
                        "lignes":row["lignes"],"trains":row["trains"]}
            except HTTPError as err:
                if attempt==2 or err.code not in {429,502,503,504}:
                    return {"date":day,"error":str(err)}
                retry_after = err.headers.get("Retry-After","")
                if retry_after and (not retry_after.isdigit() or int(retry_after)>45):
                    return {"date":day,"error":str(err)}
                delay = int(retry_after) if retry_after else 5 * (2**attempt)
                time.sleep(delay)
            except (URLError, OSError, ValueError) as err:
                return {"date":day,"error":str(err)}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(fetch, entries))
    return ([row for row in results if "file" in row],
            [row for row in results if "error" in row])


def feed_url(feed: dict) -> str:
    if "url" in feed:
        return feed["url"]
    catalog = download(feed["catalog"], CACHE / "catalogs" / (feed["id"] + ".json"),
                       ttl=1800, max_bytes=8_000_000)
    resources = json.loads(catalog.read_text())["resources"]
    candidates = []
    for row in resources:
        fmt = str(row.get("format","")).lower().strip(".")
        name = (row.get("title") or "").lower()
        url = row.get("url") or ""
        if "gtfs-rt" in name or "netex" in name or "protobuf" in fmt:
            continue
        if fmt == "gtfs" or (fmt == "zip" and ("gtfs" in name or "gtfs" in url.lower())):
            candidates.append(row)
    if not candidates:
        raise ValueError("No compatible GTFS schedule found")
    candidates.sort(key=lambda row: (row.get("last_modified") or row.get("created_at") or ""), reverse=True)
    return candidates[0]["url"]


def fetch_feeds(selected: list[str] | None = None) -> list[dict]:
    import zipfile
    def fetch(feed: dict) -> dict:
        path = CACHE / "feeds" / (feed["id"] + ".zip")
        try:
            url = feed_url(feed)
            try:
                download(url, path, ttl=7200)
                if not zipfile.is_zipfile(path):
                    path.unlink(missing_ok=True)
                    raise ValueError("Source did not return a ZIP archive")
            except (URLError, OSError, ValueError):
                if not feed.get("fallback"):
                    raise
                url = feed["fallback"]
                download(url, path, ttl=7200)
                if not zipfile.is_zipfile(path):
                    path.unlink(missing_ok=True)
                    raise ValueError("Fallback did not return a ZIP archive")
            return {**feed,"file":str(path),"fetched_from":url,"sha256":sha(path)}
        except (URLError, OSError, ValueError, KeyError) as err:
            return {**feed,"error":str(err)}
    feeds = [f for f in CONFIG["feeds"] if not selected or f["id"] in selected]
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(fetch, feeds))


def fetch_belgium(months: int) -> tuple[list[dict], list[dict]]:
    query = urlencode({"limit":months,"order_by":"mois desc"})
    index = download(CONFIG["historical_be"]+"?"+query,CACHE / f"infrabel-index-{months}.json",
                     ttl=43200, max_bytes=1_000_000)
    rows = json.loads(index.read_text())["results"]
    def fetch(row: dict) -> dict:
        month = row["mois"]
        date.fromisoformat(month+"-01")
        url = row["link_to_data"]
        if urlsplit(url).hostname not in {"fr.ftp.opendatasoft.com","opendata.infrabel.be"}:
            raise ValueError("Unexpected Infrabel mirror")
        filename = CACHE / "infrabel" / f"{month}.csv.gz"
        try:
            download(url,filename,max_bytes=550_000_000,native_gzip=True)
            return {"month":month,"file":str(filename),"sha256":sha(filename)}
        except (URLError,OSError,ValueError) as err:
            return {"month":month,"error":str(err)}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(fetch,rows))
    return ([row for row in results if "file" in row],
            [row for row in results if "error" in row])
