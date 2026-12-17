output "vpc_id" {
  description = "VPC ID"
  value       = aws_vpc.trex_vpc.id
}

output "private_subnet_ids" {
  description = "Private subnet IDs"
  value       = aws_subnet.private[*].id
}

output "public_subnet_ids" {
  description = "Public subnet IDs"
  value       = aws_subnet.public[*].id
}

output "security_group_id" {
  description = "TRex security group ID"
  value       = aws_security_group.trex_sg.id
}

output "instance_profile_name" {
  description = "IAM instance profile name"
  value       = aws_iam_instance_profile.trex_instance_profile.name
}