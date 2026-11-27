from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from pathlib import Path

from airbreda import db, ndw
from airbreda.air import STATION_ID, filter_no2_readings, flag_quality
from airbreda.logs import get_logger

log = get_logger("replay-jetson")
_INDEX_MAPS: dict = {}


def _items(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        payload = payload.get("data", [])
    return payload if isinstance(payload, list) else []


def load_air(root: Path) -> list[db.Reading]:
    files = sorted((root / "air_backfill").glob("*.json")) + sorted((root / "air").glob("*/*.json"))
    by_ts: dict = {}
    for path in files:
        for r in filter_no2_readings(_items(path), STATION_ID):
            by_ts[r.timestamp] = r
    readings = sorted(by_ts.values(), key=lambda r: r.timestamp)
    problems = flag_quality(readings)
    log.info("air_loaded", extra={"files": len(files), "readings": len(readings), "flagged": len(problems)})
    return readings


def _init_worker(index_maps: dict) -> None:
    global _INDEX_MAPS
    _INDEX_MAPS = index_maps


def _parse_snapshot(path: str) -> list[ndw.SiteSample]:
    measurements = ndw.parse_measurements(path)
    samples = []
    for label, site_id in ndw.SITES.items():
        m, index_map = measurements.get(site_id), _INDEX_MAPS.get(site_id)
        if m is not None and index_map is not None and m.timestamp is not None:
            samples.append(ndw.aggregate(label, m, index_map))
    return samples


def load_ndw(root: Path, workers: int) -> list[ndw.SiteSample]:
    configs = sorted((root / "ndw_config").glob("*.xml.gz"))
    if not configs:
        raise FileNotFoundError(f"no NDW config in {root / 'ndw_config'}")
    index_maps = ndw.parse_config(str(configs[-1]))
    files = [str(p) for p in sorted((root / "ndw").glob("*/meetgegevens_*.xml.gz"))]
    log.info("ndw_parse_start", extra={"files": len(files), "config": configs[-1].name, "workers": workers})
    by_key: dict = {}
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(index_maps,)) as pool:
        for i, samples in enumerate(pool.map(_parse_snapshot, files, chunksize=4), start=1):
            for s in samples:
                by_key[(s.label, s.timestamp)] = s
            if i % 100 == 0:
                log.info("ndw_parse_progress", extra={"done": i, "of": len(files)})
    samples = sorted(by_key.values(), key=lambda s: (s.timestamp, s.label))
    minus_one = sum(1 for s in samples if s.minus_one_lanes)
    log.info("ndw_loaded", extra={"samples": len(samples), "samples_with_speed_minus_one": minus_one})
    return samples


def upload_csvs(conn, hours: set) -> int:
    bucket = os.environ.get("S3_BUCKET")
    if not bucket:
        log.warning("s3_skipped", extra={"reason": "S3_BUCKET not set"})
        return 0
    import boto3

    s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "eu-west-1"))
    for label, hour in sorted(hours):
        rows = db.readings_between(conn, label, hour, hour + timedelta(hours=1))
        s3.put_object(
            Bucket=bucket,
            Key=ndw.hour_key(label, hour),
            Body=ndw.hour_csv(label, rows).encode(),
            ContentType="text/csv",
        )
    log.info("csv_uploaded", extra={"bucket": bucket, "files": len(hours)})
    return len(hours)


def main(argv: list[str]) -> int:
    root = Path(argv[1] if len(argv) > 1 else "airbreda-data")
    workers = int(os.environ.get("REPLAY_WORKERS", str(max(1, (os.cpu_count() or 2) - 1))))
    air = load_air(root)
    samples = load_ndw(root, workers)
    readings = air + [r for s in samples for r in ndw.to_readings(s)]

    conn = db.connect()
    try:
        written = db.upsert_readings(conn, readings)
        conn.commit()
        log.info("db_written", extra={"rows_offered": len(readings), "rows_new_or_changed": len(written)})
        hours = {(s.label, s.timestamp.replace(minute=0, second=0, microsecond=0)) for s in samples}
        upload_csvs(conn, hours)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
