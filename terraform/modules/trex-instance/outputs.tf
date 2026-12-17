output "instances" {
  description = "TRex instance IDs"
  value       = aws_instance.trex[*].id
}

output "private_ips" {
  description = "TRex instance private IPs"
  value       = aws_instance.trex[*].private_ip
}

output "public_ips" {
  description = "TRex instance public IPs"
  value       = aws_instance.trex[*].public_ip
}