# Fields: no2_ug_m3 = latest unflagged NO2 for NL10240 (sensor_readings); intensity_veh_per_hr = this site's mean
# intensity over the hour before the newest NDW sample; total_intensity_veh_per_hr = sum of the four site means;
# no2_ug_m3_predicted / no2_exceedance_risk = model.pkl on (total, local hour); timestamp = newest NDW sample (UTC).
# If predict() raises or a site is missing, the real values are still returned with prediction fields null.
from __future__ import annotations

import threading
import time
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from airbreda import db
from airbreda.air import STATION_ID
from airbreda.features import SITE_LABELS, WINDOW, hour_of_day, site_means, total_intensity
from airbreda.logs import get_logger
from airbreda.predict import load_bundle, predict

log = get_logger("dashboard")
SNAPSHOT_TTL_S = 60
HEALTH_TTL_S = 30
_cache: dict[str, tuple[float, object]] = {}
_cache_lock = threading.Lock()


def _cached(key: str, ttl: float, loader):
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1]
        value = loader()
        _cache[key] = (time.monotonic(), value)
        return value


@asynccontextmanager
async def lifespan(_app):
    try:
        bundle = load_bundle()
        log.info(
            "model_loaded",
            extra={"sklearn_version": bundle.get("sklearn_version"), "rows": bundle.get("metrics", {}).get("rows")},
        )
    except Exception as exc:
        log.error("model_load_failed", extra={"error": str(exc)})
    yield


