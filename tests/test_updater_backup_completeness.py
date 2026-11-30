"""The updaters' backups must hold the whole database, write-ahead log included.

Every ``update-*`` script backed up only ``data/gitinthevan.db``. The database
runs in WAL mode and the updater force-kills the server first, so the ``-wal``
file still held every page committed since the last checkpoint. Found in the
0.53.0 live-upgrade test: the updater's backup carried 76 migrations against
79 in the database, and passed ``integrity_check`` -- a valid database missing
recent data.

Each test here runs the script's REAL backup step, cut out of the shipped
file, against a database whose newest rows exist only in the WAL.
"""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = {
    "windows": ROOT / "scripts" / "update-windows.bat",
    "linux": ROOT / "scripts" / "update-linux.sh",
    "macos": ROOT / "scripts" / "update-macos.sh",
}
POSIX = ("linux", "macos")

# The one command all three updaters must run, byte for byte.
BACKUP_SNIPPET = (
    "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); "
    "s.backup(d); d.close(); s.close()"
)

OLD_ROWS = 12   # checkpointed into the main file
NEW_ROWS = 28   # committed to the WAL only, as a force-killed server leaves them
ALL_ROWS = OLD_ROWS + NEW_ROWS


# ---------------------------------------------------------------------------
# The scenario: a database whose newest rows live only in the write-ahead log
# ---------------------------------------------------------------------------


@pytest.fixture
def install(tmp_path):
    """A GitInTheVan install root whose database has an un-checkpointed WAL.

    A connection stays open for the whole test, as a running server's would:
    closing the last connection checkpoints the WAL and deletes it, which is
    the state a *clean* shutdown leaves, not the one after a force-kill.
    """
    data = tmp_path / "data"
    data.mkdir()
    db = data / "gitinthevan.db"
    server = sqlite3.connect(db)
    server.execute("PRAGMA journal_mode=WAL")
    server.execute("CREATE TABLE probe (n INTEGER)")
    server.executemany("INSERT INTO probe VALUES (?)", [(i,) for i in range(OLD_ROWS)])
    server.commit()
    server.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    server.execute("PRAGMA wal_autocheckpoint=0")
    server.executemany("INSERT INTO probe VALUES (?)", [(i,) for i in range(OLD_ROWS, ALL_ROWS)])
    server.commit()
    yield SimpleNamespace(root=tmp_path, data=data, db=db, server=server)
    server.close()


