variable "instance_type" {
  description = "EC2 instance type"
  type        = string
}

variable "ami_id" {
  description = "AMI ID"
  type        = string
}

variable "key_pair_name" {
  description = "EC2 key pair name"
  type        = string
}

variable "instance_profile_name" {
  description = "IAM instance profile name"
  type        = string
}

variable "security_group_id" {
  description = "Security group ID"
  type        = string
}

variable "private_subnet_ids" {
  description = "Private subnet IDs"
  type        = list(string)
}

variable "environment" {
  description = "Environment name"
  type        = string
}

variable "instance_count" {
  description = "Number of TRex instances"
  type        = number
  default     = 1
}

variable "trx_version" {
  description = "TRex version"
  type        = string
  default     = "v3.05"
}

variable "hugepages" {
  description = "Hugepages config"
  type        = string
  default     = "1G=8"
}

variable "nic_bindings" {
  description = "NIC PCI addresses"
  type        = list(string)
  default     = []
}

variable "user_data_template" {
  description = "User data template"
  type        = string
  default     = ""
}