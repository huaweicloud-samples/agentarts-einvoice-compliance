variable "region" {
  description = "Huawei Cloud region (default: cn-southwest-2)"
  type        = string
  default     = "cn-southwest-2"
}

variable "project_prefix" {
  description = "Resource name prefix"
  type        = string
  default     = "sac-demo-einvoice"
}

variable "ecs_flavor_id" {
  description = "Pay-per-use ECS flavor for Mock Tax Service"
  type        = string
  default     = "s6.medium.2"
}

variable "ecs_image_name" {
  description = "Base OS image name for Mock Tax ECS"
  type        = string
  default     = "Ubuntu 22.04 server 64bit"
}

variable "enable_rds" {
  description = "Provision pay-per-use RDS PostgreSQL instance (default: true)"
  type        = bool
  default     = true
}

variable "rds_flavor" {
  description = "RDS PostgreSQL flavor code"
  type        = string
  default     = "rds.pg.n1.large.2"
}

variable "rds_password" {
  description = "RDS PostgreSQL root password"
  type        = string
  sensitive   = true
  default     = "ChangeMe_Einvoice2026!"
}

variable "rds_storage_gb" {
  description = "RDS PostgreSQL storage size in GB"
  type        = number
  default     = 40
}

variable "mock_tax_source_b64" {
  description = "Base64-encoded mock-tax/main.py injected into ECS via cloud-init"
  type        = string
  default     = ""
}
