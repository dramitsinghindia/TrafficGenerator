variable "aws_region" {
  description = "AWS region for resources"
  type        = string
  default     = "us-east-1"
}

variable "environment" {
  description = "Environment name (dev, staging, prod)"
  type        = string
  default     = "dev"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "instance_type" {
  description = "EC2 instance type (must support DPDK/SR-IOV)"
  type        = string
  default     = "c5n.4xlarge"
}

variable "ami_id" {
  description = "AMI ID with TRex pre-installed (Rocky Linux 9 / Ubuntu 22.04)"
  type        = string
  default     = ""
}

variable "key_pair_name" {
  description = "EC2 key pair name for SSH access"
  type        = string
}

variable "trx_version" {
  description = "TRex version to install"
  type        = string
  default     = "v3.05"
}

variable "hugepages" {
  description = "Hugepages configuration (e.g., 1G=8)"
  type        = string
  default     = "1G=8"
}

variable "nic_bindings" {
  description = "PCI addresses of NICs to bind to DPDK"
  type        = list(string)
  default     = []
}

variable "subnet_cidrs" {
  description = "CIDR blocks for subnets"
  type        = list(string)
  default     = ["10.0.1.0/24", "10.0.2.0/24"]
}

variable "allowed_ssh_cidrs" {
  description = "CIDR blocks allowed for SSH access"
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "allowed_api_cidrs" {
  description = "CIDR blocks allowed for TRex API access (port 4501)"
  type        = list(string)
  default     = ["10.0.0.0/8"]
}