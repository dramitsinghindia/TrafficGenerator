# Cloud-init user data for TRex installation and configuration
locals {
  user_data = <<-EOF
    #cloud-config
    package_update: true
    package_upgrade: true
    packages:
      - pciutils
      - dmidecode
      - numactl
      - ethtool
      - iproute2
      - kmod
      - grubby
      - tar
      - gzip
      - curl
      - findutils
      - python3
      - python3-pip
      - gcc
      - gcc-c++
      - make
      - zlib-devel
      - libelf-devel
      - rdma-core
      - libibverbs
      - libibverbs-devel
      - driverctl
      - lshw
      - amazon-ssm-agent

    runcmd:
      # Install TRex
      - cd /opt
      - curl -sSL "https://trex-tgn.cisco.com/trex/release/${var.trx_version}.tar.gz" -o trex.tar.gz
      - mkdir -p trex
      - tar -xzf trex.tar.gz -C trex --strip-components=1
      - ln -sfn /opt/trex /opt/trex/current

      # Configure hugepages
      - echo "vm.nr_hugepages = ${var.hugepages}" >> /etc/sysctl.d/99-trex.conf
      - sysctl -p /etc/sysctl.d/99-trex.conf

      # Mount hugepages
      - mkdir -p /mnt/huge
      - echo "nodev /mnt/huge hugetlbfs defaults 0 0" >> /etc/fstab
      - mount -a

      # Bind NICs to vfio-pci
      ${join("\n      - ", formatlist("driverctl set-override %s vfio-pci", var.nic_bindings))}

      # Start TRex server
      - nohup /opt/trex/current/t-rex-64 -i --prefix /opt/trex/current > /var/log/trex.log 2>&1 &

    write_files:
      - path: /etc/systemd/system/trex.service
        content: |
          [Unit]
          Description=TRex Traffic Generator
          After=network.target
          
          [Service]
          Type=simple
          ExecStart=/opt/trex/current/t-rex-64 -i --prefix /opt/trex/current
          Restart=on-failure
          RestartSec=10
          User=root
          
          [Install]
          WantedBy=multi-user.target

    # Enable and start TRex service
    - systemctl daemon-reload
    - systemctl enable trex
    - systemctl start trex
  EOF
}

resource "aws_instance" "trex" {
  count                  = var.instance_count
  ami                    = var.ami_id
  instance_type          = var.instance_type
  key_name               = var.key_pair_name
  iam_instance_profile   = var.instance_profile_name
  security_group_ids     = [var.security_group_id]
  subnet_id              = var.private_subnet_ids[count.index % length(var.private_subnet_ids)]
  user_data              = var.user_data_template != "" ? var.user_data_template : local.user_data

  root_block_device {
    volume_size = 50
    volume_type = "gp3"
    encrypted   = true
  }

  tags = {
    Name        = "trex-${var.environment}-${count.index + 1}"
    Environment = var.environment
    Role        = "trex-server"
  }
}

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