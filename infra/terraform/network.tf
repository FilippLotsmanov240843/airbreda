data "aws_vpc" "default" {
  default = true
}

data "http" "my_ip" {
  url = "https://checkip.amazonaws.com"
}

locals {
  my_ip_cidr = "${chomp(data.http.my_ip.response_body)}/32"
}

resource "aws_security_group" "vm" {
  name        = "airbreda-vm-sg"
  description = "AirBreda VM: SSH from owner IP"
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_vpc_security_group_ingress_rule" "vm_dashboard" {
  security_group_id = aws_security_group.vm.id
  description       = "Dashboard from anywhere"
  ip_protocol       = "tcp"
  from_port         = 8000
  to_port           = 8000
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_vpc_security_group_egress_rule" "vm_all_out" {
  security_group_id = aws_security_group.vm.id
  description       = "All outbound"
  ip_protocol       = "-1"
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_security_group" "db" {
  name        = "airbreda-db-sg"
  description = "AirBreda Postgres: from VM SG and owner IP"
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_vpc_security_group_ingress_rule" "db_from_vm" {
  security_group_id            = aws_security_group.db.id
  description                  = "Postgres from the VM"
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  referenced_security_group_id = aws_security_group.vm.id
}

resource "aws_vpc_security_group_ingress_rule" "db_from_me" {
  security_group_id = aws_security_group.db.id
  description       = "Postgres from my IP (local Compose, schema, psql)"
  ip_protocol       = "tcp"
  from_port         = 5432
  to_port           = 5432
  cidr_ipv4         = local.my_ip_cidr
}