def counts(path: Path) -> dict[str, int]:
    con = sqlite3.connect(str(path))
    try:
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return {t: con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
    finally:
        con.close()


def newest_backup(data: Path) -> Path:
    backups = sorted(p for p in data.glob("gitinthevan_backup_*.db"))
    assert backups, f"no updater backup was written in {data}"
    return backups[-1]


def restored_counts(backup: Path, tmp: Path) -> dict[str, int]:
    """Open a backup the way a user restoring it would: whatever files sit
    beside it, under the live database's names."""
    restored = tmp / "restored"
    restored.mkdir()
    main = restored / "gitinthevan.db"
    shutil.copyfile(backup, main)
    for side in ("-wal", "-shm"):
        if Path(str(backup) + side).exists():
            shutil.copyfile(Path(str(backup) + side), Path(str(main) + side))
    return counts(main)


def test_the_scenario_reproduces_the_defect(install, tmp_path):
    """The control every other test depends on: a copy of the main file alone
    is a valid database that is missing the newest rows."""
    wal = Path(str(install.db) + "-wal")
    assert wal.exists() and wal.stat().st_size > 0, "the WAL should hold the newest rows"

    alone = tmp_path / "main-file-only"
    alone.mkdir()
    main_only = alone / "gitinthevan.db"
    shutil.copyfile(install.db, main_only)

    assert counts(install.db) == {"probe": ALL_ROWS}, "with the WAL, every row is there"
    assert counts(main_only) == {"probe": OLD_ROWS}, "the main file alone: the older rows only"
    con = sqlite3.connect(str(main_only))
    integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
    con.close()
    assert integrity == "ok", "and nothing about it looks damaged"


# ---------------------------------------------------------------------------
# Cutting the real step out of each shipped script, and running it
# ---------------------------------------------------------------------------


def backup_block(name: str) -> str:
    """The shipped backup step, verbatim: from its first line to the line
    before the extraction step begins."""
    text = SCRIPTS[name].read_text(encoding="utf-8")
    start = text.index("Backing up database...")
    start = text.rfind("\n", 0, start) + 1
    end = text.index("[3/6] Extracting update zip...")
    end = text.rfind("\n", 0, end) + 1
    return text[start:end]


def stand_in_python(install, working: bool, kind: str) -> None:
    """Give the fake install a ``.venv`` whose Python is this interpreter.

    ``kind`` follows the script under test, not the host: the batch step looks
    for ``.venv\\Scripts\\python`` and the shell steps for ``.venv/bin/python``,
    whichever system runs the test. With ``working=False`` it is a venv that
    cannot run -- the fallback's case. On Windows that has to be a real
    ``python.exe``: a batch step that invokes a ``.cmd`` never gets control
    back, so a ``.cmd`` stand-in silently truncates the step after the Python
    call.
    """
    if kind == "cmd":
        scripts = install.root / ".venv" / "Scripts"
        scripts.mkdir(parents=True)
        shutil.copyfile(sys.executable, scripts / "python.exe")
        home = sys.base_prefix if working else str(install.root / "no-such-python")
        (install.root / ".venv" / "pyvenv.cfg").write_text(
            f"home = {home}\ninclude-system-site-packages = false\n", encoding="utf-8"
        )
        return
    bin_dir = install.root / ".venv" / "bin"
    bin_dir.mkdir(parents=True)
    stub = bin_dir / "python"
    exe = Path(sys.executable).as_posix()
    stub.write_text(
        f'#!/bin/sh\nexec "{exe}" "$@"\n' if working else "#!/bin/sh\nexit 1\n",
        encoding="utf-8", newline="\n",
    )
    stub.chmod(0o755)


def run_windows_step(block: str, install, working: bool) -> subprocess.CompletedProcess:
    stand_in_python(install, working, "cmd")
    (install.data / "updater.log").write_text("", encoding="utf-8")
    root = str(install.root)
    wrapper = "\n".join([
        "@echo off",
        "setlocal enabledelayedexpansion",
        f'cd /d "{root}"',
        f'set "GITV_ROOT={root}"',
        f'set "LOG_FILE={root}\\data\\updater.log"',
        block.rstrip("\n"),
        "exit /b 0",
        "",
    ])
    bat = install.root / "run_backup_step.bat"
    bat.write_text(wrapper, encoding="utf-8", newline="\r\n")
    return subprocess.run(["cmd", "/d", "/c", str(bat)], capture_output=True, text=True, timeout=120)


def run_posix_step(block: str, install, working: bool) -> subprocess.CompletedProcess:
    stand_in_python(install, working, "sh")
    root = install.root.as_posix()
    wrapper = "\n".join([
        "#!/bin/bash",
        "set -e",
        f'GITV_ROOT="{root}"',
        f'cd "{root}"',
        block.rstrip("\n"),
        "",
    ])
    sh = install.root / "run_backup_step.sh"
    sh.write_text(wrapper, encoding="utf-8", newline="\n")
    bash = shutil.which("bash")
    assert bash, "checked by require_runner"
    return subprocess.run([bash, sh.as_posix()], capture_output=True, text=True, timeout=120)


RUNNERS = {
    "windows": run_windows_step,
    "linux": run_posix_step,
    "macos": run_posix_step,
}


def require_runner(name: str) -> None:
    """Skip when this machine cannot run that platform's step."""
    if RUNNERS[name] is run_windows_step and os.name != "nt":
        pytest.skip("the batch step needs cmd.exe")
    if RUNNERS[name] is run_posix_step and shutil.which("bash") is None:
        pytest.skip("bash unavailable")


# The shell steps run under Git Bash on Windows, where a native interpreter
# is reached through a POSIX-style path.


def run_step(name: str, install, working: bool) -> subprocess.CompletedProcess:
    require_runner(name)
    return RUNNERS[name](backup_block(name), install, working)


def step_output(name: str, install, proc: subprocess.CompletedProcess) -> str:
    """Everything the step reported: the batch step writes its notices to the
    updater log, the shell steps to stdout."""
    if RUNNERS[name] is run_windows_step:
        return proc.stdout + (install.data / "updater.log").read_text(encoding="utf-8")
    return proc.stdout


def seed_older_backups(data: Path, count: int = 10) -> list[Path]:
    """Older backups with mtimes firmly in the past, so both prune orders
    (by name on Windows, by mtime elsewhere) see them as older."""
    now = os.path.getmtime(data)
    seeded = []
    for i in range(1, count + 1):
        old = data / f"gitinthevan_backup_20200101_{i:06d}.db"
        old.write_bytes(b"older backup")
        stamp = now - 3600 + i
        os.utime(old, (stamp, stamp))
        seeded.append(old)
    return seeded


# ---------------------------------------------------------------------------
# The backup step, on each platform
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_the_backup_is_one_complete_file(name, install):
    require_runner(name)
    db_bytes = install.db.read_bytes()
    wal_bytes = Path(str(install.db) + "-wal").read_bytes()

    proc = run_step(name, install, working=True)

    output = step_output(name, install, proc)
    assert proc.returncode == 0, f"{name}: {proc.stdout}\n{proc.stderr}"
    # The step ran to its end; a step that died after the Python call would
    # still leave a backup file behind.
    assert "Database backed up to" in output, f"{name}: the step did not finish: {output!r}"
    backup = newest_backup(install.data)
    assert counts(backup) == {"probe": ALL_ROWS}, f"{name}: the backup lacks the WAL's rows"
    con = sqlite3.connect(str(backup))
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    con.close()
    # One file: nothing has to be remembered to be restored with it.
    assert not Path(str(backup) + "-wal").exists()
    assert not Path(str(backup) + "-shm").exists()
    # Taking a backup writes nothing back to the database.
    assert install.db.read_bytes() == db_bytes
    assert Path(str(install.db) + "-wal").read_bytes() == wal_bytes
    assert "unavailable" not in output, f"{name}: fell back instead of using the API"


FALLBACK_NOTICE = re.compile(r"[Cc]op(ying|ied) the database with its write-ahead log")


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_without_a_usable_python_the_fallback_copies_the_log_too(name, install):
    require_runner(name)

    proc = run_step(name, install, working=False)

    output = step_output(name, install, proc)
    assert proc.returncode == 0, f"{name}: {proc.stdout}\n{proc.stderr}"
    assert "Database backed up to" in output, f"{name}: the step did not finish: {output!r}"
    backup = newest_backup(install.data)
    assert Path(str(backup) + "-wal").exists(), f"{name}: the WAL was not copied"
    assert Path(str(backup) + "-shm").exists(), f"{name}: the shared-memory file was not copied"
    assert restored_counts(backup, install.root) == {"probe": ALL_ROWS}, (
        f"{name}: the fallback's three files, restored together, must hold every row"
    )
    # And it said so.
    assert FALLBACK_NOTICE.search(output), f"{name}: the fallback must announce itself"


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_the_new_backup_survives_the_prune(name, install):
    """The 0.43.1 regression: the prune deleted the backup it had just made.
    Ten older backups are seeded; ten must remain, the new one among them."""
    require_runner(name)
    seeded = seed_older_backups(install.data)
    orphan = Path(str(seeded[0]) + "-wal")
    orphan.write_bytes(b"side-car of a backup about to be pruned")

    proc = run_step(name, install, working=True)

    assert proc.returncode == 0, f"{name}: {proc.stdout}\n{proc.stderr}"
    assert "Database backed up to" in step_output(name, install, proc)
    remaining = sorted(p.name for p in install.data.glob("gitinthevan_backup_*.db"))
    assert len(remaining) == 10, f"{name}: {remaining}"
    assert newest_backup(install.data).stat().st_size > len(b"older backup"), "the new one"
    assert seeded[0].name not in remaining, "the oldest went"
    assert all(p.name in remaining for p in seeded[1:]), "the other nine stayed"
    assert not orphan.exists(), f"{name}: a side-car whose backup was pruned must go too"


# ---------------------------------------------------------------------------
# What the shipped files must contain
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_every_updater_runs_the_same_backup_command(name):
    text = SCRIPTS[name].read_text(encoding="utf-8")
    found = re.findall(r"-c [\"'](import sqlite3,sys; [^\"'\r\n]+)[\"']", text)
    assert found == [BACKUP_SNIPPET], (
        f"{SCRIPTS[name].name} must back up through SQLite's backup API with the shared "
        f"one-line command, so the three updaters cannot drift apart"
    )


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_the_fallback_always_takes_the_write_ahead_log(name):
    block = backup_block(name)
    api_at = block.index(BACKUP_SNIPPET[:40])
    after = block[api_at:]
    assert "gitinthevan.db-wal" in after and "gitinthevan.db-shm" in after, (
        f"{SCRIPTS[name].name}: the fallback after the backup API must copy the WAL too; "
        "copying the main file alone is the 0.53.0 defect"
    )
