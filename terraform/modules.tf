module "vpc" {
  source              = "./modules/trex-vpc"
  vpc_cidr            = var.vpc_cidr
  environment         = var.environment
  subnet_cidrs        = var.subnet_cidrs
  allowed_ssh_cidrs   = var.allowed_ssh_cidrs
  allowed_api_cidrs   = var.allowed_api_cidrs
}

module "trex" {
  source                  = "./modules/trex-instance"
  instance_type           = var.instance_type
  ami_id                  = var.ami_id
  key_pair_name           = var.key_pair_name
  instance_profile_name   = module.vpc.instance_profile_name
  security_group_id       = module.vpc.security_group_id
  private_subnet_ids      = module.vpc.private_subnet_ids
  environment             = var.environment
  instance_count          = var.instance_count
  trx_version             = var.trx_version
  hugepages               = var.hugepages
  nic_bindings            = var.nic_bindings
}