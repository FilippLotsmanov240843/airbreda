data "aws_caller_identity" "current" {
  lifecycle {
    postcondition {
      condition     = contains(var.allowed_caller_arns, self.arn)
      error_message = "Terraform is running as ${self.arn}, which is not in allowed_caller_arns (variables.tf). If that is the wrong identity: run $env:AWS_PROFILE = \"airbreda\" (and aws login --profile airbreda if the session expired). If it is the right identity: add it to allowed_caller_arns in variables.tf."
    }
  }
}

output "running_as" {
  value = data.aws_caller_identity.current.arn
}
