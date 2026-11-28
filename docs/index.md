# AirBreda: Architecture Design Document

## 1. The system as deployed

### 1.1 Components and data flows

```mermaid
flowchart TB
    subgraph EXT["Internet"]
        direction LR
        USER["Visitors and GitHub Actions<br/>browser · hourly health check"]
        NDW["NDW open data<br/>national traffic feed"]
        LMN["Luchtmeetnet API<br/>NO2 station NL10240"]
        DOP["Doppler<br/>secrets"]
    end

    subgraph AWS["AWS account · eu-west-1"]
        direction TB
        subgraph VMSG["Security group airbreda-vm-sg · inbound tcp 8000 only"]
            subgraph VM["EC2 t3.micro · instance role airbreda-ec2-role"]
                direction LR
                DASH["airbreda-dashboard<br/>port 8000 · model.pkl baked in"]
                CRON["cron"]
                AIR["airbreda-air<br/>hourly at :12"]
                TRF["airbreda-traffic<br/>every 5 min"]
                AGENT["SSM agent"]
            end
        end
        subgraph DBSG["Security group airbreda-db-sg · tcp 5432 from the VM only"]
            RDS[("RDS PostgreSQL 16<br/>private · TLS · encrypted")]
        end
        S3[("S3 airbreda-data-raw<br/>hourly CSV per site")]
        SSM["SSM Session Manager"]
    end

    subgraph OPS["Owner"]
        direction LR
        ADM["Laptop · airbreda-admin + MFA<br/>Terraform · SSH · database tunnel"]
        TRN["Laptop training<br/>replay → training data → model.pkl"]
        JET["Jetson collector at home<br/>raw NDW + NO2 every 5 min"]
    end

    USER -->|HTTP 8000| DASH
    LMN --> AIR
    NDW --> TRF
    DOP -.->|secrets in memory| CRON
    CRON --> AIR
    CRON --> TRF
    DASH -->|5432 TLS| RDS
    AIR -->|5432 TLS| RDS
    TRF -->|5432 TLS| RDS
    TRF -->|HTTPS · instance role| S3
    AGENT -->|HTTPS outbound| SSM
    ADM -->|HTTPS| SSM
    AGENT -.->|SSH · tunnel to 5432| RDS
    TRN --> S3
    JET -.->|files copied| TRN
```

Every five minutes cron starts the traffic container, which downloads the national NDW feed, keeps the four A27 sites, writes the readings to PostgreSQL and rewrites the current hour's CSV per site in S3. At minute 12 of every hour it starts the air container, which writes the latest NO2 values from station NL10240. The dashboard reads the newest readings from the database, adds a prediction from the model baked into its image, and serves them on port 8000. The model is trained on the laptop from the same database and bucket, including traffic history from the Jetson collector at home, and reaches the VM inside the dashboard image.

### 1.2 Trust boundaries

| Identity | Where it is used | What it can reach |
|---|---|---|
| `airbreda-admin` (IAM user, MFA) | Laptop | Everything in the account; runs Terraform; opens Session Manager sessions to the VM and the database tunnel |
| `airbreda-ec2-role` (instance role) | VM | Read, write and list objects in `airbreda-data-raw`, no delete; Session Manager channels; nothing else |
| `airbreda-dev` (IAM user, key in Doppler) | Laptop training scripts | Same bucket rights as the VM role |
| `airbreda-collector` (IAM user, key in Doppler) | Planned automated Jetson upload; not yet in use | Upload under `raw/` only; cannot read or delete |
| Doppler service token | VM, scoped to `~/airbreda` | Read-only access to the production secrets |
| Database user `airbreda` | Containers on the VM; laptop through the tunnel | All tables; the database accepts connections only from the VM's security group |
| Visitors and GitHub Actions | Internet | Port 8000 on the VM: three read-only endpoints serving public data |

No administrator port is open to the internet: there is no SSH port and no public database endpoint. Administrator access to the VM and the database goes through Session Manager, which requires an AWS login with MFA and records every session start in CloudTrail. The VM holds no AWS keys; it uses its instance role, and its only stored credential is the read-only Doppler token.

## 2. Architecture decision records

### ADR-001: Storage

**Context.** Luchtmeetnet publishes one NO2 value per hour for station NL10240, about 8,760 rows a year. NDW publishes the live state of the road network; sampling four A27 sites every five minutes, with an intensity and a speed each, gives at most about 840,000 rows a year. NDW keeps no history, so a sample not stored when published is lost for good. The dashboard needs the latest value per site, training needs both sources joined per hour, and retraining later needs a history independent of the live database. Readings can arrive more than once, because every air run re-reads the last ten hours.

