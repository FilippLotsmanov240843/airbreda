from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

import psycopg


def connect() -> psycopg.Connection:
    missing = [k for k in ("DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD") if not os.environ.get(k)]
    if missing:
        raise RuntimeError(f"missing environment variables: {', '.join(missing)} (run through doppler run)")
    return psycopg.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", "5432")),
        dbname=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        sslmode=os.environ.get("DB_SSLMODE", "require"),
        connect_timeout=10,
        options="-c timezone=UTC",
    )


@dataclass
class Reading:
    station_id: str
    timestamp: datetime
    component: str
    value: float | None
    is_flagged: bool = False


_UPSERT = """
INSERT INTO sensor_readings (station_id, timestamp, component, value, is_flagged)
VALUES (%s, %s, %s, %s, %s)
ON CONFLICT (station_id, timestamp, component) DO UPDATE
   SET value = EXCLUDED.value, is_flagged = EXCLUDED.is_flagged
 WHERE sensor_readings.value IS DISTINCT FROM EXCLUDED.value
    OR sensor_readings.is_flagged IS DISTINCT FROM EXCLUDED.is_flagged
RETURNING station_id, timestamp, component
"""


def upsert_readings(conn: psycopg.Connection, readings: Iterable[Reading]) -> list[Reading]:
    written: list[Reading] = []
    with conn.cursor() as cur:
        for r in readings:
            cur.execute(_UPSERT, (r.station_id, r.timestamp, r.component, r.value, r.is_flagged))
            if cur.fetchone() is not None:
                written.append(r)
    return written


def start_run(conn: psycopg.Connection, source: str) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO ingestion_runs (source, status) VALUES (%s, 'running') RETURNING id",
            (source,),
        )
        run_id = cur.fetchone()[0]
    conn.commit()
    return run_id


def finish_run(conn: psycopg.Connection, run_id: int, status: str, rows_written: int,
               bad_data_count: int, message: str | None = None) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """UPDATE ingestion_runs
                  SET finished_at = now(), status = %s, rows_written = %s,
                      bad_data_count = %s, message = %s
                WHERE id = %s""",
            (status, rows_written, bad_data_count, message, run_id),
        )
    conn.commit()


def record_event(conn: psycopg.Connection, source: str, kind: str, entity_id: str,
                 detail: dict) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO data_quality_events (source, kind, entity_id, detail) VALUES (%s, %s, %s, %s)",
            (source, kind, entity_id, json.dumps(detail, default=str)),
        )


def bad_data_last_hour(conn: psycopg.Connection, source: str) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM data_quality_events WHERE source = %s AND occurred_at > now() - interval '1 hour'",
            (source,),
        )
        return cur.fetchone()[0]


def readings_between(conn: psycopg.Connection, station_id: str, start: datetime, end: datetime
                     ) -> list[tuple[datetime, str, float | None]]:
    with conn.cursor() as cur:
        cur.execute(
            """SELECT timestamp, component, value FROM sensor_readings
                WHERE station_id = %s AND timestamp >= %s AND timestamp < %s
                ORDER BY timestamp, component""",
            (station_id, start, end),
        )
        return cur.fetchall()
