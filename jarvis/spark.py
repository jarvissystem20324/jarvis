"""JARVIS Spark Lite servers: their status and planned maintenance (15.0).

JARVIS accounts and sync run on a hosted server whose provider publishes a
public status page. This reads it and shows what matters to JARVIS users under
JARVIS's own name: is it running, and is maintenance coming that could pause
signing in or syncing. Maintenance for other regions is left out — it doesn't
touch JARVIS's servers.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.request

SERVERS = "JARVIS Spark Lite servers"
REGION = "ap-northeast-1"          # where JARVIS's main server runs (Tokyo)
REGIONS = {REGION, "us-east-2"}     # 15.1.1: and the backup (Ohio)
STATUS_URL = "https://status.supabase.com/api/v2/summary.json"
CACHE_SECONDS = 600

_cache: dict = {}
_lock = threading.Lock()
_REGION_CODE = re.compile(r"\b(?:us|eu|ap|ca|sa|me|af|il)-[a-z]+-\d\b")
_BRAND = re.compile(r"supabase", re.I)


def _plain(text: str) -> str:
    """The provider's wording, said as JARVIS: its name swapped, code fences and links gone."""
    text = re.sub(r"```+", "", text or "")
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"Shared Pooler \(Supavisor\)|Supavisor|Shared Pooler", "connection service", text)
    text = _BRAND.sub("JARVIS Spark Lite", text)
    return re.sub(r"\s+", " ", text).strip()


def affects_us(name: str, body: str) -> bool:
    """Platform-wide maintenance, or one for our region; not other regions'."""
    regions = set(_REGION_CODE.findall(f"{name} {body}"))
    return not regions or bool(regions & REGIONS)


def summarise(data: dict) -> dict:
    status = (data.get("status") or {})
    indicator = status.get("indicator") or "none"
    ok = indicator == "none"
    headline = "running normally" if ok else _plain(status.get("description") or "having problems")
    upcoming = []
    for item in data.get("scheduled_maintenances") or []:
        if item.get("status") not in {"scheduled", "in_progress", "verifying"}:
            continue
        updates = item.get("incident_updates") or []
        body = updates[0].get("body", "") if updates else ""
        if not affects_us(item.get("name", ""), body):
            continue
        first = re.split(r"(?<=[.!?])\s", _plain(body), maxsplit=1)[0]
        upcoming.append({"title": _plain(item.get("name", "Maintenance")), "when": first[:220],
                         "now": item.get("status") == "in_progress"})
    return {"ok": ok, "headline": headline, "maintenance": upcoming, "checked": time.time()}


def status(fetch=None) -> dict:
    """The current state, cached for 10 minutes. Never raises: offline says so."""
    with _lock:
        if _cache and time.time() - _cache.get("checked", 0) < CACHE_SECONDS:
            return dict(_cache)
    try:
        if fetch is not None:
            data = fetch()
        else:
            from . import net

            with net.urlopen(urllib.request.Request(STATUS_URL, headers={"User-Agent": "JARVIS"}), timeout=10) as r:
                data = json.loads(r.read().decode("utf-8"))
        result = summarise(data)
    except Exception:
        return {"ok": None, "headline": "status unavailable (offline?)", "maintenance": [], "checked": time.time()}
    with _lock:
        _cache.clear()
        _cache.update(result)
    return dict(result)


def describe(info: dict) -> str:
    mark = {True: "✓", False: "⚠", None: "…"}[info.get("ok")]
    lines = [f"{SERVERS}: {mark} {info.get('headline', '')}"]
    for item in info.get("maintenance", [])[:3]:
        prefix = "Maintenance now" if item.get("now") else "Planned maintenance"
        lines.append(f"  {prefix}: {item['when'] or item['title']}")
    if info.get("maintenance"):
        lines.append("  JARVIS switches to the other server by itself if one is down.")
    return "\n".join(lines)
