# Example: Production Environment
aws_region         = "us-east-1"
environment        = "prod"
instance_type      = "c5n.4xlarge"
ami_id             = "ami-0abc123def456"  # Replace with actual AMI ID
key_pair_name      = "prod-keypair"
instance_count     = 3
trx_version        = "v3.05"
hugepages          = "1G=8"
nic_bindings       = []

# VPC config
vpc_cidr           = "10.20.0.0/16"
subnet_cidrs       = ["10.20.1.0/24", "10.20.2.0/24", "10.20.3.0/24"]
allowed_ssh_cidrs  = ["10.0.0.0/8", "172.16.0.0/12"]
allowed_api_cidrs  = ["10.20.0.0/16"]