app = FastAPI(title="AirBreda", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def json_access_log(request: Request, call_next):
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.error("request_failed", extra={"method": request.method, "path": request.url.path}, exc_info=True)
        raise
    log.info(
        "request",
        extra={
            "method": request.method,
            "path": request.url.path,
            "status": response.status_code,
            "duration_ms": round((time.perf_counter() - start) * 1000, 1),
        },
    )
    return response


def _latest_no2(cur):
    cur.execute(
        """SELECT timestamp, value FROM sensor_readings
            WHERE station_id = %s AND component = 'NO2' AND value IS NOT NULL AND NOT is_flagged
            ORDER BY timestamp DESC LIMIT 1""",
        (STATION_ID,),
    )
    return cur.fetchone()


def _traffic_window(cur):
    cur.execute(
        "SELECT max(timestamp) FROM sensor_readings WHERE component = 'intensity' AND station_id = ANY(%s)",
        (list(SITE_LABELS),),
    )
    end = cur.fetchone()[0]
    if end is None:
        return None, []
    cur.execute(
        """SELECT station_id, timestamp, value FROM sensor_readings
            WHERE component = 'intensity' AND station_id = ANY(%s) AND timestamp > %s AND timestamp <= %s""",
        (list(SITE_LABELS), end - WINDOW - timedelta(seconds=1), end),
    )
    return end, cur.fetchall()


def _iso(ts):
    return ts.isoformat().replace("+00:00", "Z") if ts is not None else None


def _load_snapshot():
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            no2 = _latest_no2(cur)
            end, samples = _traffic_window(cur)
    finally:
        conn.close()
    return no2, end, samples


@app.get("/site/{site_id}")
def site(site_id: str):
    if site_id not in SITE_LABELS:
        raise HTTPException(status_code=404, detail=f"unknown site {site_id}; use one of {', '.join(SITE_LABELS)}")
    try:
        no2, end, samples = _cached("snapshot", SNAPSHOT_TTL_S, _load_snapshot)
    except Exception as exc:
        log.error("db_unavailable", extra={"error": str(exc)})
        raise HTTPException(status_code=503, detail="database unavailable") from exc

    means = site_means(samples, end) if end else {}
    total = total_intensity(means)
    body = {
        "site_id": site_id,
        "no2_ug_m3": no2[1] if no2 else None,
        "intensity_veh_per_hr": round(means[site_id], 1) if site_id in means else None,
        "no2_exceedance_risk": None,
        "timestamp": _iso(end),
        "no2_ug_m3_predicted": None,
        "no2_timestamp": _iso(no2[0]) if no2 else None,
        "total_intensity_veh_per_hr": round(total, 1) if total is not None else None,
        "hour_of_day": hour_of_day(end) if end else None,
        "prediction_error": None,
    }
    if total is None:
        body["prediction_error"] = "traffic missing for at least one site in the last hour"
        return body
    try:
        body.update(predict(total, body["hour_of_day"]))
    except Exception as exc:
        body["prediction_error"] = "prediction unavailable"
        log.error("predict_failed", extra={"site_id": site_id, "error": str(exc)})
    return body


def _load_health():
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT source, last_successful_fetch, bad_data_count FROM source_health")
            return {
                source: {"last_successful_fetch": _iso(last), "bad_data_count": int(count)}
                for source, last, count in cur.fetchall()
            }
    finally:
        conn.close()


@app.get("/health")
def health():
    empty = {"last_successful_fetch": None, "bad_data_count": None}
    try:
        rows = _cached("health", HEALTH_TTL_S, _load_health)
    except Exception as exc:
        log.error("health_db_unavailable", extra={"error": str(exc)})
        return JSONResponse(status_code=503, content={"status": "error", "luchtmeetnet": empty, "ndw": empty})
    return {"status": "ok", "luchtmeetnet": rows.get("luchtmeetnet", empty), "ndw": rows.get("ndw", empty)}


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>AirBreda</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body{font-family:system-ui,sans-serif;margin:2rem auto;max-width:860px;padding:0 1rem;color:#222}
table{border-collapse:collapse;width:100%}th,td{padding:.5rem .6rem;border-bottom:1px solid #ddd;text-align:right}
th:first-child,td:first-child{text-align:left}.muted{color:#777;font-size:.9rem}
.kpi{font-size:1.4rem;margin:.3rem 0 1rem}
</style></head><body>
<h1>AirBreda: A27 traffic and NO<sub>2</sub></h1>
<p class="muted">Station NL10240 Breda-Tilburgseweg · NDW sites near A27 hm 63 · refreshes every 60 s</p>
<div class="kpi">Total congestion: <strong id="total">–</strong> veh/h</div>
<table><thead><tr><th>Site</th><th>Intensity (veh/h)</th><th>Actual NO<sub>2</sub> (µg/m³)</th>
<th>Predicted NO<sub>2</sub> (µg/m³)</th><th>Exceedance risk</th></tr></thead><tbody id="rows"></tbody></table>
<p class="muted">Actual NO<sub>2</sub> measured at <span id="no2ts">–</span> · traffic up to <span id="ts">–</span>
· last updated <span id="updated">–</span></p>
<p class="muted" id="err"></p>
<script>
const SITES=["hrl","hrr","vwd","vwa"];
const fmt=(v,d=1)=>v===null||v===undefined?"–":Number(v).toFixed(d);
const local=s=>s?new Date(s).toLocaleString("nl-NL",{timeZone:"Europe/Amsterdam"}):"–";
async function refresh(){
  try{
    const data=await Promise.all(SITES.map(s=>fetch("/site/"+s).then(r=>r.json())));
    document.getElementById("rows").innerHTML=data.map(d=>`<tr><td>${d.site_id}</td><td>${fmt(d.intensity_veh_per_hr,0)}</td>`+
      `<td>${fmt(d.no2_ug_m3,2)}</td><td>${fmt(d.no2_ug_m3_predicted,2)}</td>`+
      `<td>${d.no2_exceedance_risk===null?"–":(d.no2_exceedance_risk*100).toFixed(1)+" %"}</td></tr>`).join("");
    document.getElementById("total").textContent=fmt(data[0].total_intensity_veh_per_hr,0);
    document.getElementById("no2ts").textContent=local(data[0].no2_timestamp);
    document.getElementById("ts").textContent=local(data[0].timestamp);
    document.getElementById("err").textContent=data[0].prediction_error||"";
    document.getElementById("updated").textContent=new Date().toLocaleTimeString("nl-NL");
  }catch(e){document.getElementById("err").textContent="Update failed: "+e;}
}
refresh();setInterval(refresh,60000);
</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
def index():
    return PAGE
