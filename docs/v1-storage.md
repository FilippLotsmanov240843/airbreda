# Diagram v1: storage (Day 1)

```mermaid
flowchart LR
    LMN["Luchtmeetnet API<br/>NO2, station NL10240<br/>hourly"]
    NDW["NDW open data<br/>national traffic feed<br/>every minute"]

    subgraph Laptop["Laptop (secrets injected by Doppler)"]
        AIR["ingest_air.py<br/>image airbreda-air"]
        TRF["ingest_traffic.py<br/>image airbreda-traffic"]
    end

    JET["Jetson collector<br/>raw XML + JSON every 5 min"]

    subgraph AWS["AWS eu-west-1"]
        RDS[("RDS PostgreSQL<br/>sensor_readings")]
        S3[("S3 airbreda-data-raw<br/>ndw/YYYY-MM-DD/HH-site.csv<br/>raw/")]
    end

    LMN -->|JSON| AIR
    NDW -->|gzipped DATEX II| TRF
    NDW --> JET
    LMN --> JET
    AIR -->|upsert NO2| RDS
    TRF -->|upsert intensity, speed| RDS
    TRF -->|hourly CSV per site| S3
    JET -.->|raw files| S3
```

Parsed readings go to PostgreSQL for indexed time-range queries and joins; files go to S3 as durable history for retraining (ADR-001). The Jetson upload to `raw/` is planned.
