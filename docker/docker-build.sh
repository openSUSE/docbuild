#!/bin/sh

set -eu

LOCAL_UID=$(id -u)
LOCAL_GID=$(id -g)
APP_UID=${APP_UID:-1000}
APP_GID=${APP_GID:-1000}
APP_HOME=${APP_HOME:-/home/app}
DOCKER_CMD=${DOCKER_CMD:-docker}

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

echo "Building image '$image' (default container user ${APP_UID}:${APP_GID}, caller ${LOCAL_UID}:${LOCAL_GID}, APP_HOME=${APP_HOME})"

tty_args=""
if [ -t 0 ] && [ -t 1 ]; then
  tty_args="-it"
fi

export DOCKER_BUILDKIT=1

# shellcheck disable=SC2086
${DOCKER_CMD} build \
  -f docker/Dockerfile \
  --build-arg APP_UID="${APP_UID}" \
  --build-arg APP_GID="${APP_GID}" \
  --build-arg APP_HOME="${APP_HOME}" \
  -t "$image" \
  .

# shellcheck disable=SC2086
${DOCKER_CMD} run --rm ${tty_args} "$image" doctor