**Decision.** Parsed readings go into Amazon RDS for PostgreSQL 16 (db.t4g.micro, 20 GB, encrypted), in one table `sensor_readings` keyed on `(station_id, timestamp, component)`, with all times in UTC. Writes are upserts that only change a row when its value or flag changes, so repeats are harmless and corrections replace earlier values. One private S3 bucket keeps an hourly CSV per site, rebuilt from the database on every run, as the history to retrain from. DynamoDB was rejected because the hourly join is natural in SQL and awkward in a key-value store; files queried with Athena were rejected because the dashboard needs fast single-row lookups.

**Consequences.** Time-range queries, the training join and latest-value lookups are plain indexed SQL, and repeated runs are safe by construction. The price is two stores to keep consistent, with the database as the source of truth, and about $12 a month for a database that is mostly idle. One long table for both sources keeps upserts and flags in one place, but every analysis has to pivot components into columns.

### ADR-002: Messaging and data quality

**Context.** The air service calls Luchtmeetnet once an hour; the traffic service downloads two national NDW files every five minutes. The brief asks for an event-driven step between ingestion and consumers. A broker helps when storage is unreliable, when several consumers need the same data, or when bursts must be smoothed. Both sources deliver imperfect data: a faulty Luchtmeetnet station still answers, with a null or the same value for hours, and NDW reports a speed of −1 for a lane without a valid speed, usually one no vehicle crossed.

**Decision.** In the local Compose setup both services push every new reading as JSON onto a Redis list. Redis was chosen over SQS or Kinesis because it runs as one container, costs nothing and needs no AWS credentials. The services write to the database first and publish afterwards; if Redis is down they log a warning and finish. Null and stale NO2 values (identical for three or more hours) are flagged and written, logged as `DATA_QUALITY_ERROR` and recorded as events. An NDW speed of −1 is never written: the site speed is the flow-weighted average of the valid lanes. Every −1 is logged, but it counts as bad data only when the lane carried vehicles. Run results and events are stored in the database, where a view feeds `/health`.

**Consequences.** The pattern was tested end to end, including with Redis unreachable, but with one consumer it solves no problem yet, so it is off on the VM (ADR-004). Flagging keeps NO2 outages visible and lets training exclude them explicitly. Not counting −1 on empty lanes keeps the error threshold meaningful: two empty slip roads and twelve runs an hour would give 24 events a night hour against a limit of ten.

### ADR-003: Availability and disaster recovery

**Context.** The dashboard informs; nobody's safety depends on it in real time. The system is one VM, one single-AZ database and one bucket. Per month, 99 % availability allows 7.2 hours of downtime, 99.5 % allows 3.6 hours and 99.9 % 43 minutes. NO2 can always be fetched again, but NDW traffic cannot: the feed only shows the live state. On 24–25 November the home collector lost its network for about 15.5 hours, and that traffic data is gone.

**Decision.** The objective for `/site/{id}` is 99.5 % a month. 99 % would tolerate a lost working day; 99.9 % is more than one VM can promise, since one reboot or failed deployment uses it up. Recovery is backup and restore, targeting about one hour to recover and at most five minutes of lost database writes: the infrastructure is Terraform code, RDS keeps point-in-time backups, and the hourly CSVs in S3 survive the loss of the VM or the database. Warm standby was rejected because it doubles the monthly cost for consumers who can tolerate an hour of downtime. For traffic data the design relies on a second, independent collector: the Jetson at home samples the same feed from another network. Its files are now copied by hand and replayed through the same parser; an automated hourly upload is planned, and its upload-only identity already exists.

**Consequences.** One rebuild a month fits the error budget, and a deliberate reboot cost one to two minutes. One VM, one availability zone, one region and the collector's home network remain single points of failure. The outage went unnoticed for hours; an hourly external health check now raises an alert when data goes stale.

### ADR-004: Compute

**Context.** The jobs need well under a minute of CPU per hour: about five seconds of traffic processing every five minutes and a short air run hourly. They must run unattended, and from Day 4 a dashboard must be reachable on port 8000. A server also raises two questions: how an administrator gets in when the laptop's IP changes, and how jobs get the database password without credentials copied onto the machine.

