# Example: Development Environment
aws_region         = "us-east-1"
environment        = "dev"
instance_type      = "c5n.2xlarge"
ami_id             = "ami-0abc123def456"  # Replace with actual AMI ID
key_pair_name      = "my-keypair"
instance_count     = 1
trx_version        = "v3.05"
hugepages          = "1G=4"
nic_bindings       = []

# VPC config
vpc_cidr           = "10.10.0.0/16"
subnet_cidrs       = ["10.10.1.0/24", "10.10.2.0/24"]
allowed_ssh_cidrs  = ["0.0.0.0/0"]
allowed_api_cidrs  = ["10.10.0.0/16"]