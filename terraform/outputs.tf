output "vpc_id" {
  description = "VPC ID"
  value       = module.vpc.vpc_id
}

output "private_subnet_ids" {
  description = "Private subnet IDs"
  value       = module.vpc.private_subnet_ids
}

output "public_subnet_ids" {
  description = "Public subnet IDs"
  value       = module.vpc.public_subnet_ids
}

output "trex_instance_ids" {
  description = "TRex instance IDs"
  value       = module.trex.instances
}

output "trex_private_ips" {
  description = "TRex instance private IPs"
  value       = module.trex.private_ips
}

output "trex_public_ips" {
  description = "TRex instance public IPs (if assigned)"
  value       = module.trex.public_ips
}

output "ssh_command" {
  description = "SSH command to connect to first TRex instance"
  value       = "ssh -i ${var.key_pair_name}.pem ec2-user@${module.trex.public_ips[0]}"
}

output "trex_api_endpoints" {
  description = "TRex API endpoints (RPC port 4501)"
  value       = [for ip in module.trex.private_ips : "http://${ip}:4501"]
}