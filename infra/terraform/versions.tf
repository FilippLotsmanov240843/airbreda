terraform {
  # 1.6+ lets import blocks use variables
  required_version = ">= 1.6"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    doppler = {
      source = "DopplerHQ/doppler"
    }
  }
}
