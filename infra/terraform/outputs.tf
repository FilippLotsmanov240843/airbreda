output "bucket_name" {
  value = aws_s3_bucket.raw.bucket
}

output "bucket_arn" {
  value = aws_s3_bucket.raw.arn
}

output "region" {
  value = var.region
}

output "db_host" {
  value = aws_db_instance.main.address
}

output "security_groups" {
  value = {
    vm = aws_security_group.vm.id
    db = aws_security_group.db.id
  }
}

output "db_tunnel_command" {
  value = "aws ssm start-session --target ${aws_instance.vm.id} --document-name AWS-StartPortForwardingSessionToRemoteHost --parameters \"host=${aws_db_instance.main.address},portNumber=5432,localPortNumber=5432\" --profile airbreda --region ${var.region}"
}