**Decision.** Compute is one EC2 t3.micro with Amazon Linux 2023, defined in Terraform and set up at first boot with Docker, cron and the Doppler CLI. Cron starts each job as a run-once container: air at minute 12, traffic every five minutes, with a lock against overlapping runs. Scheduled Fargate tasks were rejected: they remove OS patching but add a registry, task definitions, a scheduler and a load balancer for under a minute of work an hour. Administrators reach the VM only through AWS Systems Manager Session Manager: its agent connects out and SSH runs inside that tunnel, so no inbound port is open. SSH from one IP was rejected because it needs an open port and breaks on every IP change; a bastion only moves the open port. The VM's role gets only the five actions sessions need. Secrets come from Doppler at run time through a read-only token, and S3 access uses the instance role. Redis is dropped, since nothing keeps a queue alive or reads it.

**Consequences.** Compute costs about $13.70 a month including IP address and disk. The VM is a single point of failure, but it still fits at 50 corridors, because the traffic job downloads the same national file however many sites it extracts. IAM is now the gate: any identity allowed to start sessions can open a shell. Outbound traffic stays unrestricted, as security groups cannot filter by domain. One unexpected issue: changing a security group's description forces a replacement that would have deadlocked against the database's rule; reading the Terraform plan caught it.

### ADR-005: Serving the dashboard

**Context.** The dashboard serves `/site/{id}`, `/health` and a page with measured NO2, predicted NO2, risk and total congestion. Unlike the jobs it runs continuously, must survive reboots and is open to the internet. A review before opening the port found two problems: each request opened its own database connection, so a burst could starve ingestion of connections and lose NDW data for good; and a scanner in CI flagged the database as publicly accessible, because the laptop still connected to a public endpoint.

**Decision.** The dashboard is a third container on the same VM, started with `--restart unless-stopped`, receiving only the database variables, with the model baked into its image. It keeps one in-memory snapshot of the latest data for all sites, refreshed at most once a minute; failures are not cached. Redis was rejected as the cache, because with one process memory is faster and adds nothing to run. API documentation pages are off and every request is logged as JSON. The database was made private: it accepts only the VM's security group, and the laptop reaches it through a Session Manager port forward via the VM. GitHub Actions lints, tests, builds and scans on every push, and checks the live dashboard hourly.

**Consequences.** The dashboard worked on its first request, and a deliberate reboot brought it back within two minutes without intervention. 200 test requests caused two database connections, and the public-database finding disappeared. A local three-service Compose run against the private database is no longer possible, so CI builds the images and the VM is the integration test; testing did catch a removed framework startup hook. Accepted risks are plain HTTP, the dashboard's use of the master database user, and its container's access to the instance role. TLS, several processes or a higher availability target would move it behind a load balancer onto managed containers. This ADR extends ADR-004.

### ADR-006: The model

**Context.** The dashboard must show an exceedance risk per site from a model trained on AirBreda's own data; the brief prescribes a linear regression on total traffic intensity and hour of day. NO2 comes hourly from one station, published 20 to 30 minutes late, with timestamps marking the end of the hour. After joining, 57 hours have both NO2 and complete traffic, from 24 to 27 November, all late-November weekdays.

**Decision.** The home collector's raw files are replayed through the same parsing and quality code as the live jobs. Each NO2 value for the hour ending at T is paired with each site's average intensity over the preceding hour; an hour counts only if all four sites have at least six of twelve samples, and flagged NO2 is excluded. The hour is Amsterdam time, so rush hours survive daylight saving. Training and dashboard share one module for these rules and both average five-minute samples per hour, avoiding training-serving skew. `LinearRegression` is tested on a chronological split against a mean baseline, then fitted on all hours; with three parameters it cannot memorise the data as a forest would. The risk is `1 / (1 + e^(−0.2 × (predicted − 25)))`: 25 µg/m³ is the WHO 24-hour guideline, as the EU one-hour limit of 200 is never approached in Breda. The model is baked into the image with its threshold and library version; if prediction fails, measured values still show without a prediction.

**Consequences.** Traffic adds about 1.8 µg/m³ per 1,000 vehicles an hour, the right sign, and explains about 16 % of the variation. On the last 15 hours the model missed by 10.9 µg/m³ on average against 5.4 for the baseline: the relationship did not hold into the third day, most likely because of weather. The prediction is a nowcast for the current hour, while the newest measurement is one to two hours old. All sites show the same prediction; one station suffices because all four lie within a few hundred metres of it.

## 3. Trade-offs

### 3.1 Storage

