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

output "my_ip" {
  value = local.my_ip_cidr
}
