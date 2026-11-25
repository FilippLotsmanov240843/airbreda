# ADR-001: Relational database for readings, object storage for files

- Status: Accepted
- Date: 2026-11-24

## Context

AirBreda ingests two live sources. Luchtmeetnet publishes one NO2 value per hour for station NL10240, about 8,760 rows a year. NDW publishes the live state of the national road network every minute; we sample it every five minutes for four A27 sites near hectometre 63 and keep an intensity and a speed per site, at most 4 × 2 × 12 × 24 × 365 ≈ 840,000 rows a year. Every reading has the same shape: where it was measured, when, what was measured, and a number that may be missing.

The data is used in three ways. The dashboard needs the latest value per site and station. Model training needs hourly time ranges from both sources joined on the hour. Retraining in six months needs a complete, durable history that does not depend on the live database. On top of that, NDW only exposes the current state: a sample that is not stored at the moment it is published can never be fetched again.

Both sources can deliver the same reading more than once. Each Luchtmeetnet run re-reads the last ten hours, and an NDW run can see a snapshot that a previous run already stored.

## Decision

Parsed readings go into **Amazon RDS for PostgreSQL 16** (db.t4g.micro, 20 GB, encrypted). Both sources share one table, `sensor_readings (station_id, timestamp, component, value, is_flagged)`, with the primary key `(station_id, timestamp, component)`. Luchtmeetnet rows use `station_id = 'NL10240'` and `component = 'NO2'`; NDW rows use the site label (`hrl`, `hrr`, `vwd`, `vwa`) and `component = 'intensity'` or `'speed'`. All timestamps are stored and handled in UTC.

Files go into one private **S3 bucket**, `airbreda-data-raw`. The traffic service writes one CSV per site and hour under `ndw/YYYY-MM-DD/HH-<site>.csv`, named by the measurement time, and rewrites it on every run from the database so it always holds every sample of that hour. The always-on collector (a Jetson at home) archives the verbatim NDW XML and Luchtmeetnet JSON under `raw/`.

Duplicates are handled by the primary key together with an upsert: `INSERT … ON CONFLICT … DO UPDATE … WHERE value or flag changed … RETURNING`. Re-delivering a reading changes nothing and is not counted again; a value Luchtmeetnet corrects later replaces the earlier one. Delivery is therefore at-least-once with idempotent writes; exactly-once machinery would add complexity without benefit at this scale.

The rejected alternative is **DynamoDB**. It handles high-volume key-value writes and schema change well, but this data has a fixed schema and a small volume, and its most important query, joining two sources on the hour over a time range, is a natural SQL join and an awkward one in a key-value store. Keeping only files in S3 and querying them with Athena was also considered and rejected: the dashboard needs fast single-row lookups, which a database index serves far better than scanning files.

## Consequences

Time-range queries, the hourly join for training and the dashboard's "latest value" lookups are plain, indexed SQL. Re-runs and overlapping fetch windows are safe by construction, which is what makes the run-once cron jobs of Day 3 simple. The S3 history is cheap, durable and independent of the database: if the database is lost or the parsing rules change, the readings can be rebuilt from the hourly CSVs and the raw files.

The cost is two stores to keep consistent. The CSVs are rebuilt from the database, so the database is the source of truth for parsed data and S3 the source of truth for raw data. A managed database also costs about $12 a month on demand even when idle, more than the storage it holds.

The decision I am least confident about is the single long table for both sources. It keeps the upsert, the flags and the data-quality logic in one place, but every analysis has to pivot components into columns, and values with different units (µg/m³, vehicles per hour, km/h) share one column. If more sources or many more corridors are added, separate typed tables per source, or a time-series extension, would likely be the better design. Measuring query times for the Day 4 training build on the real data volume would tell me whether the current design is good enough.
