# DB + bucket: the DB serves fast queries (dashboard, training joins); the hourly CSVs in S3 are the
# durable history to retrain from in six months, or to rebuild the DB from.
# Polling: every 5 min - NDW only publishes the live state; ~12 samples/h averaged = the hourly
# feature, the same sampling as the Jetson training data.
# speed = -1: always logged and excluded; counted as bad data only if the lane had traffic.
from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime, timedelta

from airbreda import db, ndw
from airbreda.logs import get_logger

SOURCE = "ndw"
BAD_DATA_THRESHOLD = 10
log = get_logger("traffic-ingest")


def upload_hour_csvs(conn, touched: set[tuple[str, datetime]]) -> int:
    bucket = os.environ.get("S3_BUCKET")
    if not bucket:
        log.warning("s3_skipped", extra={"reason": "S3_BUCKET not set"})
        return 0
    import boto3

    s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "eu-west-1"))
    for label, hour in sorted(touched):
        rows = db.readings_between(conn, label, hour, hour + timedelta(hours=1))
        key = ndw.hour_key(label, hour)
        s3.put_object(Bucket=bucket, Key=key, Body=ndw.hour_csv(label, rows).encode(), ContentType="text/csv")
        log.info("csv_uploaded", extra={"bucket": bucket, "key": key, "rows": len(rows)})
    return len(touched)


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
        index_maps = ndw.parse_config(ndw.download(ndw.CONFIG_URL))
        measurements = ndw.parse_measurements(ndw.download(ndw.MEASUREMENTS_URL))

        samples, missing = [], 0
        now = datetime.now(UTC)
        for label, site_id in ndw.SITES.items():
            m, index_map = measurements.get(site_id), index_maps.get(site_id)
            if m is None or index_map is None or m.timestamp is None:
                missing += 1
                log.warning(
                    "DATA_QUALITY_ERROR",
                    extra={
                        "source": SOURCE,
                        "kind": "site_missing",
                        "site_id": label,
                        "in_config": index_map is not None,
                        "in_measurements": m is not None,
                    },
                )
                db.record_event(conn, SOURCE, "site_missing", label, {"site": site_id})
                continue
            samples.append(ndw.aggregate(label, m, index_map))

        readings = [r for s in samples for r in ndw.to_readings(s)]
        written = db.upsert_readings(conn, readings)
        new_keys = {(r.station_id, r.timestamp) for r in written}

        bad = missing
        touched: set[tuple[str, datetime]] = set()
        for s in samples:
            is_new = (s.label, s.timestamp) in new_keys or not ndw.to_readings(s)
            if s.minus_one_lanes and is_new:
                counted = bool(s.minus_one_with_traffic)
                log.warning(
                    "DATA_QUALITY_ERROR",
                    extra={
                        "source": SOURCE,
                        "kind": "speed_minus_one",
                        "site_id": s.label,
                        "timestamp": s.timestamp.isoformat(),
                        "lanes": s.minus_one_lanes,
                        "lanes_with_traffic": s.minus_one_with_traffic,
                        "counted_as_bad_data": counted,
                        "action": "excluded_from_speed" if s.speed_kmh is not None else "speed_not_written",
                    },
                )
                if counted:
                    bad += 1
                    db.record_event(
                        conn,
                        SOURCE,
                        "speed_minus_one",
                        s.label,
                        {"timestamp": s.timestamp.isoformat(), "lanes": s.minus_one_with_traffic},
                    )
            if is_new:
                touched.add((s.label, s.timestamp.replace(minute=0, second=0, microsecond=0)))
            log.info(
                "fetch_success",
                extra={
                    "source": SOURCE,
                    "site_id": s.label,
                    "timestamp": s.timestamp.isoformat(),
                    "age_seconds": int((now - s.timestamp).total_seconds()),
                    "new": is_new,
                    "intensity_veh_per_hr": s.intensity_veh_per_hr,
                    "speed_kmh": s.speed_kmh,
                },
            )
        conn.commit()

        upload_hour_csvs(conn, touched)

        if db.bad_data_last_hour(conn, SOURCE) > BAD_DATA_THRESHOLD:
            log.error("BAD_DATA_THRESHOLD_EXCEEDED", extra={"source": SOURCE, "threshold_per_hour": BAD_DATA_THRESHOLD})

        publish_to_redis(written)
        db.finish_run(conn, run_id, "ok", len(written), bad)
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
