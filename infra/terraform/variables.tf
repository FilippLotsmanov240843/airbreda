variable "region" {
  description = "AWS region for every AirBreda resource. Keep everything in one region."
  type        = string
  default     = "eu-west-1"
}

variable "account_id" {
  description = "The AWS account AirBreda lives in (shared with SenSei)."
  type        = string
  default     = "250832563253"
}

variable "allowed_caller_arns" {
  description = "Identities allowed to run this Terraform. Blocks root and e.g. SenSei-dev from the default profile. Add root back here only for an emergency."
  type        = list(string)
  default     = ["arn:aws:iam::250832563253:user/airbreda-admin"]
}

variable "bucket_name" {
  description = "Raw-data bucket (already created by hand, adopted via import in s3.tf)"
  type        = string
  default     = "airbreda-data-raw"
}
