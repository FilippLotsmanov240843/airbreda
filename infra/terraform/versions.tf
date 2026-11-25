terraform {
  required_version = ">= 1.11"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    doppler = {
      source = "DopplerHQ/doppler"
    }
    http = {
      source  = "hashicorp/http"
      version = "~> 3.4"
    }
  }
}
