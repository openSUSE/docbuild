#!/bin/sh
#
# Build the docbuild image with rootless Podman (no sudo).
# Uses the same docker/Dockerfile as docker-build.sh.

set -eu

APP_UID=${APP_UID:-1000}
APP_GID=${APP_GID:-1000}
APP_HOME=${APP_HOME:-/home/app}

image=${1:-docbuild:leap160}
case $0 in
  */*) script_path=$0 ;;
  *)
    if [ -f "$0" ]; then
      script_path=$(pwd)/$0
    else
      script_path=$(command -v "$0")
    fi
    ;;
esac
script_dir=${script_path%/*}
script_dir=${script_dir:-/}
repo_root=$(CDPATH= cd -- "$script_dir/.." && pwd)

cd "$repo_root"

echo "Building image '$image' with APP_UID=${APP_UID}, APP_GID=${APP_GID}, APP_HOME=${APP_HOME}"

tty_args=""
if [ -t 0 ] && [ -t 1 ]; then
  tty_args="-it"
fi

podman build \
  -f docker/Dockerfile \
  --build-arg APP_UID="${APP_UID}" \
  --build-arg APP_GID="${APP_GID}" \
  --build-arg APP_HOME="${APP_HOME}" \
  -t "$image" \
  .

# shellcheck disable=SC2086
podman run --rm ${tty_args} --userns=keep-id:uid=1000,gid=1000 "$image" doctor
