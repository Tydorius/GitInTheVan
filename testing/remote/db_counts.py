"""Row counts of a throwaway install's database, for the harness's upgrade gate.

The updater backs the database up before touching it. Until 0.53.1 that
backup was a copy of the main file alone, and in WAL mode that file lacks
every page still sitting in the -wal file (0.53.0's live-upgrade test: 76
migrations in the copy against 79 in the database). This helper gives the
harness both sides of that comparison.

Stdlib only. Run it with the install's own venv Python. Prints one JSON line.

Usage:
    python db_counts.py <install root> live
        {"wal_bytes": N, "counts": {...}, "main_only_counts": {...}}
        `counts` is the database as it is, WAL included, opened read-only so a
        running server is never disturbed and nothing is checkpointed.
        `main_only_counts` comes from a copy of the main file by itself: what
        a main-file-only backup would have held. When the two are equal the
        write-ahead log held nothing, and a backup check cannot tell anything.
    python db_counts.py <install root> backup
        {"backup": "<path>", "counts": {...}, "updater_uses_backup_api": bool}
        The newest data/gitinthevan_backup_*.db by name, and whether the
        updater in this install takes its backup through SQLite's backup API.
    python db_counts.py <install root> verify <reference file>
        For a real install being updated by hand (the release procedure). The
        reference is this script's `live` output, saved before the update ran.
        Compares the updater's backup with it, then the database as it is now
        with the backup, and says in words what differs. Exit 0 when nothing
        was lost, 1 when a row is missing, 2 when there is nothing to compare.

Exit 0 with a report, 1 when there is nothing to report.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
from pathlib import Path
from urllib.parse import quote

UPDATERS = ("update-windows.bat", "update-linux.sh", "update-macos.sh")
BACKUP_API_MARKER = "s.backup(d)"
COPY_NAME = "_harness_main_only_copy.db"

# The only tables from which rows may legitimately disappear across a
# restart: the admin retention cap prunes them at startup and every six
# hours (app/services/metrics.py). Fewer rows than the backup holds in any
# other table is a loss.
RETENTION_PRUNED = ("llm_call_metrics", "prompt_object_metrics")


def table_counts(path: Path, *, live: bool = False) -> dict[str, int]:
    if live:
        # Read-only: a read-only connection never checkpoints the WAL on close,
        # which would erase the very difference this check exists to see.
        uri = f"file:{quote(path.as_posix(), safe='/:')}?mode=ro"
        con = sqlite3.connect(uri, uri=True)
    else:
        con = sqlite3.connect(str(path))
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {t: con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
    finally:
        con.close()


def live_report(data: Path) -> dict:
    db = data / "gitinthevan.db"
    if not db.is_file():
        return {"error": f"no database at {db}"}
    wal = Path(str(db) + "-wal")
    alone = data / COPY_NAME
    try:
        shutil.copyfile(db, alone)
        return {
            "wal_bytes": wal.stat().st_size if wal.exists() else 0,
            "counts": table_counts(db, live=True),
            "main_only_counts": table_counts(alone),
        }
    finally:
        # Opening the copy creates its own side-cars; leave none behind.
        for suffix in ("", "-wal", "-shm"):
            Path(str(alone) + suffix).unlink(missing_ok=True)


def backup_report(root: Path) -> dict:
    data = root / "data"
    backups = sorted(data.glob("gitinthevan_backup_*.db"))
    if not backups:
        return {"error": "the updater wrote no backup"}
    newest = backups[-1]
    script = next((root / "scripts" / n for n in UPDATERS if (root / "scripts" / n).is_file()), None)
    uses_api = bool(script) and BACKUP_API_MARKER in script.read_text(encoding="utf-8", errors="replace")
    return {
        "backup": str(newest),
        "counts": table_counts(newest),
        "updater_uses_backup_api": uses_api,
    }


def differences(before: dict, after: dict) -> list[tuple[str, int, int, str]]:
    """Tables whose row counts differ: (table, before, after, 'added' or 'removed')."""
    return [
        (t, before.get(t, 0), after.get(t, 0), "added" if after.get(t, 0) > before.get(t, 0) else "removed")
        for t in sorted(set(before) | set(after))
        if before.get(t, 0) != after.get(t, 0)
    ]


def verify_report(data: Path, root: Path, reference: dict) -> tuple[int, str]:
    """The live-install check, in words: an exit status and a report.

    The updater's backup is taken before anything else in the update runs, so
    it must match the database as it was exactly. The database afterwards may
    differ from it: rows may be added (a release's migrations, ordinary
    startup writes) and the retention cap may remove metrics rows. Anything
    else is a loss.
    """
    before = reference.get("counts")
    if not isinstance(before, dict):
        return 2, "the reference is not this script's `live` output: it has no counts"
    live = live_report(data)
    if "error" in live:
        return 1, live["error"]
    backup = backup_report(root)
    if "error" in backup:
        return 1, backup["error"]

    lines = []
    how = ("through SQLite's backup API" if backup["updater_uses_backup_api"]
           else "a copy of the main file (this update script predates 0.53.1)")
    lines.append(f"updater backup: {Path(backup['backup']).name} -- {how}")
    if reference.get("main_only_counts") and reference["main_only_counts"] != before:
        lines.append("write-ahead log before the update: it held un-checkpointed rows")
    else:
        lines.append("write-ahead log before the update: nothing un-checkpointed, so a copy of the "
                     "main file would have matched as well -- this run cannot tell the two apart")

    status = 0
    lost = differences(before, backup["counts"])
    if lost:
        status = 1
        shown = "; ".join(f"{t}: {b} -> {a}" for t, b, a, _ in lost)
        lines.append(f"backup vs database before the update: ROWS MISSING FROM THE BACKUP -- {shown}")
    else:
        lines.append(f"backup vs database before the update: identical across {len(before)} table(s)")

    since = []
    for table, was, now, what in differences(backup["counts"], live["counts"]):
        if what == "added":
            why = "this release's migrations" if table == "_migrations" else "rows added since"
        elif table in RETENTION_PRUNED:
            why = "rows the retention cap removed"
        else:
            why = "ROWS GONE SINCE THE BACKUP"
            status = 1
        since.append(f"{table}: {was} -> {now} ({why})")
    if since:
        lines.append("database now vs backup: " + "; ".join(since))
    else:
        lines.append(f"database now vs backup: identical across {len(before)} table(s)")

    lines.append("RESULT: " + ("OK" if status == 0 else "LOSS -- find it before calling the release done"))
    return status, "\n".join(lines)


def load_reference(path: Path) -> dict | None:
    """The `live` reading saved in a file: its last JSON line, or None when there is none.

    Raises OSError when the file cannot be read.
    """
    saved = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.startswith("{")]
    try:
        reference = json.loads(saved[-1]) if saved else None
    except ValueError:
        reference = None
    return reference if isinstance(reference, dict) else None


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if root is not None and len(sys.argv) == 4 and sys.argv[2] == "verify":
        try:
            reference = load_reference(Path(sys.argv[3]))
        except OSError as exc:
            print(f"could not read the reference {sys.argv[3]}: {exc}", file=sys.stderr)
            return 2
        if reference is None:
            print(f"the reference {sys.argv[3]} is not this script's `live` output", file=sys.stderr)
            return 2
        status, report = verify_report(root / "data", root, reference)
        print(report)
        return status

    if root is None or len(sys.argv) != 3 or sys.argv[2] not in ("live", "backup"):
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        return 2
    if sys.argv[2] == "live":
        report = live_report(root / "data")
    else:
        report = backup_report(root)
    print(json.dumps(report))
    return 1 if "error" in report else 0


if __name__ == "__main__":
    sys.exit(main())
