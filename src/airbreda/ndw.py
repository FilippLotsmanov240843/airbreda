from __future__ import annotations

import gzip
import io
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import IO

import requests

from airbreda.db import Reading

BASE_URL = "https://opendata.ndw.nu"
CONFIG_URL = f"{BASE_URL}/snelheden_en_intensiteiten_configuratie_meetlocaties.xml.gz"
MEASUREMENTS_URL = f"{BASE_URL}/snelheden_en_intensiteiten_meetgegevens.xml.gz"

SITES: dict[str, str] = {
    "hrl": "RWS01_MONIBAS_0271hrl0063ra",
    "hrr": "RWS01_MONIBAS_0271hrr0063ra",
    "vwd": "RWS01_MONIBAS_0270vwd0063ra",
    "vwa": "RWS01_MONIBAS_0270vwa0063ra",
}
LABEL_BY_ID = {v: k for k, v in SITES.items()}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _first(el: ET.Element, name: str) -> ET.Element | None:
    for child in el.iter():
        if _local(child.tag) == name:
            return child
    return None


def download(url: str, timeout: float = 60.0, retries: int = 1) -> bytes:
    last_error: Exception | None = None
    for _ in range(retries + 1):
        try:
            resp = requests.get(url, timeout=timeout)
            resp.raise_for_status()
            return resp.content
        except requests.RequestException as exc:
            last_error = exc
    raise requests.RequestException(f"NDW download failed ({url}): {last_error}")


def _open(source: bytes | str | IO[bytes]) -> IO[bytes]:
    if isinstance(source, bytes):
        return gzip.GzipFile(fileobj=io.BytesIO(source))
    if isinstance(source, str):
        return gzip.open(source, "rb")
    return source


@dataclass
class IndexInfo:
    value_type: str
    lane: int | None
    vehicle_type: str | None


def parse_config(
    source: bytes | str | IO[bytes], site_ids: Iterable[str] = SITES.values()
) -> dict[str, dict[int, IndexInfo]]:
    wanted = set(site_ids)
    result: dict[str, dict[int, IndexInfo]] = {}
    for _, el in ET.iterparse(_open(source), events=("end",)):
        if _local(el.tag) != "measurementSite":
            continue
        site_id = el.get("id")
        if site_id in wanted:
            indices: dict[int, IndexInfo] = {}
            for msc in el:
                if _local(msc.tag) != "measurementSpecificCharacteristics" or msc.get("index") is None:
                    continue
                vtype = _first(msc, "specificMeasurementValueType")
                lane = _first(msc, "laneNumber")
                veh = _first(msc, "vehicleType")
                indices[int(msc.get("index"))] = IndexInfo(
                    value_type=vtype.text if vtype is not None else "",
                    lane=int(lane.text) if lane is not None and lane.text else None,
                    vehicle_type=veh.text if veh is not None else None,
                )
            result[site_id] = indices
        el.clear()
    return result


@dataclass
class SiteMeasurement:
    site_id: str
    timestamp: datetime | None
    values: dict[int, float] = field(default_factory=dict)


def parse_measurements(
    source: bytes | str | IO[bytes], site_ids: Iterable[str] = SITES.values()
) -> dict[str, SiteMeasurement]:
    wanted = set(site_ids)
    result: dict[str, SiteMeasurement] = {}
    for _, el in ET.iterparse(_open(source), events=("end",)):
        if _local(el.tag) != "siteMeasurements":
            continue
        ref = _first(el, "measurementSiteReference")
        site_id = ref.get("id") if ref is not None else None
        if site_id in wanted:
            m = SiteMeasurement(site_id=site_id, timestamp=None)
            for pq in el:
                if _local(pq.tag) == "physicalQuantity" and pq.get("index") is not None:
                    node = _first(pq, "vehicleFlowRate")
                    if node is None:
                        node = _first(pq, "speed")
                    if node is not None and node.text not in (None, ""):
                        m.values[int(pq.get("index"))] = float(node.text)
                elif _local(pq.tag) == "measurementTimeDefault":
                    tv = _first(pq, "timeValue")
                    if tv is not None and tv.text:
                        m.timestamp = datetime.fromisoformat(tv.text.replace("Z", "+00:00"))
            result[site_id] = m
        el.clear()
    return result


@dataclass
class SiteSample:
    label: str
    timestamp: datetime
    intensity_veh_per_hr: float | None
    speed_kmh: float | None
    minus_one_lanes: list[int]
    minus_one_with_traffic: list[int] = field(default_factory=list)


def aggregate(label: str, m: SiteMeasurement, index_map: dict[int, IndexInfo]) -> SiteSample:
    flows: dict[int | None, float] = {}
    speeds: dict[int | None, float] = {}
    minus_one: list[int] = []
    for idx, value in m.values.items():
        info = index_map.get(idx)
        if info is None or info.vehicle_type not in (None, "anyVehicle"):
            continue
        if info.value_type == "trafficFlow" and value >= 0:
            flows[info.lane] = value
        elif info.value_type == "trafficSpeed":
            if value < 0:
                minus_one.append(info.lane if info.lane is not None else idx)
            else:
                speeds[info.lane] = value

    intensity = sum(flows.values()) if flows else None
    speed: float | None = None
    if speeds:
        weights = {lane: flows.get(lane, 0.0) for lane in speeds}
        total = sum(weights.values())
        if total > 0:
            speed = sum(speeds[lane] * weights[lane] for lane in speeds) / total
        else:
            speed = sum(speeds.values()) / len(speeds)
        speed = round(speed, 1)
    with_traffic = sorted(lane for lane in minus_one if flows.get(lane, 0.0) > 0)
    return SiteSample(
        label=label,
        timestamp=m.timestamp,
        intensity_veh_per_hr=intensity,
        speed_kmh=speed,
        minus_one_lanes=sorted(minus_one),
        minus_one_with_traffic=with_traffic,
    )


def to_readings(sample: SiteSample) -> list[Reading]:
    rows = []
    if sample.intensity_veh_per_hr is not None:
        rows.append(Reading(sample.label, sample.timestamp, "intensity", sample.intensity_veh_per_hr))
    if sample.speed_kmh is not None:
        rows.append(Reading(sample.label, sample.timestamp, "speed", sample.speed_kmh))
    return rows


def _csv_number(x: float | None) -> str:
    return "" if x is None else f"{x:g}"


def hour_csv(label: str, rows: list[tuple[datetime, str, float | None]]) -> str:
    by_ts: dict[datetime, dict[str, float | None]] = {}
    for ts, component, value in rows:
        by_ts.setdefault(ts, {})[component] = value
    lines = ["timestamp,site_id,intensity_veh_per_hr,speed_kmh"]
    for ts in sorted(by_ts):
        v = by_ts[ts]
        stamp = ts.astimezone(UTC).isoformat().replace("+00:00", "Z")
        lines.append(f"{stamp},{label},{_csv_number(v.get('intensity'))},{_csv_number(v.get('speed'))}")
    return "\n".join(lines) + "\n"


def hour_key(label: str, ts: datetime) -> str:
    return f"ndw/{ts:%Y-%m-%d}/{ts:%H}-{label}.csv"
