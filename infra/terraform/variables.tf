variable "region" {
  description = "AWS region"
  type        = string
  default     = "eu-west-1"
}

variable "account_id" {
  description = "AirBreda AWS account"
  type        = string
  default     = "250832563253"
}

variable "allowed_caller_arns" {
  description = "Identities allowed to run this Terraform"
  type        = list(string)
  default     = ["arn:aws:iam::250832563253:user/airbreda-admin"]
}

variable "bucket_name" {
  description = "Raw-data bucket"
  type        = string
  default     = "airbreda-data-raw"
}

variable "alert_email" {
  description = "Budget alert recipient"
  type        = string
}

variable "budget_limit_usd" {
  description = "Monthly budget in USD"
  type        = number
  default     = 10
}

variable "db_instance_class" {
  description = "RDS instance class"
  type        = string
  default     = "db.t4g.micro"
}

variable "vm_instance_type" {
  description = "EC2 instance type"
  type        = string
  default     = "t3.micro"
}

variable "ssh_public_key_path" {
  description = "SSH public key for ec2-user"
  type        = string
  default     = "~/.ssh/id_ed25519.pub"
}

variable "db_password" {
  description = "RDS master password (from Doppler)"
  type        = string
  sensitive   = true
  ephemeral   = true
}

variable "db_password_version" {
  description = "Bump to push a new DB_PASSWORD"
  type        = number
  default     = 1
}
