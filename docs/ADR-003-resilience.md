# ADR-003: 99.5 % SLO for /site/{id}; backup-and-restore recovery with a second, independent collector

- Status: Accepted
- Date: 2026-11-25

## Context

The user-facing part of AirBreda is the `/site/{id}` endpoint and the dashboard built on it: the latest NO2, traffic intensity and predicted risk for four A27 sites. It informs, but nobody's safety depends on it in real time. The deployed system is deliberately small: one EC2 VM (t3.micro) running the ingestion jobs and the dashboard, one single-AZ RDS PostgreSQL instance, and one S3 bucket, all in eu-west-1.

Three availability targets were considered for `/site/{id}`, measured monthly (30 days):

| SLO | Allowed downtime (error budget) |
|---|---|
| 99 % | 7.2 hours |
| 99.5 % | 3.6 hours |
| 99.9 % | 43 minutes |

The data has two very different recovery profiles. NO2 history can always be fetched again from Luchtmeetnet, which keeps history. NDW traffic cannot: it only publishes the live state, so every minute that nobody samples is lost for good. This is not theoretical. On 24–25 November the Jetson collector lost its network connection for about 15.5 hours (DNS failures from 18:35 to 10:10 UTC); cron kept running, but no traffic data could be fetched for that period, and it can never be recovered.

## Decision

The service level objective for `/site/{id}` is **99.5 % per month**, an error budget of about 3.6 hours. 99 % would allow a full working day of downtime each month without any action, which is too lax for a public dashboard. 99.9 % leaves 43 minutes, which a single VM cannot promise: one reboot after an OS update, a rebuild or a failed deployment can use that up. Reaching it would need at least two instances behind a load balancer and a Multi-AZ database.

The recovery tier is **backup and restore** for compute and database, with a target RTO of about one hour and an RPO of about five minutes for the database. The infrastructure is defined in Terraform (bucket, IAM, network and database now, the VM from Day 3) and can be recreated with one apply; RDS keeps automated backups with point-in-time restore; the hourly CSVs and raw files in S3 survive any loss of the VM or the database. The brief suggests warm standby (15-minute RTO, one-hour RPO); that tier is not chosen, because it roughly doubles the monthly cost for a service whose consumers can tolerate an hour of downtime.

For the data that cannot be recovered, the design relies on **a second, independent collector** instead of a standby VM. The Jetson at home and the cloud VM both sample NDW every five minutes, from different networks and failure domains. An outage of one of them, like the Jetson's network failure, is covered by the other. The Jetson's raw files are uploaded to `raw/` in the same bucket and can be replayed through the same parser to fill gaps in the cloud data.

## Consequences

The baseline costs roughly $20 a month on demand in eu-west-1: about $8.32 for the t3.micro VM and about $12 for the single-AZ db.t4g.micro database, plus a small amount of storage. The next tier, warm standby, would add a second VM in another Availability Zone (about $8 a month) and a Multi-AZ database with a standby (roughly doubling the database to about $24 a month), so about $20 a month extra: twice the current cost. All figures are on-demand list prices from third-party price trackers and must be confirmed in the AWS Pricing Calculator for the Day 5 cost table.

An hour of downtime is within the error budget, so one full rebuild a month is acceptable. During that hour the dashboard is unavailable, but no traffic data is lost as long as the Jetson keeps collecting, and NO2 is re-read automatically by the next run.

The weak points remain single points of failure: one VM, one Availability Zone for the database, one region, and the Jetson's single home network. The Jetson outage also showed that a failure can go unnoticed for half a day; checking `/health` and the collector's status by hand is not monitoring. The first improvements, in order, would be an automated alert on `last_successful_fetch`, a more robust network setup for the Jetson (wired connection, fallback DNS), and a Multi-AZ database if the SLO is ever raised to 99.9 %.
