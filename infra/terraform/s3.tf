# Raw-data bucket.
#   raw/...                        verbatim Jetson capture
#   ndw/YYYY-MM-DD/HH-site.csv     course layout, rebuilt from raw/
#
# The bucket was created by hand with the AWS CLI before we switched to Terraform.
# These import blocks adopt it into Terraform state instead of creating a new one.
# After the first successful `terraform apply` they do nothing and can stay or be removed.
import {
  to = aws_s3_bucket.raw
  id = var.bucket_name
}

import {
  to = aws_s3_bucket_public_access_block.raw
  id = var.bucket_name
}

resource "aws_s3_bucket" "raw" {
  bucket = var.bucket_name

  # Guard against an accidental `terraform destroy` while it holds collected data.
  # Remove this line (and empty the bucket) for the final teardown after Day 5.
  lifecycle {
    prevent_destroy = true
  }
}

# Nothing in the bucket can ever be made public.
resource "aws_s3_bucket_public_access_block" "raw" {
  bucket = aws_s3_bucket.raw.id

  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = true
  restrict_public_buckets = true
}

# Encryption in transit: refuse any request that is not HTTPS, or that uses TLS older than 1.2.
# These are Deny-only statements, so they never make the bucket public and don't conflict with
# the public access block. They apply to every identity, including airbreda-admin.
data "aws_iam_policy_document" "raw_bucket" {
  statement {
    sid     = "DenyInsecureTransport"
    effect  = "Deny"
    actions = ["s3:*"]
    resources = [
      aws_s3_bucket.raw.arn,
      "${aws_s3_bucket.raw.arn}/*",
    ]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }

  statement {
    sid     = "DenyOldTls"
    effect  = "Deny"
    actions = ["s3:*"]
    resources = [
      aws_s3_bucket.raw.arn,
      "${aws_s3_bucket.raw.arn}/*",
    ]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "NumericLessThan"
      variable = "s3:TlsVersion"
      values   = ["1.2"]
    }
  }
}

resource "aws_s3_bucket_policy" "raw" {
  bucket = aws_s3_bucket.raw.id
  policy = data.aws_iam_policy_document.raw_bucket.json

  # Apply after the public access block so the two settings never race.
  depends_on = [aws_s3_bucket_public_access_block.raw]
}
