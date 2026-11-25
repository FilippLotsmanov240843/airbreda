# ADR-002: Redis as a best-effort message queue; flag NO2 gaps, exclude NDW speed = -1

- Status: Accepted (Redis is removed again on the VM, see ADR-004)
- Date: 2026-11-25

## Context

AirBreda has two ingestion services with different rhythms and failure modes. The air service runs hourly and calls the Luchtmeetnet API; the traffic service runs every five minutes and downloads two national NDW files. Splitting them into two services is justified by exactly those differences: one can fail or be rescheduled without touching the other.

The Day 2 brief asks for an event-driven step between ingestion and consumers: producers publish each reading to a broker, from which other parts of the system could read without knowing about the producers. Such a broker is useful when storage is unreliable (readings wait in the queue instead of being lost), when several consumers need the same data, or when bursts must be smoothed out.

Both sources also deliver imperfect data. The Luchtmeetnet network behaves as an AP system: when a station has a problem, the API still answers, with a null value or the same value repeated for hours. NDW reports a speed of -1 for a lane in which no valid speed was measured, which is usually a lane that no vehicle crossed in that minute.

## Decision

Locally, in Docker Compose, both services push every **new** reading as JSON onto the Redis list `readings` with `RPUSH`. Redis (`redis:7-alpine`) runs as a third container on the `airbreda` network. A list gives queue semantics: each message is taken by one consumer. Redis was chosen over a managed broker such as SQS or Kinesis because it runs as one container next to the services, costs nothing, needs no AWS credentials inside Compose, and is enough to demonstrate the pattern.

The services write to the database **first** and publish afterwards. The database is the source of truth; the queue is a side channel. If Redis is down, a service logs a `redis_unavailable` WARNING and finishes its run normally; only the queue messages of that run are lost. Only readings that were actually inserted or changed are published, so a re-run does not flood the queue with duplicates.

For data quality, null and stale NO2 values (the same value for three or more consecutive hours) are **flagged and written** with `is_flagged = TRUE`, logged as `DATA_QUALITY_ERROR` and recorded as events. For NDW, a speed of -1 is **never written**: the site speed is the flow-weighted average of the lanes with a valid speed, and if no lane is valid there is no speed row at all. Every -1 is logged as `DATA_QUALITY_ERROR`. It only counts as bad data, and towards the `BAD_DATA_THRESHOLD_EXCEEDED` error at more than ten events per hour, when the lane actually had vehicles.

Because the ingestion containers are run-once jobs, they cannot keep counters in memory or serve their own `/health`. Run results and bad-data events are stored in the tables `ingestion_runs` and `data_quality_events`; the view `source_health` gives the last successful fetch and the bad-data count per source for the dashboard's `/health`.

## Consequences

The pattern was exercised end to end: a Compose run put seven traffic readings on the queue (inspected with `LRANGE readings 0 -1`), and in a test with Redis unreachable the traffic service logged the warning and still wrote all its readings to the database. Because nothing consumes the list yet, Redis currently demonstrates the pattern without solving a problem in this system. With one consumer (the database), about eight readings every five minutes and a database that is rarely unavailable, a broker adds a moving part without benefit, which is why it is dropped on the VM.

Flagging instead of dropping NO2 gaps keeps the record complete: an outage stays visible and auditable, and the Day 4 training script decides explicitly whether flagged rows are excluded. Dropping them would silently remove the evidence that the station had a problem.

The same rule is deliberately not applied to NDW. A null NO2 value is a measurement slot that should have held a value. A speed of -1 on an empty lane is not a failed measurement: with no vehicle there is nothing to measure, so there is no value to flag. Counting it as bad data would also trigger the threshold every night, since both slip roads are often empty and the job runs twelve times an hour (two sites × twelve runs = 24 events per hour, above the limit of ten). A -1 on a lane that did carry traffic is a real sensor problem and is counted. The trade-off is a rule that is slightly more complex than the brief's, and a bad-data count that is no longer the raw number of -1 values.
