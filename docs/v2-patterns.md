# Diagram v2: queue, logging and data quality (Day 2)

```mermaid
flowchart LR
    LMN["Luchtmeetnet API"]
    NDW["NDW open data"]

    subgraph Compose["docker compose, network airbreda"]
        AIR["air-ingest"]
        TRF["traffic-ingest"]
        RED[("Redis<br/>list: readings")]
    end

    subgraph DB["RDS PostgreSQL"]
        SR[("sensor_readings<br/>is_flagged")]
        RUNS[("ingestion_runs")]
        DQ[("data_quality_events")]
        HEALTH["view source_health"]
    end

    S3[("S3 ndw/…/HH-site.csv")]
    LOGS["stdout: JSON logs<br/>INFO fetch_success<br/>WARNING DATA_QUALITY_ERROR<br/>ERROR BAD_DATA_THRESHOLD_EXCEEDED"]

    LMN --> AIR
    NDW --> TRF

    AIR -->|1. write NO2, null/stale flagged| SR
    TRF -->|1. write intensity, speed; speed -1 not written| SR
    TRF -->|hourly CSV| S3
    AIR -->|2. RPUSH new readings| RED
    TRF -->|2. RPUSH new readings| RED

    AIR -->|run status| RUNS
    TRF -->|run status| RUNS
    AIR -->|null, stale| DQ
    TRF -->|-1 with traffic, site missing| DQ
    RUNS --> HEALTH
    DQ --> HEALTH

    AIR -.-> LOGS
    TRF -.-> LOGS
```

Readings are written to the database first and published to Redis afterwards; if Redis is down the run still succeeds (ADR-002). Run results and bad-data events are stored in the database because the run-once containers cannot hold state; `source_health` feeds the dashboard's `/health`.
