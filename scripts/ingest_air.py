# CAP: Luchtmeetnet is AP - when a station is down it still answers, with null or stale values.
# Those rows are kept and written with is_flagged = TRUE, not dropped.
# Polling: hourly at :12 - one value per hour; each run re-reads ~10 h, so a missed run is caught up.
from __future__ import annotations

import json
import os
import sys

from airbreda import db
from airbreda.air import STATION_ID, fetch_page, filter_no2_readings, flag_quality
from airbreda.logs import get_logger

SOURCE = "luchtmeetnet"
BAD_DATA_THRESHOLD = 10
log = get_logger("air-ingest")


def publish_to_redis(readings) -> None:
    url = os.environ.get("REDIS_URL")
    if not url:
        return
    try:
        import redis

        client = redis.Redis.from_url(url, socket_timeout=5)
        for r in readings:
            client.rpush(
                "readings",
                json.dumps(
                    {
                        "source": SOURCE,
                        "station_id": r.station_id,
                        "timestamp": r.timestamp.isoformat(),
                        "component": r.component,
                        "value": r.value,
                        "is_flagged": r.is_flagged,
                    }
                ),
            )
        log.info("redis_publish", extra={"count": len(readings)})
    except Exception as exc:
        log.warning("redis_unavailable", extra={"error": str(exc)})


def main() -> int:
    try:
        conn = db.connect()
        run_id = db.start_run(conn, SOURCE)
    except Exception as exc:
        log.error("db_unavailable", extra={"source": SOURCE, "error": str(exc)})
        return 1
    try:
        items = fetch_page(STATION_ID)
        readings = filter_no2_readings(items)
        problems = flag_quality(readings)

        written = db.upsert_readings(conn, readings)
        written_keys = {(r.timestamp, r.component) for r in written}

        new_problems = [(r, kind) for r, kind in problems if (r.timestamp, r.component) in written_keys]
        for r, kind in new_problems:
            log.warning(
                "DATA_QUALITY_ERROR",
                extra={
                    "source": SOURCE,
                    "kind": kind,
                    "station_id": r.station_id,
                    "timestamp": r.timestamp.isoformat(),
                    "value": r.value,
                    "action": "written_flagged",
                },
            )
            db.record_event(conn, SOURCE, kind, r.station_id, {"timestamp": r.timestamp.isoformat(), "value": r.value})
        conn.commit()

        latest = readings[-1] if readings else None
        log.info(
            "fetch_success",
            extra={
                "source": SOURCE,
                "station_id": STATION_ID,
                "rows_fetched": len(readings),
                "rows_written": len(written),
                "latest_timestamp": latest.timestamp.isoformat() if latest else None,
                "latest_no2_ug_m3": latest.value if latest else None,
                "latest_flagged": latest.is_flagged if latest else None,
            },
        )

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
