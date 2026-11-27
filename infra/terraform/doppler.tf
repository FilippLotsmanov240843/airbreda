locals {
  all_targets = {
    "airbreda/dev"           = { project = "airbreda", config = "dev" }
    "airbreda/prd"           = { project = "airbreda", config = "prd" }
    "airbreda-collector/prd" = { project = "airbreda-collector", config = "prd" }
  }

  app_targets = {
    "airbreda/dev" = { project = "airbreda", config = "dev" }
    "airbreda/prd" = { project = "airbreda", config = "prd" }
  }

  shared_values = {
    S3_BUCKET          = aws_s3_bucket.raw.bucket
    AWS_REGION         = var.region
    AWS_DEFAULT_REGION = var.region
  }

  db_values = {
    DB_HOST = aws_db_instance.main.address
    DB_PORT = tostring(aws_db_instance.main.port)
    DB_NAME = aws_db_instance.main.db_name
    DB_USER = aws_db_instance.main.username
  }

  db_overrides = {
    "airbreda/dev" = { DB_HOST = "localhost" }
  }

  shared_entries = merge([
    for target_key, target in local.all_targets : {
      for name, value in local.shared_values :
      "${target_key}:${name}" => { project = target.project, config = target.config, name = name, value = value }
    }
  ]...)

  db_entries = merge([
    for target_key, target in local.app_targets : {
      for name, value in merge(local.db_values, lookup(local.db_overrides, target_key, {})) :
      "${target_key}:${name}" => { project = target.project, config = target.config, name = name, value = value }
    }
  ]...)
}

resource "doppler_secret" "shared" {
  for_each = local.shared_entries

  project = each.value.project
  config  = each.value.config
  name    = each.value.name
  value   = each.value.value
}

resource "doppler_secret" "db" {
  for_each = local.db_entries

  project = each.value.project
  config  = each.value.config
  name    = each.value.name
  value   = each.value.value
}
