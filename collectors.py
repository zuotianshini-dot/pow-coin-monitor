"""Data collectors for PoW pools, aggregators, Bitcointalk ANN, and GitHub."""

from __future__ import annotations

import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any

from config import classify_hardware, is_pow_related
from db import (
    get_settings,
    record_source_status,
    upsert_ann_posts,
    upsert_github_repos,
    upsert_pool_coins,
)

USER_AGENT = "PowCoinRadar/1.1 (+https://localhost)"

# Upper bound for a single HTTP response body (protects against runaway downloads)
MAX_RESPONSE_BYTES = 20 * 1024 * 1024

# Optional GitHub token (environment variable). Without it the GitHub search API
# allows only ~10 requests/minute for unauthenticated clients.
GITHUB_TOKEN = os.environ.get("POW_MONITOR_GITHUB_TOKEN", "").strip()

_NON_TICKER_TAGS = {
    "ANN",
    "PRE-ANN",
    "PREANN",
    "POW",
    "POS",
    "POW/POS",
    "CPU",
    "GPU",
    "ASIC",
    "NEW",
    "BOUNTY",
    "AIRDROP",
    "ICO",
    "IEO",
    "PRESALE",
    "MAINNET",
    "TESTNET",
    "LAUNCH",
    "L1",
    "LAYER1",
    "NO-PREMINE",
    "FAIR",
    "FAIRLAUNCH",
}


def _to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _to_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return None


def _fetch_text(url: str, timeout: int = 15, extra_headers: dict[str, str] | None = None) -> str:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
    }
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError(f"响应内容过大 (>{MAX_RESPONSE_BYTES // (1024 * 1024)} MB)，已放弃解析")
        charset = (resp.headers.get_content_charset() or "utf-8").lower()
        if charset in ("iso-8859-1", "latin-1", "latin1"):
            charset = "cp1252"
        try:
            return raw.decode(charset, errors="replace")
        except LookupError:
            # Unknown/invalid charset advertised by the server
            return raw.decode("utf-8", errors="replace")


def _clean_symbol(sym: Any) -> str:
    return str(sym or "").strip()


def fetch_rplant() -> list[dict[str, Any]]:
    raw = _fetch_text("https://pool.rplant.xyz/api/currencies", timeout=15)
    data = json.loads(raw)
    items: list[dict[str, Any]] = []
    if not isinstance(data, dict):
        return items
    for sym, info in data.items():
        if not isinstance(info, dict) or not _clean_symbol(sym):
            continue
        sym = _clean_symbol(sym)
        algo = str(info.get("algo") or "-")
        name = str(info.get("name") or sym)
        items.append(
            {
                "symbol": sym,
                "name": name,
                "algo": algo,
                "hw_type": classify_hardware(algo, name),
                "height": _to_int(info.get("height")),
                "workers": _to_int(info.get("workers")),
                "hashrate": _to_float(info.get("hashrate")),
                "network_hashrate": _to_float(info.get("network_hashrate")),
                "difficulty": _to_float(info.get("difficulty")),
                "reward": _to_float(info.get("reward")),
                "blocks_24h": _to_int(info.get("24h_blocks")),
                "estimate_usd": None,
                "links": {"pool": f"https://pool.rplant.xyz/#{sym.lower()}"},
            }
        )
    return items


def fetch_zpool() -> list[dict[str, Any]]:
    raw = _fetch_text("https://www.zpool.ca/api/currencies", timeout=18)
    data = json.loads(raw)
    items: list[dict[str, Any]] = []
    if not isinstance(data, dict):
        return items
    for sym, info in data.items():
        if not isinstance(info, dict) or not _clean_symbol(sym):
            continue
        sym = _clean_symbol(sym)
        algo = str(info.get("algo") or "-")
        name = str(info.get("name") or sym)
        links: dict[str, str] = {"pool": f"https://www.zpool.ca/coins/{sym}"}
        for lk in ("bitcointalk", "site", "source", "explorer", "discord", "twitter"):
            val = str(info.get(lk) or "").strip()
            if val.startswith("http"):
                links[lk] = val
        items.append(
            {
                "symbol": sym,
                "name": name,
                "algo": algo,
                "hw_type": classify_hardware(algo, name),
                "height": _to_int(info.get("height")),
                "workers": _to_int(info.get("workers")),
                "hashrate": _to_float(info.get("hashrate")),
                "network_hashrate": None,
                "difficulty": _to_float(info.get("difficulty")),
                "reward": _to_float(info.get("blockreward")),
                "blocks_24h": _to_int(info.get("24h_blocks")),
                "estimate_usd": _to_float(info.get("estimate_usd")),
                "links": links,
            }
        )
    return items


