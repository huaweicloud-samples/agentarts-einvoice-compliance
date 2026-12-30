terraform {
  required_version = ">= 1.5.0"
  required_providers {
    huaweicloud = {
      source  = "huaweicloud/huaweicloud"
      version = ">= 1.65.0"
    }
    random = {
      source  = "hashicorp/random"
      version = ">= 3.5.0"
    }
  }
}

provider "huaweicloud" {
  region = var.region
}

data "huaweicloud_rds_flavors" "postgres" {
  db_type       = "PostgreSQL"
  db_version    = "15"
  instance_mode = "single"
}

locals {
  rds_azs = [
    for f in data.huaweicloud_rds_flavors.postgres.flavors :
    f.availability_zones if f.name == var.rds_flavor
  ]
  rds_az = sort(local.rds_azs[0])[0]
}

resource "random_id" "suffix" {
  byte_length = 3
}

# 1. Networking (VPC / Subnet / Security Group)
resource "huaweicloud_vpc" "main" {
  name = "${var.project_prefix}-vpc"
  cidr = "10.20.0.0/16"
}

resource "huaweicloud_vpc_subnet" "main" {
  name       = "${var.project_prefix}-subnet"
  cidr       = "10.20.1.0/24"
  gateway_ip = "10.20.1.1"
  vpc_id     = huaweicloud_vpc.main.id
}

resource "huaweicloud_networking_secgroup" "main" {
  name = "${var.project_prefix}-sg"
}

resource "huaweicloud_networking_secgroup_rule" "allow_mock_tax" {
  security_group_id = huaweicloud_networking_secgroup.main.id
  direction         = "ingress"
  ethertype         = "IPv4"
  protocol          = "tcp"
  port_range_min    = 8005
  port_range_max    = 8005
  remote_ip_prefix  = "0.0.0.0/0"
}

resource "huaweicloud_networking_secgroup_rule" "allow_http" {
  security_group_id = huaweicloud_networking_secgroup.main.id
  direction         = "ingress"
  ethertype         = "IPv4"
  protocol          = "tcp"
  port_range_min    = 80
  port_range_max    = 80
  remote_ip_prefix  = "0.0.0.0/0"
}

resource "huaweicloud_networking_secgroup_rule" "allow_https" {
  security_group_id = huaweicloud_networking_secgroup.main.id
  direction         = "ingress"
  ethertype         = "IPv4"
  protocol          = "tcp"
  port_range_min    = 443
  port_range_max    = 443
  remote_ip_prefix  = "0.0.0.0/0"
}

resource "huaweicloud_networking_secgroup_rule" "allow_pg_vpc" {
  security_group_id = huaweicloud_networking_secgroup.main.id
  direction         = "ingress"
  ethertype         = "IPv4"
  protocol          = "tcp"
  port_range_min    = 5432
  port_range_max    = 5432
  remote_ip_prefix  = "10.20.0.0/16"
}

# 2. OBS Bucket (invoice originals & compliance reports)
resource "huaweicloud_obs_bucket" "einvoice" {
  bucket = "${var.project_prefix}-${var.region}-${random_id.suffix.hex}"
  acl    = "private"
}

# 3. Pay-per-use ECS for Mock Tax Service (:8005)
data "huaweicloud_images_image" "ubuntu" {
  name        = var.ecs_image_name
  most_recent = true
}

resource "huaweicloud_vpc_eip" "mock_tax" {
  publicip {
    type = "5_bgp"
  }
  bandwidth {
    name        = "${var.project_prefix}-tax-bw"
    size        = 5
    share_type  = "PER"
    charge_mode = "traffic"
  }
}

locals {
  mock_tax_user_data = templatefile("${path.module}/cloud-init-tax.sh", {
    mock_tax_source_b64 = var.mock_tax_source_b64
    mock_tax_public_ip  = huaweicloud_vpc_eip.mock_tax.address
  })
}

# Rendered cloud-init changes only take effect on a fresh ECS instance. Keep a
# dedicated trigger so changing the bootstrap script recreates the instance.
resource "terraform_data" "mock_tax_cloud_init" {
  input = local.mock_tax_user_data
}

resource "huaweicloud_compute_instance" "mock_tax_service" {
  name               = "${var.project_prefix}-mock-tax"
  image_id           = data.huaweicloud_images_image.ubuntu.id
  flavor_id          = var.ecs_flavor_id
  charging_mode      = "postPaid"
  security_group_ids = [huaweicloud_networking_secgroup.main.id]

  network {
    uuid = huaweicloud_vpc_subnet.main.id
  }

  user_data = terraform_data.mock_tax_cloud_init.output

  lifecycle {
    replace_triggered_by = [terraform_data.mock_tax_cloud_init]
  }
}

resource "huaweicloud_compute_eip_associate" "mock_tax" {
  public_ip   = huaweicloud_vpc_eip.mock_tax.address
  instance_id = huaweicloud_compute_instance.mock_tax_service.id
}

# 5. NAT gateway for AgentArts Runtime VPC egress (model API / Mock Tax)
resource "huaweicloud_vpc_eip" "nat" {
  publicip {
    type = "5_bgp"
  }
  bandwidth {
    name        = "${var.project_prefix}-nat-bw"
    size        = 5
    share_type  = "PER"
    charge_mode = "traffic"
  }
}

resource "huaweicloud_nat_gateway" "main" {
  name      = "${var.project_prefix}-nat"
  spec      = "1"
  vpc_id    = huaweicloud_vpc.main.id
  subnet_id = huaweicloud_vpc_subnet.main.id
}

resource "huaweicloud_nat_snat_rule" "main" {
  nat_gateway_id = huaweicloud_nat_gateway.main.id
  floating_ip_id = huaweicloud_vpc_eip.nat.id
  subnet_id      = huaweicloud_vpc_subnet.main.id
}

# Huawei Cloud automatically adds the default route (0.0.0.0/0 -> NAT gateway) to
# the VPC's default route table as part of NAT gateway provisioning. Declaring an
# explicit huaweicloud_vpc_route for the same destination therefore fails with
# VPC.2812 "The destination of route to add is exist already". Instead we only
# check the existing route table (skip creating the route when it is already
# present) and assert that egress routing is actually in place.
data "huaweicloud_vpc_route_table" "default" {
  vpc_id = huaweicloud_vpc.main.id

  depends_on = [huaweicloud_nat_gateway.main]
}

locals {
  nat_default_routes = [
    for r in data.huaweicloud_vpc_route_table.default.route : r
    if r.destination == "0.0.0.0/0"
  ]
}

resource "terraform_data" "nat_route_check" {
  input = huaweicloud_nat_gateway.main.id

  lifecycle {
    precondition {
      condition     = length(local.nat_default_routes) > 0
      error_message = "Default route 0.0.0.0/0 for the NAT gateway was not found; VPC egress may be broken."
    }
  }
}

# 4. Pay-per-use RDS PostgreSQL (enabled by default: enable_rds = true)
resource "huaweicloud_rds_instance" "postgres" {
  count             = var.enable_rds ? 1 : 0
  name              = "${var.project_prefix}-pg"
  flavor            = var.rds_flavor
  vpc_id            = huaweicloud_vpc.main.id
  subnet_id         = huaweicloud_vpc_subnet.main.id
  security_group_id = huaweicloud_networking_secgroup.main.id
  availability_zone = [local.rds_az]
  charging_mode     = "postPaid"

  db {
    type     = "PostgreSQL"
    version  = "15"
    password = var.rds_password
    port     = 5432
  }

  volume {
    type = "CLOUDSSD"
    size = var.rds_storage_gb
  }
}
