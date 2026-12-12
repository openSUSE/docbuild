"""Exercise the live rsync terminal in a single-threaded PTY harness."""

import sys

import pexpect


def exercise_terminal(phase: str) -> None:
    """Drive the Click command and retain all PTY output in pytest's captured stderr."""
    driver = """import asyncio, click, os
from docbuild.utils.sync import rsync
@click.command()
def publish():
    result = asyncio.run(rsync("src", "host:/dest", on_progress=lambda n: print(f"{n}%", flush=True)))
    raise SystemExit(result.returncode)
try:
    publish()
finally:
    print("foreground restored", os.tcgetpgrp(0) == os.getpgrp(), flush=True)
"""
    child = pexpect.spawn(sys.executable, ["-c", driver], encoding="utf8", timeout=5)
    child.logfile_read = sys.stderr
    try:
        child.expect_exact("42%" if phase == "transfer" else "Password: ")
        if phase == "rejected":
            child.sendline("invalid")
        else:
            child.sendcontrol("c")
            child.expect_exact("Aborted!")
        child.expect_exact("foreground restored True")
        child.expect(pexpect.EOF)
        assert child.getecho()
    finally:
        child.close()
    assert child.exitstatus == (255 if phase == "rejected" else 1)


if __name__ == "__main__":
    exercise_terminal(sys.argv[1])
