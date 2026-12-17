resource "aws_vpc" "trex_vpc" {
  cidr_block           = var.vpc_cidr
  enable_dns_hostnames = true
  enable_dns_support   = true

  tags = {
    Name = "trex-${var.environment}-vpc"
  }
}

# Internet Gateway for public access
resource "aws_internet_gateway" "trex_igw" {
  vpc_id = aws_vpc.trex_vpc.id

  tags = {
    Name = "trex-${var.environment}-igw"
  }
}

# Public subnets (for management/bastion)
resource "aws_subnet" "public" {
  count                   = length(var.subnet_cidrs)
  vpc_id                  = aws_vpc.trex_vpc.id
  cidr_block              = var.subnet_cidrs[count.index]
  availability_zone       = data.aws_availability_zones.available.names[count.index]
  map_public_ip_on_launch = true

  tags = {
    Name = "trex-${var.environment}-public-${count.index}"
    Type = "public"
  }
}

# Private subnets (for TRex traffic)
resource "aws_subnet" "private" {
  count             = length(var.subnet_cidrs)
  vpc_id            = aws_vpc.trex_vpc.id
  cidr_block        = cidrsubnet(var.vpc_cidr, 8, count.index + 10)
  availability_zone = data.aws_availability_zones.available.names[count.index]

  tags = {
    Name = "trex-${var.environment}-private-${count.index}"
    Type = "private"
  }
}

# NAT Gateway for private subnet internet access
resource "aws_eip" "nat_eip" {
  count  = length(var.subnet_cidrs)
  domain = "vpc"

  tags = {
    Name = "trex-${var.environment}-nat-eip-${count.index}"
  }
}

resource "aws_nat_gateway" "nat_gw" {
  count         = length(var.subnet_cidrs)
  allocation_id = aws_eip.nat_eip[count.index].id
  subnet_id     = aws_subnet.public[count.index].id

  tags = {
    Name = "trex-${var.environment}-nat-${count.index}"
  }

  depends_on = [aws_internet_gateway.trex_igw]
}

# Route table for public subnets
resource "aws_route_table" "public_rt" {
  vpc_id = aws_vpc.trex_vpc.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.trex_igw.id
  }

  tags = {
    Name = "trex-${var.environment}-public-rt"
  }
}

resource "aws_route_table_association" "public_rta" {
  count          = length(var.subnet_cidrs)
  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public_rt.id
}

# Route table for private subnets
resource "aws_route_table" "private_rt" {
  count  = length(var.subnet_cidrs)
  vpc_id = aws_vpc.trex_vpc.id

  route {
    cidr_block     = "0.0.0.0/0"
    nat_gateway_id = aws_nat_gateway.nat_gw[count.index].id
  }

  tags = {
    Name = "trex-${var.environment}-private-rt-${count.index}"
  }
}

resource "aws_route_table_association" "private_rta" {
  count          = length(var.subnet_cidrs)
  subnet_id      = aws_subnet.private[count.index].id
  route_table_id = aws_route_table.private_rt[count.index].id
}

# Security group for TRex instances
resource "aws_security_group" "trex_sg" {
  name        = "trex-${var.environment}-sg"
  description = "Security group for TRex traffic generator instances"
  vpc_id      = aws_vpc.trex_vpc.id

  # SSH access
  dynamic "ingress" {
    for_each = var.allowed_ssh_cidrs
    content {
      from_port   = 22
      to_port     = 22
      protocol    = "tcp"
      cidr_blocks = [ingress.value]
    }
  }

  # TRex RPC API (port 4501)
  dynamic "ingress" {
    for_each = var.allowed_api_cidrs
    content {
      from_port   = 4501
      to_port     = 4501
      protocol    = "tcp"
      cidr_blocks = [ingress.value]
    }
  }

  # TRex PPS API (port 4500)
  dynamic "ingress" {
    for_each = var.allowed_api_cidrs
    content {
      from_port   = 4500
      to_port     = 4500
      protocol    = "tcp"
      cidr_blocks = [ingress.value]
    }
  }

  # Prometheus exporter (port 8000)
  dynamic "ingress" {
    for_each = var.allowed_api_cidrs
    content {
      from_port   = 8000
      to_port     = 8000
      protocol    = "tcp"
      cidr_blocks = [ingress.value]
    }
  }

  # ICMP
  ingress {
    from_port   = -1
    to_port     = -1
    protocol    = "icmp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  # All traffic within VPC
  ingress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = [var.vpc_cidr]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "trex-${var.environment}-sg"
  }
}

# IAM role for EC2 instances
resource "aws_iam_role" "trex_instance_role" {
  name = "trex-${var.environment}-instance-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = {
        Service = "ec2.amazonaws.com"
      }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.trex_instance_role.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "trex_instance_profile" {
  name = "trex-${var.environment}-instance-profile"
  role = aws_iam_role.trex_instance_role.name
}

data "aws_availability_zones" "available" {
  state = "available"
}