def fetch_whattomine() -> list[dict[str, Any]]:
    raw = _fetch_text("https://whattomine.com/coins.json", timeout=15)
    payload = json.loads(raw)
    coins = payload.get("coins") if isinstance(payload, dict) else None
    items: list[dict[str, Any]] = []
    if not isinstance(coins, dict):
        return items
    for name, info in coins.items():
        if not isinstance(info, dict):
            continue
        sym = str(info.get("tag") or name[:6]).upper()
        algo = str(info.get("algorithm") or "-")
        cid = info.get("id")
        links = {}
        if cid:
            links["pool"] = f"https://whattomine.com/coins/{cid}"
        items.append(
            {
                "symbol": sym,
                "name": str(name),
                "algo": algo,
                "hw_type": classify_hardware(algo, name),
                "height": _to_int(info.get("last_block")),
                "workers": None,
                "hashrate": None,
                "network_hashrate": _to_float(info.get("nethash")),
                "difficulty": _to_float(info.get("difficulty")),
                "reward": _to_float(info.get("block_reward")),
                "blocks_24h": None,
                "estimate_usd": _to_float(info.get("exchange_rate")),
                "links": links,
            }
        )
    return items


def _extract_ticker(title: str) -> str:
    for m in re.finditer(r"\[([A-Za-z0-9\-]{2,10})\]", title):
        cand = m.group(1).upper()
        if cand not in _NON_TICKER_TAGS:
            return cand
    m2 = re.search(r"\(([A-Z0-9]{2,8})\)", title)
    if m2 and m2.group(1) not in _NON_TICKER_TAGS:
        return m2.group(1)
    return ""


