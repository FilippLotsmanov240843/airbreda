# IAM identities for AirBreda.
#
#   airbreda-ec2-role  (+ instance profile)  -> the Day 3 VM. No keys: AWS hands it temporary credentials.
#   airbreda-dev       (IAM user)            -> your laptop (local Compose, replay, training).
#   airbreda-collector (IAM user)            -> the Jetson: list + upload under raw/ only.
#
# Access KEYS for the two users are NOT created here: Terraform would store the secret key in
# plain text in terraform.tfstate. They are created with the AWS CLI and piped into Doppler.

# ---------- Bucket read/write policy (VM role + dev user) ----------
# ListBucket must be granted on the bucket ARN itself (not bucket/*), otherwise listing fails
# (known pitfall in the brief). No DeleteObject on purpose.
data "aws_iam_policy_document" "bucket_rw" {
  statement {
    sid       = "ListTheBucket"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.raw.arn]
  }
  statement {
    sid       = "ReadWriteObjects"
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${aws_s3_bucket.raw.arn}/*"]
  }
}

resource "aws_iam_policy" "bucket_rw" {
  name        = "airbreda-bucket-rw"
  description = "List, read and write objects in the AirBreda raw bucket. No delete."
  policy      = data.aws_iam_policy_document.bucket_rw.json
}

# ---------- VM role + instance profile ----------
data "aws_iam_policy_document" "ec2_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "ec2" {
  name               = "airbreda-ec2-role"
  description        = "AirBreda VM: bucket access via instance profile, no stored keys"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json
}

resource "aws_iam_role_policy_attachment" "ec2_bucket_rw" {
  role       = aws_iam_role.ec2.name
  policy_arn = aws_iam_policy.bucket_rw.arn
}

resource "aws_iam_instance_profile" "ec2" {
  name = "airbreda-ec2-profile"
  role = aws_iam_role.ec2.name
}

# ---------- Laptop user ----------
resource "aws_iam_user" "dev" {
  name = "airbreda-dev"
  # Lets `terraform destroy` remove the user even though its access key was made outside Terraform.
  force_destroy = true
}

resource "aws_iam_user_policy_attachment" "dev_bucket_rw" {
  user       = aws_iam_user.dev.name
  policy_arn = aws_iam_policy.bucket_rw.arn
}

# ---------- Jetson user: upload-only under raw/ ----------
# Separate identity = separate trust boundary. A leaked Jetson key cannot read data, write
# outside raw/, reach the database, or delete anything. (It CAN overwrite objects under raw/.)
data "aws_iam_policy_document" "collector" {
  statement {
    sid       = "ListOnlyRawPrefix"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.raw.arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["raw/", "raw/*"]
    }
  }
  statement {
    sid       = "UploadRawOnly"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.raw.arn}/raw/*"]
  }
}

resource "aws_iam_user" "collector" {
  name          = "airbreda-collector"
  force_destroy = true
}

resource "aws_iam_user_policy" "collector" {
  name   = "raw-upload-only"
  user   = aws_iam_user.collector.name
  policy = data.aws_iam_policy_document.collector.json
}

output "ec2_instance_profile" {
  value = aws_iam_instance_profile.ec2.name
}

output "iam_users" {
  value = [aws_iam_user.dev.name, aws_iam_user.collector.name]
}
