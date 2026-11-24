# AirBreda — Day 2 progress: cloud setup

## Summary

On day 2 the AWS foundation for AirBreda was set up from a Windows laptop, with infrastructure in Terraform and every secret in Doppler. No `.env` files and no long-lived admin keys exist anywhere. Data pulling (the Jetson collector) is covered in a separate document.

In place at the end of the day:

- **S3 bucket** `airbreda-data-raw` in eu-west-1: private, HTTPS-only (TLS 1.2+), managed by Terraform.
- **Four identities**: `airbreda-admin` (operator), `airbreda-ec2-role` (future VM), `airbreda-dev` (laptop code), `airbreda-collector` (Jetson, upload-only).
- **Doppler** holding the bucket, region and both machine access keys for the laptop, VM and Jetson configs.
- **All 10 access tests passed**: each identity can do exactly what it should and nothing more.

## Laptop tooling (Windows)

Three command-line tools run in PowerShell, all installed with winget. The repo lives in `C:\Users\Filip Letmanov\Elective`, with Terraform in `infra\terraform\`.

| Tool | Installed with | Used for | Login |
| --- | --- | --- | --- |
| AWS CLI v2 | `winget install -e --id Amazon.AWSCLI` | talking to AWS | `aws login --profile airbreda` (browser, short-lived credentials, no stored keys) |
| Doppler CLI | `winget install doppler.doppler` | storing and injecting secrets | `doppler login`; folder linked to `airbreda/dev` with `doppler setup` |
| Terraform | `winget install Hashicorp.Terraform` | describing and creating AWS resources | uses the `aws login` session and the Doppler login |

Each new PowerShell window needs two lines before Terraform runs. Both last only until the window closes:

```powershell
$env:AWS_PROFILE = "airbreda"
$env:DOPPLER_TOKEN = (doppler configure get token --plain)
```

The `default` AWS profile stays pointed at the separate SenSei project and is never used for AirBreda.

## AWS account and operator identity

All work now runs as the IAM user `airbreda-admin`, not root.&#32;

1. Root logged in once through `aws login` to create the bucket and bootstrap access.
2. `airbreda-admin` was created by hand in the IAM console: AdministratorAccess, custom console password, MFA (authenticator app), 5-hour sign-in duration, tag `project=airbreda`.
3. As root: IAM user access to billing information was activated, so the admin user can manage the budget alert later. Root has MFA.
4. The CLI profile `airbreda` was switched from root to `airbreda-admin` with `aws login --profile airbreda`.

Root is now only for account-level settings and emergencies. The admin user was deliberately created outside Terraform: it is the identity that runs Terraform, so Terraform must not be able to delete it, and its password must not end up in Terraform's state.

## Secrets management with Doppler

Every value a program needs lives in Doppler and is injected at run time with `doppler run -- <command>`; nothing is written to a `.env` file. Two projects keep the Jetson apart from the database and laptop secrets.

| Doppler project / config | Used by | Holds today |
| --- | --- | --- |
| `airbreda` / `dev` | laptop code | S3\_BUCKET, AWS\_REGION, AWS\_DEFAULT\_REGION, `airbreda-dev` access key |
| `airbreda` / `prd` | VM (Day 3) | S3\_BUCKET, AWS\_REGION, AWS\_DEFAULT\_REGION (the VM uses its role, no key) |
| `airbreda-collector` / `prd` | Jetson | S3\_BUCKET, AWS\_REGION, AWS\_DEFAULT\_REGION, `airbreda-collector` access key |

Rules:

- Non-secret values (bucket, region, later the database host) are written by Terraform, so they are only changed through Terraform.
- Secrets (access keys, later the database password) go straight into Doppler from the command line and never pass through Terraform.
- Terraform is never run through `doppler run`: the `airbreda/dev` keys would override the admin login.

## Infrastructure as code with Terraform

All AWS resources except the operator user are described in `infra/terraform/` and created with `terraform plan -out main.tfplan` followed by `terraform apply main.tfplan`. Terraform is optional in the brief (Extension); it was chosen because one `terraform destroy` removes only AirBreda's resources in the shared account.

| File | Contents |
| --- | --- |
| `versions.tf` | Terraform >= 1.6, providers `hashicorp/aws ~> 6.0` and `DopplerHQ/doppler` |
| `providers.tf` | region eu-west-1, only account `250832563253` allowed, default tags; no hard-coded profile |
| `variables.tf` | region, account ID, allowed caller (`user/airbreda-admin`), bucket name |
| `identity.tf` | safety check: stops before any change unless Terraform runs as `airbreda-admin` |
| `s3.tf` | bucket (imported), public access block, HTTPS-only bucket policy |
| `iam.tf` | bucket policy for VM and laptop, EC2 role and instance profile, both machine users |
| `doppler.tf` | writes S3\_BUCKET and region into the three Doppler configs |
| `outputs.tf` | bucket name, ARN, region |
| `.gitignore` | keeps `.terraform/`, state and plan files out of Git |

The state file (`terraform.tfstate`) stays local and is never committed; the lock file `.terraform.lock.hcl` is committed to pin provider versions. The bucket was first created by hand with the CLI and then adopted with an `import` block, so no data or settings were lost.

## Resources and access

&#91;embedded content: identities and bucket access · trust boundaries\]

The Jetson identity is the tightest: it can only add files under `raw/`. The laptop code and the VM can read and write the whole bucket but cannot delete.

| Resource | Name | Notes |
| --- | --- | --- |
| S3 bucket | `airbreda-data-raw` | eu-west-1, imported into Terraform, protected against `terraform destroy` |
| Public access block | on the bucket | all four settings on |
| Bucket policy | on the bucket | denies non-HTTPS and TLS older than 1.2 |
| IAM policy | `airbreda-bucket-rw` | ListBucket on the bucket, Get/PutObject on objects, no delete |
| IAM role + instance profile | `airbreda-ec2-role`, `airbreda-ec2-profile` | for the Day 3 VM |
| IAM user | `airbreda-dev` | `airbreda-bucket-rw`; key in Doppler `airbreda/dev` |
| IAM user | `airbreda-collector` | inline `raw-upload-only`; key in Doppler `airbreda-collector/prd` |
| IAM user (by hand) | `airbreda-admin` | AdministratorAccess, MFA; runs Terraform |

## Verification

All 10 access tests passed on 24 Nov 2026 at 15:47, using the real keys injected by Doppler. Test files were removed afterwards by `airbreda-admin`.

| # | Identity | Action | Expected | Result |
| --- | --- | --- | --- | --- |
| 1 | airbreda-dev | who am I | `user/airbreda-dev` | pass |
| 2 | airbreda-dev | list bucket | allowed | pass |
| 3 | airbreda-dev | upload object | allowed | pass |
| 4 | airbreda-dev | delete object | AccessDenied | pass |
| 5 | airbreda-collector | who am I | `user/airbreda-collector` | pass |
| 6 | airbreda-collector | list `raw/` | allowed | pass |
| 7 | airbreda-collector | upload to `raw/` | allowed | pass |
| 8 | airbreda-collector | list whole bucket | AccessDenied | pass |
| 9 | airbreda-collector | upload to `ndw/` | AccessDenied | pass |
| 10 | airbreda-collector | read object | 403 Forbidden | pass |

Other checks: `terraform plan` should report no changes after the IAM apply (still to confirm), the bucket policy contains both deny rules, and `git check-ignore` confirms state, plan and `.terraform/` are ignored. The EC2 role cannot be tested until the VM exists on Day 3.

## Decisions and trade-offs

These are the inputs for ADR-004 and ADR-005 and the security part of the design document.

| Decision | Chosen | Rejected | Why |
| --- | --- | --- | --- |
| Secrets | Doppler, injected at run time | `.env` files | no plaintext secret files on disk or in Git; one source for laptop, VM and Jetson |
| Infrastructure | Terraform (local state) | CLI commands or scripts | reproducible, reviewable in Git, clean teardown in a shared account |
| Operator login | `aws login` as `airbreda-admin` with MFA | root, or an IAM access key on the laptop | short-lived credentials, root kept for emergencies |
| Admin user | created by hand | created by Terraform | Terraform must not delete the identity that runs it; password stays out of state |
| Machine keys | created by CLI, piped into Doppler | `aws_iam_access_key` in Terraform | Terraform state is plaintext and would hold the secret key |
| Bucket permissions | scoped from day 1 (no delete) | full S3 access now, tighten on Day 4 (as the brief suggests) | least privilege from the start |
| Jetson identity | separate upload-only user | sharing `airbreda-dev` | a leaked Jetson key cannot read data, write outside `raw/` or delete |
| Transport | bucket policy denies non-HTTPS and TLS < 1.2 | relying on client defaults | enforced at the bucket for every identity |
| Region | eu-west-1 (Ireland) | eu-central-1 (Frankfurt) | matches the course brief; both are EU, cost difference is small |

Known shortcut: `airbreda-admin` has full AdministratorAccess. A narrower policy is possible but not worth it for a five-day course.

## Problems and fixes

Each of these cost time once; together they make a good "one unexpected operational issue" for ADR-004.

| Problem | Cause | Fix |
| --- | --- | --- |
| `aws login` offered to overwrite the `default` profile | no profile given; `default` belongs to SenSei | answered no; always use `--profile airbreda` |
| Bash scripts unusable | laptop is Windows | switched to PowerShell commands and Terraform |
| `terraform init`: no provider `hashicorp/doppler` | `versions.tf` was missing, so Terraform guessed the wrong source | saved the missing files, deleted `.terraform`, ran init again |
| `terraform plan -out=main.tfplan`: too many arguments | PowerShell splits the argument at the dot | `terraform plan -out main.tfplan` |
| Plan stopped: caller not allowed | `variables.tf` still allowed only root after switching to `airbreda-admin` | replaced `variables.tf`; error message made clearer |
| Unclear which login Terraform uses | sources disagree whether a provider `profile` beats environment keys | removed the profile from `providers.tf`; identity check guards instead |
| `git check-ignore` missed `.terraform` | paths given relative to the wrong folder | ran it with paths relative to `infra/terraform` |

## Next steps

- [ ] Confirm `terraform plan` shows no changes, then commit `infra/terraform`
- [ ] Budget alert in Terraform (decide: AirBreda-only via the `project` tag, or the whole shared account)
- [ ] Security groups: SSH and Postgres only from the VM and my IP
- [ ] RDS PostgreSQL: password generated straight into Doppler, host and port written by Terraform, schema applied
- [ ] Jetson: Doppler CLI, read-only token for `airbreda-collector/prd`, hourly upload to `raw/` (details in the data-pulling document)
- [ ] Day 3: EC2 VM with the instance profile, Doppler token for `airbreda/prd`, cron through Doppler
- [ ] After Day 5: `terraform destroy`, then empty and delete the protected bucket by hand
