# AWS: credentials come from the PowerShell window, not from this file:
#   normal:   $env:AWS_PROFILE = "airbreda"          (your `aws login --profile airbreda` session)
#   fallback: aws configure export-credentials --profile airbreda --format powershell | Invoke-Expression
# No profile is hard-coded here on purpose: it would decide which of those two wins, and sources
# disagree on the precedence. The guard in identity.tf stops the run if the wrong identity
# (e.g. SenSei-dev from the default profile) is picked up.
provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account_id]

  # Added to every AWS resource Terraform creates, so AirBreda is easy to tell
  # apart from SenSei in the same account (costs, cleanup).
  default_tags {
    tags = {
      project    = "airbreda"
      managed_by = "terraform"
    }
  }
}

# Doppler: reads the DOPPLER_TOKEN environment variable, set per PowerShell window with
#   $env:DOPPLER_TOKEN = (doppler configure get token --plain)
provider "doppler" {}
