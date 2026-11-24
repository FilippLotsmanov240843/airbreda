# Terraform writes NON-SECRET values it knows into Doppler, so the laptop (airbreda/dev),
# the VM (airbreda/prd) and the Jetson (airbreda-collector/prd) all read them from one place.
#
# Rule: never put real secrets (passwords, access keys) through Terraform. Anything Terraform
# reads or writes is also saved in plain text in terraform.tfstate. Secrets go into Doppler
# directly with the Doppler CLI.

locals {
  doppler_targets = {
    "airbreda/dev"           = { project = "airbreda", config = "dev" }
    "airbreda/prd"           = { project = "airbreda", config = "prd" }
    "airbreda-collector/prd" = { project = "airbreda-collector", config = "prd" }
  }

  shared_values = {
    S3_BUCKET          = aws_s3_bucket.raw.bucket
    AWS_REGION         = var.region
    AWS_DEFAULT_REGION = var.region
  }

  # One entry per (config, secret name), e.g. "airbreda/dev:S3_BUCKET"
  doppler_entries = merge([
    for target_key, target in local.doppler_targets : {
      for name, value in local.shared_values :
      "${target_key}:${name}" => {
        project = target.project
        config  = target.config
        name    = name
        value   = value
      }
    }
  ]...)
}

resource "doppler_secret" "shared" {
  for_each = local.doppler_entries

  project = each.value.project
  config  = each.value.config
  name    = each.value.name
  value   = each.value.value
}
