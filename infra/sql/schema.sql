CREATE TABLE IF NOT EXISTS sensor_readings (
    station_id  TEXT             NOT NULL,
    timestamp   TIMESTAMPTZ      NOT NULL,
    component   TEXT             NOT NULL,
    value       DOUBLE PRECISION,
    is_flagged  BOOLEAN          NOT NULL DEFAULT FALSE,
    PRIMARY KEY (station_id, timestamp, component)
);
ALTER TABLE sensor_readings ADD COLUMN IF NOT EXISTS is_flagged BOOLEAN NOT NULL DEFAULT FALSE;
CREATE INDEX IF NOT EXISTS sensor_readings_component_time ON sensor_readings (component, timestamp DESC);

CREATE TABLE IF NOT EXISTS ingestion_runs (
    id              BIGSERIAL PRIMARY KEY,
    source          TEXT        NOT NULL,
    started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at     TIMESTAMPTZ,
    status          TEXT        NOT NULL,
    rows_written    INTEGER     NOT NULL DEFAULT 0,
    bad_data_count  INTEGER     NOT NULL DEFAULT 0,
    message         TEXT
);
CREATE INDEX IF NOT EXISTS ingestion_runs_source_time ON ingestion_runs (source, started_at DESC);

CREATE TABLE IF NOT EXISTS data_quality_events (
    id           BIGSERIAL PRIMARY KEY,
    source       TEXT        NOT NULL,
    occurred_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind         TEXT        NOT NULL,
    entity_id    TEXT,
    detail       JSONB
);
CREATE INDEX IF NOT EXISTS dq_events_source_time ON data_quality_events (source, occurred_at DESC);

CREATE OR REPLACE VIEW source_health AS
SELECT s.source,
       (SELECT max(finished_at) FROM ingestion_runs r
         WHERE r.source = s.source AND r.status = 'ok')                          AS last_successful_fetch,
       (SELECT count(*) FROM data_quality_events e
         WHERE e.source = s.source AND e.occurred_at > now() - interval '1 hour') AS bad_data_count
FROM (VALUES ('luchtmeetnet'), ('ndw')) AS s(source);