We considered DynamoDB, files in S3 queried with Athena, and a relational database next to a bucket. We chose RDS PostgreSQL for the readings, about 850,000 rows a year for four sites and one station, with idempotent upserts, plus one S3 bucket with an hourly CSV per site as history to retrain from. The deciding factor was the hourly join between the two sources, which is one SQL query, and the dashboard's latest-value lookups, which a database index serves in milliseconds. We gave up a single store: two copies to keep consistent, with the database as the source of truth, and a database that costs about $15 a month including storage while holding a few hundred megabytes.

### 3.2 Compute

We considered scheduled Fargate tasks with an always-on dashboard task behind a load balancer, and a single virtual machine. We chose one t3.micro running three containers for about $13.70 a month. The workload needs under a minute of CPU per hour, and the Fargate design would cost about $9 a month for the dashboard task plus about $18 for the load balancer, twice as much, with a registry, task definitions and a scheduler to maintain. We gave up automatic replacement of a failed host, managed OS patching and zero-downtime deploys: the VM is a single point of failure, a reboot takes the dashboard down for one to two minutes, and deploying means copying the code and rebuilding by hand.

### 3.3 Messaging

We considered Redis, Amazon SQS and direct writes to the database. Redis carried every reading between ingestion and storage in the local Day 2 setup and was tested with the broker down. On the VM we chose direct, idempotent writes. The system produces about eight readings every five minutes, roughly 2,300 a day, for exactly one consumer, and run-once jobs have no process to keep a queue alive; SQS would have been almost free at this volume but still needs a consumer. We gave up buffering and fan-out: if the database is unreachable, that run's five minutes of traffic samples are lost (NO2 is re-read by the next run), and a second consumer, such as real-time alerts, would need the queue back.

### 3.4 Disaster recovery

We compared backup and restore with warm standby for a 99.5 % objective, an error budget of 3.6 hours a month. We chose backup and restore: Terraform recreates the infrastructure, RDS restores to any point in the last day, and S3 keeps the hourly history, for about one hour to recover and at most five minutes of lost writes. Warm standby, a second VM in another zone and a Multi-AZ database, would add about $20 a month and double the cost. For the only data that cannot be recovered, NDW traffic, we rely on a second collector at home. We gave up automatic failover and long backup retention, and accept that the collector's home network is itself a single point of failure: its outage lost about 15.5 hours of traffic data.

## 4. Why this cloud provider: a note for the municipality of Breda

AirBreda runs on Amazon Web Services (AWS), in its data centres in Ireland. This note explains, without technical terms, what that gives the municipality, why it is a reasonable choice for a Dutch public organisation, and what it would cost to move away.

**What AWS gives us.** We rent computing power, a database and file storage by the hour instead of buying and maintaining our own servers. For this project that costs about $30 a month. AWS takes care of the physical security of the buildings, the hardware and automatic backups of the database. Every part of the system is written down as a recipe, so the whole setup can be rebuilt in about an hour if something goes badly wrong. If AirBreda grows from one stretch of road to fifty, the same setup grows with it for about $60 a month.

**Why it fits the Dutch public sector.** All data is stored in the European Union, so it falls under European privacy law. Everything is encrypted, both while it is stored and while it travels over the internet. Nobody can log in to the system without a personal account with a second login step, and every login is recorded. AWS is independently certified against the international standard for information security, which helps when the municipality checks the system against the government's own security baseline. One point deserves honesty: AWS is an American company, and American authorities can in principle demand data from it. For AirBreda that risk is small, because it only holds data that is already public, traffic counts and air measurements, and no information about residents. If personal data were ever added, such as complaints from residents, that assessment would have to be made again.

**What we would lose by switching.** The data is stored in common, open formats, and the software runs in standard packages that work with any provider or in the municipality's own data centre. Moving would mean rewriting the recipe that builds the system for the new provider, a few days of work, and taking over tasks AWS now does for us, such as backups, security updates and guarding the buildings. The project is not locked in; switching costs time, not data.

## 5. Costs at 1, 10 and 50 corridors

Monthly on-demand cost in AWS eu-west-1 (Ireland) in US dollars, for one corridor (today: four NDW sites and one NO2 station), ten and fifty. A month is 730 hours.

| Component | 1 corridor | 10 corridors | 50 corridors |
|---|---|---|---|
| **Compute**: EC2, public IPv4, 20 GB gp3 disk | t3.micro: $13.73 | t3.micro: $13.73 | t3.small: $22.05 |
| **Database**: RDS PostgreSQL, single-AZ, 20 GB gp2 | db.t4g.micro: $14.95 | db.t4g.micro: $14.95 | db.t4g.small: $28.54 |
| **Object storage**: S3 Standard, requests and storage | $0.18 | $1.76 | $8.76 |
| **Total** | **$28.86** | **$30.44** | **$59.35** |