def _strip_tags(raw_html: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", raw_html)
    return re.sub(r"\s+", " ", html.unescape(txt)).strip()


def fetch_bitcointalk() -> list[dict[str, Any]]:
    url = "https://bitcointalk.org/index.php?board=159.0;sort=first_post;desc"
    page = _fetch_text(url, timeout=15)
    rows = re.findall(r"<tr>(.*?)</tr>", page, re.S)
    items: list[dict[str, Any]] = []

    for row in rows:
        if "msg_" not in row or "topic=" not in row:
            continue
        if "show_sticky.gif" in row or "stickyicon" in row:
            continue

        title_m = re.search(
            r'<span id="msg_\d+"><a href="(https://bitcointalk\.org/index\.php\?topic=(\d+)\.0)">(.*?)</a></span>',
            row,
            re.S,
        )
        if not title_m:
            continue

        topic_url = title_m.group(1)
        topic_id = title_m.group(2)
        title = _strip_tags(title_m.group(3))
        if not title:
            continue

        tds = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        author = _strip_tags(tds[3]) if len(tds) > 3 else ""
        replies = _to_int(_strip_tags(tds[4])) if len(tds) > 4 else 0
        views = _to_int(_strip_tags(tds[5])) if len(tds) > 5 else 0
        last_post_text = _strip_tags(tds[6]) if len(tds) > 6 else ""

        items.append(
            {
                "topic_id": topic_id,
                "title": title,
                "ticker": _extract_ticker(title),
                "url": topic_url,
                "author": author,
                "replies": replies or 0,
                "views": views or 0,
                "last_post_text": last_post_text,
                "hw_type": classify_hardware(None, title),
                "is_pow": is_pow_related(title),
            }
        )
    return items


def fetch_github() -> list[dict[str, Any]]:
    since_date = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
    query = (
        f"created:>{since_date} "
        '(kawpow OR randomx OR yespower OR cryptonote OR "proof of work" coin)'
    )
    encoded_q = urllib.parse.quote(query)
    url = (
        f"https://api.github.com/search/repositories?q={encoded_q}"
        "&sort=created&order=desc&per_page=30"
    )
    gh_headers = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        gh_headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    raw = _fetch_text(url, timeout=15, extra_headers=gh_headers)
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("GitHub API 返回了非预期的数据格式")
    items: list[dict[str, Any]] = []
    for repo in data.get("items") or []:
        if not isinstance(repo, dict) or repo.get("id") is None:
            continue
        full_name = str(repo.get("full_name") or "")
        desc = str(repo.get("description") or "")
        topics = [str(t) for t in (repo.get("topics") or []) if t]
        combined = f"{full_name} {desc} {' '.join(topics)}"
        items.append(
            {
                "repo_id": repo["id"],
                "full_name": full_name,
                "description": desc,
                "url": repo.get("html_url") or "",
                "language": repo.get("language") or "",
                "stars": repo.get("stargazers_count") or 0,
                "topics": topics,
                "hw_type": classify_hardware(None, combined),
                "created_at_iso": repo.get("created_at") or "",
                "pushed_at_iso": repo.get("pushed_at") or "",
            }
        )
    return items


def _describe_error(src: str, exc: BaseException) -> str:
    """Human readable (Chinese) error text for the dashboard source strip."""
    if isinstance(exc, urllib.error.HTTPError):
        if src == "github" and exc.code in (403, 429):
            return f"HTTP {exc.code}: GitHub API 访问频率受限，可设置环境变量 POW_MONITOR_GITHUB_TOKEN 提高额度"
        return f"HTTP {exc.code}: {exc.reason}"
    if isinstance(exc, urllib.error.URLError):
        return f"网络错误: {exc.reason}"
    if isinstance(exc, TimeoutError):
        return "请求超时"
    if isinstance(exc, json.JSONDecodeError):
        return "返回数据不是有效的 JSON（接口可能变更或被拦截）"
    msg = str(exc) or exc.__class__.__name__
    return msg[:200]


def run_all_collectors() -> dict[str, Any]:
    """Run all enabled collectors concurrently and return per-source summary + new alerts."""
    settings = get_settings()
    enabled = {
        s.strip().lower()
        for s in settings.get("sources_enabled", "").split(",")
        if s.strip()
    }
    watch_kws = [
        k.strip() for k in settings.get("watch_keywords", "").split(",") if k.strip()
    ]

    jobs: dict[str, Any] = {}
    if "rplant" in enabled:
        jobs["rplant"] = ("pool", fetch_rplant)
    if "zpool" in enabled:
        jobs["zpool"] = ("pool", fetch_zpool)
    if "whattomine" in enabled:
        jobs["whattomine"] = ("pool", fetch_whattomine)
    if "bitcointalk" in enabled:
        jobs["bitcointalk"] = ("ann", fetch_bitcointalk)
    if "github" in enabled:
        jobs["github"] = ("github", fetch_github)

    results: dict[str, Any] = {}
    all_alerts: list[dict[str, Any]] = []

    def _run_one(src: str, kind: str, fn: Any) -> tuple[str, bool, int, list[dict[str, Any]], int, str]:
        t0 = time.perf_counter()
        try:
            items = fn()
            if not items:
                # A successful HTTP response that yields zero rows almost always means the
                # remote page/API format changed or an anti-bot page was returned.
                raise ValueError("未解析到任何数据（数据源格式可能已变化或访问被拦截）")
            if kind == "pool":
                total, alerts = upsert_pool_coins(src, items, watch_kws)
            elif kind == "ann":
                total, alerts = upsert_ann_posts(items, watch_kws)
            else:
                total, alerts = upsert_github_repos(items, watch_kws)
            ms = int((time.perf_counter() - t0) * 1000)
            record_source_status(src, True, total, len(alerts), ms, "")
            return src, True, total, alerts, ms, ""
        except Exception as exc:  # network, parse or database errors: isolate per source
            ms = int((time.perf_counter() - t0) * 1000)
            msg = _describe_error(src, exc)
            try:
                record_source_status(src, False, 0, 0, ms, msg)
            except Exception:
                pass
            return src, False, 0, [], ms, msg

    if not jobs:
        return {"sources": results, "new_alerts": all_alerts}

    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = [ex.submit(_run_one, src, kind, fn) for src, (kind, fn) in jobs.items()]
        for fut in as_completed(futs):
            try:
                src, ok, total, alerts, ms, err = fut.result()
            except Exception:
                continue
            results[src] = {
                "ok": ok,
                "count": total,
                "new_alerts": len(alerts),
                "duration_ms": ms,
                "error": err,
            }
            all_alerts.extend(alerts)

    return {"sources": results, "new_alerts": all_alerts}
