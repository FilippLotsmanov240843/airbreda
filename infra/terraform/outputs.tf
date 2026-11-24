output "bucket_name" {
  value = aws_s3_bucket.raw.bucket
}

output "bucket_arn" {
  value = aws_s3_bucket.raw.arn
}

output "region" {
  value = var.region
}
