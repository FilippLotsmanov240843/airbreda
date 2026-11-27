resource "aws_db_instance" "main" {
  identifier     = "airbreda-db"
  engine         = "postgres"
  engine_version = "16"
  instance_class = var.db_instance_class

  allocated_storage = 20
  storage_type      = "gp2"
  storage_encrypted = true

  db_name             = "airbreda"
  username            = "airbreda"
  password_wo         = var.db_password
  password_wo_version = var.db_password_version

  vpc_security_group_ids = [aws_security_group.db.id]
  publicly_accessible    = false
  multi_az               = false

  backup_retention_period = 1

  skip_final_snapshot = true
  deletion_protection = false
  apply_immediately   = true
}
