#!/bin/bash
#
# Runs docbuild inside a Docker container image while keeping host bind mounts
# writable and avoiding root-owned files on the host.

# use --network=host only for trusted containers.
ddocbuild() {
  local docker_cmd=${DOCKER_CMD:-docker}
  local app_home=${APP_HOME:-/home/app}
  local image=${DOCBUILD_IMAGE:-docbuild:leap160}
  local config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/docbuild"
  local cache_dir="${XDG_CACHE_HOME:-$HOME/.cache}/docbuild"
  local state_dir="${XDG_STATE_HOME:-$HOME/.local/state}/docbuild"

  # Create host directories as the current user so Docker does not create root-owned paths.
  mkdir -p "$config_dir" "$cache_dir" "$state_dir"

  local mounts=(
    --volume "${config_dir}:${app_home}/.config/docbuild:ro"
    --volume "${cache_dir}:${app_home}/.cache/docbuild"
    --volume "${state_dir}:${app_home}/.local/state/docbuild"
    --volume "$PWD:$PWD"
  )
  [[ -d /var/cache/docbuild ]] && mounts+=(--volume /var/cache/docbuild/:/var/cache/docbuild/)

  local user_args=()
  local runtime_uid
  if ${docker_cmd} info --format '{{.SecurityOptions}}' 2>/dev/null | grep -q 'name=rootless'; then
    # In rootless Docker, container root (0:0) maps to the caller's host UID/GID.
    runtime_uid=0
    user_args+=(--user "0:0")
  else
    # In rootful Docker, pass host UID/GID so bind-mounted outputs stay owned by the caller.
    runtime_uid=$(id -u)
    user_args+=(--user "${runtime_uid}:$(id -g)" --group-add 0)
    [[ -r /etc/passwd ]] && mounts+=(--volume /etc/passwd:/etc/passwd:ro)
    [[ -r /etc/group ]] && mounts+=(--volume /etc/group:/etc/group:ro)
  fi

  # --cpus needs cgroup CPU controller support, so it is opt-in.
  local opts=()
  [[ -n ${DDOCBUILD_CPUS:-} ]] && opts+=(--cpus="$DDOCBUILD_CPUS")

  local tty_args=()
  [[ -t 0 && -t 1 ]] && tty_args+=(-it)

  ${docker_cmd} run --rm "${tty_args[@]}" \
     --init \
     --network=host \
     "${opts[@]}" \
     "${user_args[@]}" \
     --tmpfs "/run/docbuild:rw,mode=0700,uid=${runtime_uid}" \
     "${mounts[@]}" \
     -w "$PWD" \
     "$image" "$@"
}

# ddocbuild "$@"