**Does one VM still fit?** Yes at 10 corridors, and yes at 50 with a t3.small. The traffic job downloads the same national NDW file whatever the number of sites, so its CPU time barely changes; at 50 corridors it writes about 400 readings per run instead of 8, which takes seconds, and the larger instance gives the dashboard memory for 200 sites. What grows is risk, not load: at 50 corridors one machine carries fifty road sections' irrecoverable traffic data, which is the point to move to managed containers and a Multi-AZ database.

**Assumptions.** Unit prices: EC2 t3.micro $0.0114 and t3.small $0.0228 an hour, public IPv4 $0.005 an hour, gp3 $0.088 per GB-month, RDS db.t4g.micro $0.017 and db.t4g.small about $0.036 an hour, RDS gp2 $0.127 per GB-month, S3 $0.005 per 1,000 PUT requests and $0.023 per GB-month. Each corridor rewrites four hourly CSVs every five minutes, about 35,000 PUT requests a month; writing each CSV once per completed hour would cut that twelvefold, to $0.73 at 50 corridors. One corridor adds about 130 MB of database data a year, so 20 GB lasts about three years at 50 corridors. Data transfer, monitoring, Doppler and GitHub stay at or near zero at this size.

**AWS Pricing Calculator.** Region Europe (Ireland): Amazon EC2 (Linux, on-demand, 20 GB gp3, one public IPv4 address), Amazon RDS for PostgreSQL (single-AZ, on-demand, 20 GB gp2) and Amazon S3 Standard (1 GB; 35,000, 350,000 and 1,750,000 PUT requests). Saved estimate: *link to be added*.

## 6. Reflection

### 6.1 The decision I am least confident about

I am least confident about serving a model trained on 57 hours. Those hours cover two and a half late-November weekdays, with a 15.5-hour gap from the collector's outage, and no weekend, holiday or change of season. The model has the right direction, more traffic means more NO2, but traffic explains only about 16 % of the variation, and on the last 15 hours it did worse than always predicting the average. I still deployed it, because the brief asks for a risk from our own model and because a weak model that is measured honestly is better than a strong-looking one that is not. But the dashboard shows its prediction with the same confidence as a measurement, and nothing on the page tells a reader that it rests on three days.

What would make me confident is time, not a better algorithm. Six to eight weeks of uninterrupted data, including weekends and different weather, would let me test the model week by week on data it has not seen. If it then beats both the average and the simple rule "the next hour equals the last hour", I would trust it; if not, the page should show measurements only.

### 6.2 The model with a full year of data

A year gives about 8,760 hours across all seasons, weekends and holidays, which changes what is possible. I would keep the linear model as a reference and add what traffic does not explain: the hour of day as a cyclical feature, so 23:00 and 01:00 are close; the day of the week and public holidays; wind speed and direction, temperature and rain from the nearest KNMI station; NO2 at a background station outside the city, to separate local traffic from regional pollution; and NO2 from the previous hours. With that, gradient-boosted trees become a fair comparison, because there is finally enough data to learn interactions such as rush hour without wind. Evaluation would use rolling time-based splits, training on everything up to a week and testing on that week, against two baselines, the previous hour and the average for that hour and weekday, and would look separately at high-pollution episodes, because those are the hours the dashboard exists for.

### 6.3 The first production addition

Four additions are needed, in this order. First, least privilege for the dashboard, its only public part: a read-only database user, and a firewall rule that stops its container from reaching the VM's instance role. That costs nothing and limits what a compromised dashboard could do. Second, the automated hourly upload from the home collector to S3, which is already planned and has its identity in place; it turns the second collector from a manual fallback into recovery for the one dataset that cannot be fetched again. Third, TLS behind a load balancer, about $18 a month, so visitors get an encrypted connection on a proper domain name. Fourth, managed containers and a Multi-AZ database, about $20 a month more, once more corridors or a higher availability target make one machine too much risk. Monitoring is not on this list because it already exists: the hourly external check would have caught the collector's outage in its first hour instead of its sixteenth.

<script type="module">
import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";
document.querySelectorAll("div.language-mermaid, pre > code.language-mermaid").forEach((el) => {
  const block = el.matches("code") ? el.parentElement : el;
  const div = document.createElement("div");
  div.className = "mermaid";
  div.textContent = el.textContent;
  block.replaceWith(div);
});
mermaid.initialize({ startOnLoad: false });
await mermaid.run();
</script>
