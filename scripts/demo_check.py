import json
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import redis

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from config import (  # noqa: E402
    EVENT_DB_PATH,
    REDIS_DB,
    REDIS_HOST,
    REDIS_PASSWORD,
    REDIS_PORT,
    WEB_PORT,
)

DEMO_SYMBOLS = {"XRPUSDT", "SOLUSDT", "DOGEUSDT", "SUIUSDT", "PEPEUSDT"}


def ok(message: str) -> None:
    print(f"OK   {message}")


def fail(message: str) -> None:
    print(f"FAIL {message}")


def warn(message: str) -> None:
    print(f"WARN {message}")


def fetch_json(path: str, timeout: float = 5.0) -> dict[str, Any]:
    url = f"http://127.0.0.1:{WEB_PORT}{path}"
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def check_redis() -> bool:
    try:
        client = redis.Redis(
            host=REDIS_HOST,
            port=REDIS_PORT,
            db=REDIS_DB,
            password=REDIS_PASSWORD,
            decode_responses=True,
        )
        client.ping()
    except Exception as exc:
        fail(f"Redis unavailable: {exc}")
        return False

    ok(f"Redis reachable at {REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}")

    stream_len = client.xlen("signal_analytics")
    if stream_len <= 0:
        fail("Redis Stream signal_analytics is empty")
        return False
    ok(f"signal_analytics contains {stream_len} entries")

    demo_alerts = []
    for _, fields in client.xrevrange("signal_analytics", count=5000):
        raw = fields.get("data")
        if not raw:
            continue
        try:
            alert = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if alert.get("symbol") in DEMO_SYMBOLS and alert.get("type") in {
            "super_alert",
            "liquidation_alert",
        }:
            demo_alerts.append(alert)

    if not demo_alerts:
        fail("No demo super/liquidation alerts found in signal_analytics")
        return False
    ok(f"Found {len(demo_alerts)} demo super/liquidation alerts")
    return True


def check_sqlite() -> bool:
    try:
        conn = sqlite3.connect(EVENT_DB_PATH)
        conn.row_factory = sqlite3.Row
    except Exception as exc:
        fail(f"SQLite unavailable at {EVENT_DB_PATH}: {exc}")
        return False

    checks = {
        "statistical events": (
            "SELECT COUNT(*) AS c FROM events WHERE symbol IN "
            "('XRPUSDT','SOLUSDT','DOGEUSDT','SUIUSDT','PEPEUSDT')"
        ),
        "completed statistical outcomes": (
            "SELECT COUNT(*) AS c FROM events e JOIN event_outcomes o ON o.event_id=e.id "
            "WHERE e.status='COMPLETED' AND e.symbol IN "
            "('XRPUSDT','SOLUSDT','DOGEUSDT','SUIUSDT','PEPEUSDT')"
        ),
        "liquidation AI events": (
            "SELECT COUNT(*) AS c FROM liquidation_events WHERE symbol IN "
            "('XRPUSDT','SOLUSDT','DOGEUSDT','SUIUSDT','PEPEUSDT')"
        ),
        "liquidation decisions": (
            "SELECT COUNT(*) AS c FROM liquidation_decisions WHERE symbol IN "
            "('XRPUSDT','SOLUSDT','DOGEUSDT','SUIUSDT','PEPEUSDT')"
        ),
    }

    all_ok = True
    for label, query in checks.items():
        count = int(conn.execute(query).fetchone()["c"])
        if count <= 0:
            fail(f"No demo {label} found in SQLite")
            all_ok = False
        else:
            ok(f"SQLite has {count} demo {label}")
    return all_ok


def check_http() -> bool:
    all_ok = True
    try:
        health = fetch_json("/health")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        fail(f"Dashboard health endpoint unavailable on port {WEB_PORT}: {exc}")
        return False

    ok(f"Dashboard responds on http://127.0.0.1:{WEB_PORT}")
    if health.get("demo_mode") is True:
        ok("/health reports demo_mode=true")
    else:
        fail(
            "/health does not report demo_mode=true; restart with DEMO_MODE=true for presentation"
        )
        all_ok = False

    try:
        presentation = fetch_json("/api/presentation-state")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        fail(f"/api/presentation-state unavailable: {exc}")
        return False

    primary = presentation.get("primary_alert") or {}
    decision = presentation.get("decision") or {}
    if primary.get("symbol"):
        ok(
            "Presentation primary event: "
            f"{primary.get('symbol')} {primary.get('direction') or ''} "
            f"{primary.get('change_pct') or primary.get('score') or ''}"
        )
    else:
        fail("Presentation state has no primary event")
        all_ok = False

    signal = decision.get("signal")
    if signal in {"LONG", "SHORT", "WATCH", "BUY", "SELL"}:
        ok(f"Presentation decision signal: {signal}")
    else:
        fail("Presentation state has no LONG/SHORT/WATCH decision")
        all_ok = False

    for path, key in (
        ("/api/recent-alerts?limit=30", "alerts"),
        ("/api/events/recent?limit=5", "events"),
        ("/api/liquidation-events/recent?limit=5", "events"),
    ):
        try:
            payload = fetch_json(path)
        except Exception as exc:
            fail(f"{path} unavailable: {exc}")
            all_ok = False
            continue
        items = payload.get(key) or []
        if items:
            ok(f"{path} returns {len(items)} {key}")
        else:
            fail(f"{path} returns no {key}")
            all_ok = False
    return all_ok


def main() -> int:
    print("Demo readiness check")
    print("====================")
    checks = [check_redis(), check_sqlite(), check_http()]
    if all(checks):
        print("\nREADY: demo dashboard is ready for presentation.")
        return 0
    print("\nNOT READY: fix failed checks before presenting.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
