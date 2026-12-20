"""SQLite storage layer for PoW coin monitoring, history tracking, and alerts."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

from config import DATA_DIR, DB_PATH, DEFAULT_SETTINGS

_DB_LOCK = threading.RLock()


def _connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    with _DB_LOCK:
        conn = _connect()
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def init_db() -> None:
    """Create tables if missing and seed default settings."""
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS pool_coins (
                uid TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                symbol TEXT NOT NULL,
                name TEXT NOT NULL,
                algo TEXT NOT NULL,
                hw_type TEXT NOT NULL,
                height INTEGER,
                workers INTEGER,
                hashrate REAL,
                network_hashrate REAL,
                difficulty REAL,
                reward REAL,
                blocks_24h INTEGER,
                estimate_usd REAL,
                links_json TEXT,
                first_seen_at INTEGER NOT NULL,
                last_seen_at INTEGER NOT NULL,
                is_initial_seed INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS ann_posts (
                topic_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                ticker TEXT,
                url TEXT NOT NULL,
                author TEXT,
                replies INTEGER DEFAULT 0,
                views INTEGER DEFAULT 0,
                last_post_text TEXT,
                hw_type TEXT NOT NULL,
                is_pow INTEGER NOT NULL DEFAULT 0,
                first_seen_at INTEGER NOT NULL,
                last_seen_at INTEGER NOT NULL,
                is_initial_seed INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS github_repos (
                repo_id INTEGER PRIMARY KEY,
                full_name TEXT NOT NULL,
                description TEXT,
                url TEXT NOT NULL,
                language TEXT,
                stars INTEGER DEFAULT 0,
                topics_json TEXT,
                hw_type TEXT NOT NULL,
                created_at_iso TEXT,
                pushed_at_iso TEXT,
                first_seen_at INTEGER NOT NULL,
                last_seen_at INTEGER NOT NULL,
                is_initial_seed INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at INTEGER NOT NULL,
                category TEXT NOT NULL,
                source TEXT NOT NULL,
                title TEXT NOT NULL,
                detail TEXT,
                url TEXT,
                hw_type TEXT,
                is_watchlist_hit INTEGER NOT NULL DEFAULT 0,
                acknowledged INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS source_status (
                source TEXT PRIMARY KEY,
                last_run_at INTEGER,
                ok INTEGER NOT NULL DEFAULT 1,
                item_count INTEGER DEFAULT 0,
                new_count INTEGER DEFAULT 0,
                duration_ms INTEGER DEFAULT 0,
                error_msg TEXT
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )

        for k, v in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v)
            )


def get_settings() -> dict[str, str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        res = dict(DEFAULT_SETTINGS)
        for row in rows:
            res[row["key"]] = row["value"]
        return res


KNOWN_SOURCES = ("rplant", "zpool", "whattomine", "bitcointalk", "github")
ALLOWED_INTERVALS = {0, 60, 120, 300, 600}


def _to_bool_str(v: Any) -> str:
    if isinstance(v, bool):
        return "1" if v else "0"
    return "1" if str(v).strip().lower() in ("1", "true", "yes", "on") else "0"


def sanitize_settings(updates: dict[str, Any]) -> dict[str, str]:
    """Validate and normalise incoming settings; invalid values are dropped (kept as-is)."""
    clean: dict[str, str] = {}
    for k, v in updates.items():
        if k not in DEFAULT_SETTINGS or v is None:
            continue
        if k == "refresh_interval_sec":
            try:
                n = int(float(v))
            except (TypeError, ValueError):
                continue
            if n in ALLOWED_INTERVALS or 30 <= n <= 86400:
                clean[k] = str(n)
        elif k == "early_height_threshold":
            try:
                n = int(float(v))
            except (TypeError, ValueError):
                continue
            if 0 <= n <= 1_000_000_000:
                clean[k] = str(n)
        elif k in ("sound_enabled", "desktop_notify_enabled"):
            clean[k] = _to_bool_str(v)
        elif k == "sources_enabled":
            raw = v if isinstance(v, (list, tuple)) else str(v).split(",")
            picked = [str(x).strip().lower() for x in raw]
            clean[k] = ",".join(s for s in KNOWN_SOURCES if s in picked)
        elif k == "watch_keywords":
            kws = [x.strip() for x in str(v).replace("，", ",").split(",") if x.strip()]
            clean[k] = ",".join(dict.fromkeys(kws))[:1000]
    return clean


def update_settings(updates: dict[str, Any]) -> dict[str, str]:
    updates = sanitize_settings(updates) if isinstance(updates, dict) else {}
    with get_conn() as conn:
        for k, v in updates.items():
            if k in DEFAULT_SETTINGS:
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (k, str(v)),
                )
    return get_settings()


def _is_table_empty(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
    return row is None


def upsert_pool_coins(
    source: str,
    items: list[dict[str, Any]],
    watch_keywords: list[str],
) -> tuple[int, list[dict[str, Any]]]:
    """Upsert coins from a pool/aggregator; return (total, new_alerts)."""
    now = int(time.time())
    new_alerts: list[dict[str, Any]] = []

    with get_conn() as conn:
        is_seed = 1 if _is_table_empty(conn, "pool_coins") or (
            conn.execute(
                "SELECT 1 FROM pool_coins WHERE source=? LIMIT 1", (source,)
            ).fetchone() is None
        ) else 0

        existing = {
            r["uid"]: r["first_seen_at"]
            for r in conn.execute(
                "SELECT uid, first_seen_at FROM pool_coins WHERE source=?", (source,)
            ).fetchall()
        }

        for item in items:
            uid = f"{source}:{item['symbol'].upper()}:{item.get('algo', '')}"
            is_new = uid not in existing
            links_json = json.dumps(item.get("links") or {}, ensure_ascii=False)

            conn.execute(
                """
                INSERT INTO pool_coins (
                    uid, source, symbol, name, algo, hw_type, height, workers,
                    hashrate, network_hashrate, difficulty, reward, blocks_24h,
                    estimate_usd, links_json, first_seen_at, last_seen_at, is_initial_seed
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(uid) DO UPDATE SET
                    name=excluded.name,
                    algo=excluded.algo,
                    hw_type=excluded.hw_type,
                    height=excluded.height,
                    workers=excluded.workers,
                    hashrate=excluded.hashrate,
                    network_hashrate=excluded.network_hashrate,
                    difficulty=excluded.difficulty,
                    reward=excluded.reward,
                    blocks_24h=excluded.blocks_24h,
                    estimate_usd=excluded.estimate_usd,
                    links_json=excluded.links_json,
                    last_seen_at=excluded.last_seen_at
                """,
                (
                    uid,
                    source,
                    item["symbol"].upper(),
                    item["name"],
                    item.get("algo") or "-",
                    item.get("hw_type") or "Other",
                    item.get("height"),
                    item.get("workers"),
                    item.get("hashrate"),
                    item.get("network_hashrate"),
                    item.get("difficulty"),
                    item.get("reward"),
                    item.get("blocks_24h"),
                    item.get("estimate_usd"),
                    links_json,
                    now if is_new else existing[uid],
                    now,
                    is_seed if is_new else 0,
                ),
            )

            # Generate alert for brand-new coins discovered after initial seed,
            # or ultra-early coins on initial seed if height < 5000? Keep alerts clean: only post-seed or watchlist!
            if is_new and not is_seed:
                text = f"{item['symbol']} {item['name']} {item.get('algo', '')}"
                hits = [kw for kw in watch_keywords if kw and kw.lower() in text.lower()]
                h_str = f"高度 {item['height']:,}" if item.get("height") is not None else "未知高度"
                alert = {
                    "created_at": now,
                    "category": "NEW_POOL_COIN",
                    "source": source,
                    "title": f"[{source.upper()}] 发现新币 {item['symbol'].upper()} ({item['name']})",
                    "detail": f"算法: {item.get('algo', '-')} | 硬件: {item.get('hw_type', 'Other')} | {h_str}",
                    "url": (item.get("links") or {}).get("pool") or (item.get("links") or {}).get("site") or "",
                    "hw_type": item.get("hw_type") or "Other",
                    "is_watchlist_hit": 1 if hits else 0,
                }
                _insert_alert(conn, alert)
                new_alerts.append(alert)

    return len(items), new_alerts


def upsert_ann_posts(
    items: list[dict[str, Any]],
    watch_keywords: list[str],
) -> tuple[int, list[dict[str, Any]]]:
    now = int(time.time())
    new_alerts: list[dict[str, Any]] = []

    with get_conn() as conn:
        is_seed = 1 if _is_table_empty(conn, "ann_posts") else 0
        existing = {
            r["topic_id"]: r["first_seen_at"]
            for r in conn.execute("SELECT topic_id, first_seen_at FROM ann_posts").fetchall()
        }

        for item in items:
            tid = str(item["topic_id"])
            is_new = tid not in existing
            conn.execute(
                """
                INSERT INTO ann_posts (
                    topic_id, title, ticker, url, author, replies, views,
                    last_post_text, hw_type, is_pow, first_seen_at, last_seen_at, is_initial_seed
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(topic_id) DO UPDATE SET
                    title=excluded.title,
                    ticker=excluded.ticker,
                    replies=excluded.replies,
                    views=excluded.views,
                    last_post_text=excluded.last_post_text,
                    hw_type=excluded.hw_type,
                    is_pow=excluded.is_pow,
                    last_seen_at=excluded.last_seen_at
                """,
                (
                    tid,
                    item["title"],
                    item.get("ticker") or "",
                    item["url"],
                    item.get("author") or "",
                    item.get("replies", 0),
                    item.get("views", 0),
                    item.get("last_post_text") or "",
                    item.get("hw_type") or "Other",
                    1 if item.get("is_pow") else 0,
                    now if is_new else existing[tid],
                    now,
                    is_seed if is_new else 0,
                ),
            )

            if is_new and not is_seed:
                hits = [kw for kw in watch_keywords if kw and kw.lower() in item["title"].lower()]
                if item.get("is_pow") or hits:
                    alert = {
                        "created_at": now,
                        "category": "NEW_ANN_POST",
                        "source": "bitcointalk",
                        "title": f"[Bitcointalk ANN] {item['title'][:90]}",
                        "detail": f"作者: {item.get('author') or '-'} | 硬件: {item.get('hw_type', 'Other')}",
                        "url": item["url"],
                        "hw_type": item.get("hw_type") or "Other",
                        "is_watchlist_hit": 1 if hits else 0,
                    }
                    _insert_alert(conn, alert)
                    new_alerts.append(alert)

    return len(items), new_alerts


def upsert_github_repos(
    items: list[dict[str, Any]],
    watch_keywords: list[str],
) -> tuple[int, list[dict[str, Any]]]:
    now = int(time.time())
    new_alerts: list[dict[str, Any]] = []

    with get_conn() as conn:
        is_seed = 1 if _is_table_empty(conn, "github_repos") else 0
        existing = {
            r["repo_id"]: r["first_seen_at"]
            for r in conn.execute("SELECT repo_id, first_seen_at FROM github_repos").fetchall()
        }

        for item in items:
            rid = int(item["repo_id"])
            is_new = rid not in existing
            conn.execute(
                """
                INSERT INTO github_repos (
                    repo_id, full_name, description, url, language, stars,
                    topics_json, hw_type, created_at_iso, pushed_at_iso,
                    first_seen_at, last_seen_at, is_initial_seed
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(repo_id) DO UPDATE SET
                    description=excluded.description,
                    stars=excluded.stars,
                    topics_json=excluded.topics_json,
                    hw_type=excluded.hw_type,
                    pushed_at_iso=excluded.pushed_at_iso,
                    last_seen_at=excluded.last_seen_at
                """,
                (
                    rid,
                    item["full_name"],
                    item.get("description") or "",
                    item["url"],
                    item.get("language") or "",
                    item.get("stars", 0),
                    json.dumps(item.get("topics") or [], ensure_ascii=False),
                    item.get("hw_type") or "Other",
                    item.get("created_at_iso") or "",
                    item.get("pushed_at_iso") or "",
                    now if is_new else existing[rid],
                    now,
                    is_seed if is_new else 0,
                ),
            )

            if is_new and not is_seed:
                text = f"{item['full_name']} {item.get('description') or ''}"
                hits = [kw for kw in watch_keywords if kw and kw.lower() in text.lower()]
                alert = {
                    "created_at": now,
                    "category": "NEW_GITHUB_REPO",
                    "source": "github",
                    "title": f"[GitHub 新仓] {item['full_name']}",
                    "detail": (item.get("description") or "无描述")[:120],
                    "url": item["url"],
                    "hw_type": item.get("hw_type") or "Other",
                    "is_watchlist_hit": 1 if hits else 0,
                }
                _insert_alert(conn, alert)
                new_alerts.append(alert)

    return len(items), new_alerts


def _insert_alert(conn: sqlite3.Connection, alert: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO alerts (
            created_at, category, source, title, detail, url, hw_type, is_watchlist_hit
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            alert["created_at"],
            alert["category"],
            alert["source"],
            alert["title"],
            alert.get("detail") or "",
            alert.get("url") or "",
            alert.get("hw_type") or "Other",
            alert.get("is_watchlist_hit", 0),
        ),
    )


def record_source_status(
    source: str,
    ok: bool,
    item_count: int,
    new_count: int,
    duration_ms: int,
    error_msg: str = "",
) -> None:
    now = int(time.time())
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO source_status (
                source, last_run_at, ok, item_count, new_count, duration_ms, error_msg
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source) DO UPDATE SET
                last_run_at=excluded.last_run_at,
                ok=excluded.ok,
                item_count=excluded.item_count,
                new_count=excluded.new_count,
                duration_ms=excluded.duration_ms,
                error_msg=excluded.error_msg
            """,
            (source, now, 1 if ok else 0, item_count, new_count, duration_ms, error_msg),
        )


def acknowledge_alerts() -> None:
    with get_conn() as conn:
        conn.execute("UPDATE alerts SET acknowledged = 1 WHERE acknowledged = 0")


def clear_alerts() -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM alerts")


def get_dashboard_data() -> dict[str, Any]:
    """Assemble full snapshot for the GUI."""
    now = int(time.time())
    recent_cutoff = now - 86400  # 24h "new" badge window
    settings = get_settings()
    watch_kws = [
        k.strip() for k in settings.get("watch_keywords", "").split(",") if k.strip()
    ]
    try:
        early_threshold = int(float(settings.get("early_height_threshold", "50000") or 50000))
    except (TypeError, ValueError):
        early_threshold = 50000

    with get_conn() as conn:
        pool_rows = conn.execute(
            """
            SELECT * FROM pool_coins
            ORDER BY
                (CASE WHEN is_initial_seed = 0 AND first_seen_at >= ? THEN 0 ELSE 1 END),
                (CASE WHEN height IS NOT NULL AND height > 0 AND height <= ? THEN height ELSE 999999999 END),
                last_seen_at DESC
            """,
            (recent_cutoff, early_threshold),
        ).fetchall()

        pool_coins = []
        for r in pool_rows:
            d = dict(r)
            try:
                d["links"] = json.loads(d.pop("links_json") or "{}")
            except Exception:
                d["links"] = {}
            d["is_new"] = bool(d["is_initial_seed"] == 0 and d["first_seen_at"] >= recent_cutoff)
            d["is_early"] = bool(
                d["height"] is not None and 0 < d["height"] <= early_threshold
            )
            text = f"{d['symbol']} {d['name']} {d['algo']}"
            d["matched_keywords"] = [
                kw for kw in watch_kws if kw.lower() in text.lower()
            ]
            pool_coins.append(d)

        ann_rows = conn.execute(
            "SELECT * FROM ann_posts ORDER BY CAST(topic_id AS INTEGER) DESC LIMIT 120"
        ).fetchall()
        ann_posts = []
        for r in ann_rows:
            d = dict(r)
            d["is_new"] = bool(d["is_initial_seed"] == 0 and d["first_seen_at"] >= recent_cutoff)
            d["matched_keywords"] = [
                kw for kw in watch_kws if kw.lower() in d["title"].lower()
            ]
            ann_posts.append(d)

        gh_rows = conn.execute(
            "SELECT * FROM github_repos ORDER BY created_at_iso DESC LIMIT 80"
        ).fetchall()
        github_repos = []
        for r in gh_rows:
            d = dict(r)
            try:
                d["topics"] = json.loads(d.pop("topics_json") or "[]")
            except Exception:
                d["topics"] = []
            d["is_new"] = bool(d["is_initial_seed"] == 0 and d["first_seen_at"] >= recent_cutoff)
            text = f"{d['full_name']} {d['description']}"
            d["matched_keywords"] = [
                kw for kw in watch_kws if kw.lower() in text.lower()
            ]
            github_repos.append(d)

        alert_rows = conn.execute(
            "SELECT * FROM alerts ORDER BY id DESC LIMIT 150"
        ).fetchall()
        alerts = [dict(r) for r in alert_rows]
        unacked_count = sum(1 for a in alerts if a["acknowledged"] == 0)

        status_rows = conn.execute("SELECT * FROM source_status").fetchall()
        sources = {r["source"]: dict(r) for r in status_rows}

    early_count = sum(1 for c in pool_coins if c["is_early"])
    new_discoveries = (
        sum(1 for c in pool_coins if c["is_new"])
        + sum(1 for a in ann_posts if a["is_new"])
        + sum(1 for g in github_repos if g["is_new"])
    )

    return {
        "server_time": now,
        "settings": settings,
        "summary": {
            "total_pool_coins": len(pool_coins),
            "early_coins_count": early_count,
            "total_ann_posts": len(ann_posts),
            "pow_ann_posts": sum(1 for a in ann_posts if a["is_pow"]),
            "total_github_repos": len(github_repos),
            "new_discoveries_24h": new_discoveries,
            "unacked_alerts": unacked_count,
        },
        "sources": sources,
        "pool_coins": pool_coins,
        "ann_posts": ann_posts,
        "github_repos": github_repos,
        "alerts": alerts,
    }
