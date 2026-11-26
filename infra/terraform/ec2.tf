data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

resource "aws_key_pair" "vm" {
  key_name   = "airbreda-vm"
  public_key = file(pathexpand(var.ssh_public_key_path))
}

resource "aws_instance" "vm" {
  ami                    = data.aws_ssm_parameter.al2023.insecure_value
  instance_type          = var.vm_instance_type
  key_name               = aws_key_pair.vm.key_name
  iam_instance_profile   = aws_iam_instance_profile.ec2.name
  vpc_security_group_ids = [aws_security_group.vm.id]
  user_data              = file("${path.module}/cloud-init.yaml")

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 2
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 20
    encrypted   = true
  }

  tags = {
    Name = "airbreda-vm"
  }

  lifecycle {
    ignore_changes = [ami, user_data]
  }
}

resource "aws_eip" "vm" {
  domain   = "vpc"
  instance = aws_instance.vm.id

  tags = {
    Name = "airbreda-vm"
  }
}

output "vm_public_ip" {
  value = aws_eip.vm.public_ip
}

output "vm_instance_id" {
  value = aws_instance.vm.id
}
