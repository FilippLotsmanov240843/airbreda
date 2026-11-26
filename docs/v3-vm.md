# Diagram v3: one VM in the cloud (Day 3)

```mermaid
flowchart LR
    LMN["Luchtmeetnet API"]
    NDW["NDW open data"]
    DOP["Doppler<br/>airbreda/prd"]

    subgraph Admin["Laptop (airbreda-admin, aws login + MFA)"]
        SSH["ssh airbreda-vm<br/>SSH over Session Manager"]
    end

    subgraph AWS["AWS account 250832563253, eu-west-1"]
        SSM["SSM Session Manager"]

        subgraph VPC["Default VPC"]
            subgraph SG["Security group airbreda-vm-sg<br/>inbound: none · outbound: all"]
                subgraph VM["EC2 t3.micro · role airbreda-ec2-role"]
                    AGENT["SSM agent"]
                    CRON["cron<br/>air :12 · traffic */5"]
                    AIR["airbreda-air<br/>run-once container"]
                    TRF["airbreda-traffic<br/>run-once container"]
                end
            end
            RDS[("RDS PostgreSQL<br/>SG: 5432 from VM SG + my IP")]
        end

        S3[("S3 airbreda-data-raw<br/>ndw/…/HH-site.csv · raw/")]
    end

    JET["Jetson collector<br/>key: raw/ upload only"]

    SSH -->|HTTPS 443| SSM
    AGENT -->|HTTPS 443, outbound| SSM
    CRON -->|doppler run| AIR
    CRON -->|doppler run| TRF
    DOP -.->|secrets in memory, service token| CRON
    LMN --> AIR
    NDW --> TRF
    AIR -->|Postgres + TLS| RDS
    TRF -->|Postgres + TLS| RDS
    TRF -->|HTTPS, instance role| S3
    JET -.->|planned| S3
```

Trust boundaries: the admin reaches the VM only through Session Manager (IAM login with MFA), with no inbound port. The VM reads secrets from Doppler with a read-only service token and reaches S3 through its instance role, without stored AWS keys. The database accepts connections only from the VM's security group and the admin IP. The queue from v2 is removed (ADR-004). Not shown: `SenSei-dev`, a second administrator in the same account, which can reach every resource here.
