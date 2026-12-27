#!/bin/bash
# Google Cloud — preparação da VM (Ubuntu 24.04, e2-micro). Cole em "Advanced options > Management >
# Automation > Startup script" ao criar a instância. Roda como root a cada inicialização; cada passo só age
# se ainda não foi feito. NÃO coloque segredos aqui: senhas e credenciais são digitadas depois, no terminal,
# pelo script deploy/gcp/configurar.sh.
set -u
export DEBIAN_FRONTEND=noninteractive
if [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
if ! command -v docker >/dev/null; then
  apt-get update
  apt-get install -y ca-certificates curl git ufw unattended-upgrades
  install -m 0755 -d /etc/apt/keyrings /etc/docker
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" > /etc/apt/sources.list.d/docker.list
  echo '{"log-driver": "json-file", "log-opts": {"max-size": "5m", "max-file": "3"}}' > /etc/docker/daemon.json
  apt-get update
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
  systemctl enable --now docker
fi
command -v tailscale >/dev/null || curl -fsSL https://tailscale.com/install.sh | sh
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' > /etc/apt/apt.conf.d/20auto-upgrades
timedatectl set-timezone America/Sao_Paulo
touch /var/lib/healthmon-vm-pronta
