"""Unit tests for monotonic build run ID generation."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading

from docbuild.constants import DEFAULT_ENV_NAME
from docbuild.utils.run_id import get_next_run_id


def test_get_next_run_id_initial_defaults_to_default_env(tmp_path: Path) -> None:
    """Verify first allocation defaults to default-env and creates directory 1."""
    run_id, run_dir = get_next_run_id(tmp_path)
    assert run_id == 1
    assert run_dir == tmp_path / DEFAULT_ENV_NAME / "1"
    assert run_dir.is_dir()

    counter_file = tmp_path / DEFAULT_ENV_NAME / ".last_run_id"
    assert counter_file.is_file()
    assert counter_file.read_text(encoding="utf-8").strip() == "1"


def test_get_next_run_id_sequential(tmp_path: Path) -> None:
    """Verify sequential calls produce strictly monotonic IDs."""
    id1, dir1 = get_next_run_id(tmp_path, "staging-env")
    id2, dir2 = get_next_run_id(tmp_path, "staging-env")
    id3, dir3 = get_next_run_id(tmp_path, "staging-env")

    assert (id1, id2, id3) == (1, 2, 3)
    assert dir1.is_dir() and dir2.is_dir() and dir3.is_dir()


def test_get_next_run_id_environment_isolation(tmp_path: Path) -> None:
    """Verify different environment names maintain separate counters."""
    prod_id, prod_dir = get_next_run_id(tmp_path, "docserv-prod")
    dev_id, dev_dir = get_next_run_id(tmp_path, "default-env")

    assert prod_id == 1
    assert dev_id == 1
    assert prod_dir == tmp_path / "docserv-prod" / "1"
    assert dev_dir == tmp_path / "default-env" / "1"


def test_get_next_run_id_recovers_without_counter_file(tmp_path: Path) -> None:
    """Verify recovery when .last_run_id is deleted but numbered directories exist."""
    env_dir = tmp_path / "default-env"
    (env_dir / "1").mkdir(parents=True)
    (env_dir / "2").mkdir(parents=True)
    (env_dir / "7").mkdir(parents=True)

    next_id, next_dir = get_next_run_id(tmp_path, "default-env")
    assert next_id == 8
    assert next_dir == env_dir / "8"
    assert next_dir.is_dir()


def test_get_next_run_id_skips_existing_directory(tmp_path: Path) -> None:
    """Verify candidate increments when a directory already exists."""
    env_dir = tmp_path / "default-env"
    env_dir.mkdir(parents=True)
    (env_dir / ".last_run_id").write_text("2", encoding="utf-8")
    (env_dir / "3").mkdir(parents=True)

    next_id, next_dir = get_next_run_id(tmp_path, "default-env")
    assert next_id == 4
    assert next_dir == env_dir / "4"
    assert next_dir.is_dir()


def test_get_next_run_id_concurrent_allocations(tmp_path: Path) -> None:
    """Verify simultaneous calls allocate strictly unique IDs and directories."""
    workers = 20
    barrier = threading.Barrier(workers)

    def allocate(_: int) -> tuple[int, Path]:
        barrier.wait(timeout=5)
        return get_next_run_id(tmp_path, "default-env")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(allocate, range(workers)))

    ids = [run_id for run_id, _ in results]
    dirs = [run_dir for _, run_dir in results]

    assert sorted(ids) == list(range(1, workers + 1))
    assert len(set(dirs)) == workers
    assert all(d.is_dir() for d in dirs)
