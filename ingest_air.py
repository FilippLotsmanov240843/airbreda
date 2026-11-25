"""AirBreda air-quality ingestion: Luchtmeetnet NO2 for station NL10240 -> PostgreSQL.

Run once per hour (cron on the VM, or `docker compose up` locally). Configuration comes
from environment variables injected by Doppler; there is no .env file.

CAP trade-off (required comment, Day 1):
The Luchtmeetnet sensor network behaves as an AP system: when a station is down or a
partition occurs, the API stays available and answers with a null or a repeated (stale)
value instead of an error. Consistency is not guaranteed, so this pipeline must detect it:
  - null values  -> written with is_flagged = TRUE, logged as DATA_QUALITY_ERROR
  - stale values (same value 3+ hours) -> written with is_flagged = TRUE, logged likewise
We keep flagged rows rather than dropping them: the gap itself is information (outage
analysis, honest training data), and dropped rows cannot be audited later.

Polling interval (required comment, Day 2):
Hourly, at :12 past the hour. Luchtmeetnet publishes one value per hour, a few minutes after
the hour ends, so polling every minute would fetch the same values ~60 times, waste the API's
rate limit (100 requests / 5 min shared with others) and add nothing. Each run re-reads the
last ~5 hours, so a missed run or a late-published value is picked up by the next run.

Exit code 0 = run ok, 1 = run failed (visible to cron / docker).
"""
from __future__ import annotations

import json
import os
import sys

from airbreda import db
from airbreda.air import STATION_ID, fetch_page, filter_no2_readings, flag_quality
from airbreda.logs import get_logger

SOURCE = "luchtmeetnet"
BAD_DATA_THRESHOLD = 10  # per hour, per source
log = get_logger("air-ingest")


def publish_to_redis(readings) -> None:
    """Day 2 lab: push each reading as JSON onto the Redis list `readings`.

    Only active when REDIS_URL is set (local Docker Compose). On the VM there is no Redis
    (dropped on Day 3, see ADR-004). If the broker is down we log a WARNING and carry on:
    the database write is the source of truth, the queue is best-effort.
    """
    url = os.environ.get("REDIS_URL")
    if not url:
        return
    try:
        import redis
        client = redis.Redis.from_url(url, socket_timeout=5)
        for r in readings:
            client.rpush("readings", json.dumps({
                "source": SOURCE, "station_id": r.station_id, "timestamp": r.timestamp.isoformat(),
                "component": r.component, "value": r.value, "is_flagged": r.is_flagged,
            }))
        log.info("redis_publish", extra={"count": len(readings)})
    except Exception as exc:  # broker down must not fail the ingest
        log.warning("redis_unavailable", extra={"error": str(exc)})


def main() -> int:
    try:
        conn = db.connect()
        run_id = db.start_run(conn, SOURCE)
    except Exception as exc:
        # Database unreachable (firewall, wrong host, RDS down): nothing can be recorded
        # in ingestion_runs, so the structured log line is the only trace of this run.
        log.error("db_unavailable", extra={"source": SOURCE, "error": str(exc)})
        return 1
    try:
        items = fetch_page(STATION_ID)
        readings = filter_no2_readings(items)
        problems = flag_quality(readings)

        written = db.upsert_readings(conn, readings)
        written_keys = {(r.timestamp, r.component) for r in written}

        # Only new or changed readings count as bad data in this run; re-fetched hours
        # that were already recorded are not counted twice.
        new_problems = [(r, kind) for r, kind in problems if (r.timestamp, r.component) in written_keys]
        for r, kind in new_problems:
            log.warning("DATA_QUALITY_ERROR", extra={
                "source": SOURCE, "kind": kind, "station_id": r.station_id,
                "timestamp": r.timestamp.isoformat(), "value": r.value, "action": "written_flagged",
            })
            db.record_event(conn, SOURCE, kind, r.station_id,
                            {"timestamp": r.timestamp.isoformat(), "value": r.value})
        conn.commit()

        latest = readings[-1] if readings else None
        log.info("fetch_success", extra={
            "source": SOURCE, "station_id": STATION_ID, "rows_fetched": len(readings),
            "rows_written": len(written),
            "latest_timestamp": latest.timestamp.isoformat() if latest else None,
            "latest_no2_ug_m3": latest.value if latest else None,
            "latest_flagged": latest.is_flagged if latest else None,
        })

        if db.bad_data_last_hour(conn, SOURCE) > BAD_DATA_THRESHOLD:
            log.error("BAD_DATA_THRESHOLD_EXCEEDED", extra={"source": SOURCE, "threshold_per_hour": BAD_DATA_THRESHOLD})

        publish_to_redis(written)
        db.finish_run(conn, run_id, "ok", len(written), len(new_problems))
        return 0
    except Exception as exc:
        conn.rollback()
        log.error("fetch_failed", extra={"source": SOURCE, "error": str(exc)}, exc_info=True)
        db.finish_run(conn, run_id, "error", 0, 0, str(exc)[:500])
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
