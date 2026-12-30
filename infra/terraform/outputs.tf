output "region" {
  value = var.region
}

output "vpc_id" {
  value = huaweicloud_vpc.main.id
}

output "subnet_id" {
  value = huaweicloud_vpc_subnet.main.id
}

output "security_group_id" {
  value = huaweicloud_networking_secgroup.main.id
}

output "obs_bucket_name" {
  value = huaweicloud_obs_bucket.einvoice.bucket
}

output "obs_endpoint" {
  value = "https://obs.${var.region}.myhuaweicloud.com"
}

output "mock_tax_public_ip" {
  value = huaweicloud_vpc_eip.mock_tax.address
}

output "mock_tax_public_url" {
  value = "https://${huaweicloud_vpc_eip.mock_tax.address}"
}

output "rds_host" {
  value = var.enable_rds ? huaweicloud_rds_instance.postgres[0].private_ips[0] : ""
}

output "rds_instance_id" {
  value = var.enable_rds ? huaweicloud_rds_instance.postgres[0].id : ""
}

output "rds_port" {
  value = var.enable_rds ? 5432 : 0
}

output "nat_gateway_id" {
  value = huaweicloud_nat_gateway.main.id
}

output "nat_public_ip" {
  value = huaweicloud_vpc_eip.nat.address
}
