from __future__ import annotations

import csv
import io
import os
import re
import sys
from datetime import datetime
from pathlib import Path

from airbreda import db
from airbreda.air import STATION_ID
from airbreda.features import MIN_SAMPLES_PER_SITE, SITE_LABELS, hour_of_day, site_means, total_intensity
from airbreda.logs import get_logger

log = get_logger("build-training-data")
KEY_RE = re.compile(r"^ndw/\d{4}-\d{2}-\d{2}/\d{2}-(hrl|hrr|vwd|vwa)\.csv$")
COLUMNS = [
    "timestamp_utc",
    "no2_ug_m3",
    *[f"intensity_{s}" for s in SITE_LABELS],
    "total_intensity_veh_per_hr",
    "hour_of_day",
]


def no2_from_db() -> list[tuple[datetime, float]]:
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT timestamp, value FROM sensor_readings
                    WHERE station_id = %s AND component = 'NO2' AND value IS NOT NULL AND NOT is_flagged
                    ORDER BY timestamp""",
                (STATION_ID,),
            )
            return cur.fetchall()
    finally:
        conn.close()


def traffic_from_bucket() -> list[tuple[str, datetime, float | None]]:
    import boto3

    bucket = os.environ["S3_BUCKET"]
    s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "eu-west-1"))
    keys = [
        obj["Key"]
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="ndw/")
        for obj in page.get("Contents", [])
        if KEY_RE.match(obj["Key"])
    ]
    samples = []
    for key in keys:
        body = s3.get_object(Bucket=bucket, Key=key)["Body"].read().decode()
        for row in csv.DictReader(io.StringIO(body)):
            value = row["intensity_veh_per_hr"]
            samples.append(
                (
                    row["site_id"],
                    datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")),
                    float(value) if value else None,
                )
            )
    log.info("bucket_read", extra={"bucket": bucket, "csv_files": len(keys), "samples": len(samples)})
    return samples


def build_rows(no2: list[tuple[datetime, float]], samples: list[tuple[str, datetime, float | None]]) -> list[dict]:
    rows = []
    for ts, value in no2:
        means = site_means(samples, ts, MIN_SAMPLES_PER_SITE)
        total = total_intensity(means)
        if total is None:
            continue
        rows.append(
            {
                "timestamp_utc": ts.isoformat().replace("+00:00", "Z"),
                "no2_ug_m3": value,
                **{f"intensity_{s}": round(means[s], 1) for s in SITE_LABELS},
                "total_intensity_veh_per_hr": round(total, 1),
                "hour_of_day": hour_of_day(ts),
            }
        )
    return rows


def plot(rows: list[dict], path: Path) -> None:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        log.warning("plot_skipped", extra={"reason": "matplotlib not installed"})
        return
    fig, ax = plt.subplots(figsize=(7, 4.5))
    sc = ax.scatter(
        [r["total_intensity_veh_per_hr"] for r in rows],
        [r["no2_ug_m3"] for r in rows],
        c=[r["hour_of_day"] for r in rows],
        cmap="viridis",
        s=28,
    )
    fig.colorbar(sc, ax=ax, label="Hour of day (Europe/Amsterdam)")
    ax.set_xlabel("Total intensity, 4 sites (veh/h, hourly mean)")
    ax.set_ylabel("NO2 at NL10240 (µg/m³)")
    ax.set_title(f"NO2 vs traffic intensity, n = {len(rows)} hours")
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=120)


def main(argv: list[str]) -> int:
    out = Path(argv[1] if len(argv) > 1 else "training_data.csv")
    no2 = no2_from_db()
    samples = traffic_from_bucket()
    rows = build_rows(no2, samples)
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    plot(rows, Path("docs") / "no2_vs_intensity.png")
    log.info(
        "training_data_written",
        extra={
            "path": str(out),
            "rows": len(rows),
            "no2_hours": len(no2),
            "hours_without_full_traffic": len(no2) - len(rows),
            "first": rows[0]["timestamp_utc"] if rows else None,
            "last": rows[-1]["timestamp_utc"] if rows else None,
        },
    )
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
