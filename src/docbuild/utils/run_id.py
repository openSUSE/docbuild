"""Monotonic build run ID generation and directory provisioning."""

import logging
from pathlib import Path

from ..constants import DEFAULT_ENV_NAME, STATE_HOME

log = logging.getLogger(__name__)


def get_next_run_id(
    base_dir: Path | None = None,
    env_name: str = DEFAULT_ENV_NAME,
) -> tuple[int, Path]:
    """Allocate the next monotonic build run ID and provision its state directory.

    Build run directories follow the structure:
        ``~/.local/state/docbuild/<ENV_NAME>/<NUMBER>``

    The allocation is atomic: filesystem directory creation guarantees mutual exclusion
    and prevents duplicate run IDs across concurrent processes.

    :param base_dir: Base state directory (defaults to :data:`~docbuild.constants.STATE_HOME`).
    :param env_name: Environment name (defaults to :data:`~docbuild.constants.DEFAULT_ENV_NAME`).
    :return: A tuple of ``(allocated_run_id, allocated_run_dir)``.
    """
    root_base = base_dir or STATE_HOME
    target_env = env_name.strip() or DEFAULT_ENV_NAME
    env_dir = root_base / target_env
    env_dir.mkdir(parents=True, exist_ok=True)

    # 1. Determine the highest existing run number from directory entries
    max_num = 0
    try:
        for item in env_dir.iterdir():
            if item.is_dir() and item.name.isdigit():
                max_num = max(max_num, int(item.name))
    except OSError as err:
        log.warning("Could not list directories in %s: %s", env_dir, err)

    # 2. Check the .last_run_id marker file if present
    counter_file = env_dir / ".last_run_id"
    if counter_file.is_file():
        try:
            content = counter_file.read_text(encoding="utf-8").strip()
            if content.isdigit():
                max_num = max(max_num, int(content))
        except OSError:
            pass

    # 3. Atomically reserve the next available directory using mkdir(exist_ok=False)
    candidate = max_num + 1
    while True:
        run_dir = env_dir / str(candidate)
        try:
            run_dir.mkdir(parents=True, exist_ok=False)
            break
        except FileExistsError:
            candidate += 1

    # 4. Update the .last_run_id marker file atomically
    tmp_counter = env_dir / f".last_run_id.tmp.{candidate}"
    try:
        tmp_counter.write_text(str(candidate), encoding="utf-8")
        tmp_counter.replace(counter_file)
    except OSError as err:
        log.warning("Could not update last_run_id marker file in %s: %s", env_dir, err)

    log.debug("Allocated build run ID %d in %s", candidate, run_dir)
    return candidate, run_dir
