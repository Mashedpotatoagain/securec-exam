#!/bin/sh
# Install Docker Engine and the Compose plugin on Ubuntu or Debian from Docker's
# own package repository. This is the route docs/DEPLOYMENT.md (section 6, step
# 0) tells an operator to use; the commands are the ones in Docker's
# installation instructions (docs.docker.com/engine/install), put in one file so
# that the documented route and the tested route are the same.
#
#   sudo sh scripts/deploy/install-docker.sh              install
#   sudo sh scripts/deploy/install-docker.sh --add-user   also let the invoking user run docker
#
# What it changes on the host: the packages docker-ce, docker-ce-cli,
# containerd.io, docker-buildx-plugin and docker-compose-plugin; the files
# /etc/apt/keyrings/docker.asc and /etc/apt/sources.list.d/docker.list; the
# docker and containerd services, which it leaves enabled and running. With
# --add-user it adds the user who called sudo to the "docker" group.
#
# Membership of the "docker" group is equivalent to root on the host. Give it
# only to the account that operates the stack.
#
# It installs nothing when "docker compose version" already works.
#
# STATUS: run on Ubuntu 24.04 (amd64) during the deployment validation; see
# docs/DEPLOYMENT_VALIDATION.md. Not run on Debian.
set -eu

ADD_USER=0
case "${1:-}" in
  --add-user) ADD_USER=1 ;;
  "") ;;
  *) echo "usage: install-docker.sh [--add-user]" >&2; exit 64 ;;
esac

[ "$(id -u)" = "0" ] || { echo "install-docker: run this with sudo" >&2; exit 1; }
[ -r /etc/os-release ] || { echo "install-docker: /etc/os-release not found; this script is for Ubuntu and Debian" >&2; exit 1; }
# shellcheck disable=SC1091
. /etc/os-release
case "${ID}" in
  ubuntu) CODENAME="${UBUNTU_CODENAME:-${VERSION_CODENAME}}" ;;
  debian) CODENAME="${VERSION_CODENAME}" ;;
  *) echo "install-docker: ${ID} is not Ubuntu or Debian; follow docs.docker.com/engine/install for it" >&2; exit 1 ;;
esac

if docker compose version > /dev/null 2>&1; then
  echo "install-docker: already present: $(docker --version); Compose $(docker compose version --short)"
else
  export DEBIAN_FRONTEND=noninteractive
  apt-get update
  apt-get install -y ca-certificates curl
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL "https://download.docker.com/linux/${ID}/gpg" -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/${ID} ${CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  systemctl enable --now docker
fi

if [ "${ADD_USER}" = "1" ]; then
  user="${SUDO_USER:-}"
  if [ -n "${user}" ] && [ "${user}" != "root" ]; then
    usermod -aG docker "${user}"
    echo "install-docker: ${user} was added to the docker group; log out and in again for it to take effect"
  else
    echo "install-docker: --add-user needs sudo from an ordinary account; nobody was added" >&2
  fi
fi

docker --version
docker compose version
