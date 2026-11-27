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

data "aws_iam_policy_document" "ssm_session" {
  statement {
    sid       = "RegisterWithSsm"
    actions   = ["ssm:UpdateInstanceInformation"]
    resources = ["*"]
  }
  statement {
    sid = "SessionManagerChannels"
    actions = [
      "ssmmessages:CreateControlChannel",
      "ssmmessages:CreateDataChannel",
      "ssmmessages:OpenControlChannel",
      "ssmmessages:OpenDataChannel",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "ec2_ssm_session" {
  name   = "ssm-session-only"
  role   = aws_iam_role.ec2.id
  policy = data.aws_iam_policy_document.ssm_session.json
}

resource "aws_iam_instance_profile" "ec2" {
  name = "airbreda-ec2-profile"
  role = aws_iam_role.ec2.name
}

resource "aws_iam_user" "dev" {
  name          = "airbreda-dev"
  force_destroy = true
}

resource "aws_iam_user_policy_attachment" "dev_bucket_rw" {
  user       = aws_iam_user.dev.name
  policy_arn = aws_iam_policy.bucket_rw.arn
}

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
