"""The hand-run steps of the release procedure, as commands.

The project's standing release procedure lists them in prose. Until 0.54.0
every release rebuilt them as throwaway scripts outside the repository, and
the 0.53.2 ones failed on Python 3.10 the first time they ran. They live here
now and are updated in place. Stdlib only, Python 3.10+, no imports from the
application: run with the install's own venv Python or any other.

    python release_steps.py notes 0.54.0 > notes.md
        The changelog section for a version, for `gh release create --notes-file`.
    python release_steps.py notes-verify v0.54.0 0.54.0 [--repo <path>]
        The published GitHub release is Latest, not a draft, and its body is
        that changelog section.
    python release_steps.py data-snapshot <root> <file>
    python release_steps.py data-compare <root> <file>
        The `data/` folder before and after a full test run; the file list must
        be identical. Folder modification times are compared too, because a test
        that creates a file and deletes it again leaves the list unchanged.
    python release_steps.py server <root> <port> [--timeout 20]
        /health answers twice and the port holder is the PID in data/gitv.pid.
    python release_steps.py manual-backup <root> <name>.db
        A complete copy of the database through SQLite's backup API.
    python release_steps.py zip-fetch <root> <tag> [--repo <path>]
        The release zipball into data/gitinthevan.zip, where the updater looks.
    python release_steps.py zip-check <zip> <commit> <version> [--repo <path>]
        The zipball is that commit: every file in it hashes to a blob of the commit.
    python release_steps.py run-updater <root> <port> [--timeout 1800]
        The real Windows updater, detached, no pipes, after the safety checks.
    python release_steps.py after-update <root> <port> <reference> <commit> [--timeout 300]
        Health, the port holder, the served version, the updater's backup against
        the reference reading, database integrity, the working tree against the
        commit. `<reference>` is a file written by `db_counts.py <root> live`.

Exit 0 when every check passed, 1 when one failed or was refused, 2 when a
step could not run here. A check that cannot be made on this machine is
reported as a failure, never as a pass.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import ssl
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
UPDATER = Path("scripts") / "update-windows.bat"
ZIP_NAME = "gitinthevan.zip"
PYPROJECT_VERSION = re.compile(r'^version = "([^"]+)"', re.M)
# The first heading of the release's CHANGELOG.md: dated, as every release's is.
CHANGELOG_HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\] - \d{4}-\d{2}-\d{2}$")


class CannotRunError(Exception):
    """The step cannot be carried out here. Reported as a failure, never as a pass."""


def _sibling(name: str):
    """`testing/remote` is not a package: load a helper beside this file by path."""
    spec = importlib.util.spec_from_file_location(f"gitv_{name}", HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _system32(name: str) -> Path:
    return Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / name


def _require(*programs: str) -> None:
    missing = [p for p in programs if shutil.which(p) is None]
    if missing:
        raise CannotRunError(f"{', '.join(missing)} is not on PATH")


# --- The changelog section and the published release ---------------------------------


def changelog_section(text: str, version: str) -> str:
    """One version's section of CHANGELOG.md: its `## [version]` heading through its last line.

    Ends before the next `## [` heading, without the blank line between them.
    """
    lines = text.splitlines()
    heading = f"## [{version}] "
    starts = [i for i, line in enumerate(lines) if line.startswith(heading)]
    if not starts:
        raise LookupError(f"CHANGELOG.md has no section for {version}")
    start = starts[0]
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## [")), len(lines))
    return "\n".join(lines[start:end]).rstrip()


def _lf(text: str) -> str:
    """The text with every line ending as LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def notes_verdict(release: dict, latest_tag: str, tag: str, section: str) -> tuple[bool, list[str]]:
    """The published release against the changelog section it should carry.

    Line endings are set aside: GitHub keeps the ones a body was published
    with, and `notes` wrote the platform's own until its first live use, so
    0.54.0's body is its section with CRLF. A body that carries them is said
    to, after the checks.
    """
    body = release.get("body") or ""
    checks = [
        (f"tag is {tag}", release.get("tagName") == tag),
        ("not a draft", release.get("isDraft") is False),
        ("not a prerelease", release.get("isPrerelease") is False),
        (f"marked Latest (latest is {latest_tag})", latest_tag == tag),
        ("body is the changelog section", _lf(body).strip() == _lf(section).strip()),
    ]
    lines = [f"{'ok  ' if ok else 'FAIL'}: {label}" for label, ok in checks]
    if "\r" in body and checks[-1][1]:
        lines.append("note: the body carries CR line endings; its text is the section's")
    return all(ok for _, ok in checks), lines


def repo_slug(remote: str) -> str:
    """`owner/repo` from a git remote URL, in the HTTPS or the SSH form."""
    remote = remote.strip()
    remote = remote[: -len(".git")] if remote.endswith(".git") else remote
    if "://" in remote:
        return remote.split("://", 1)[1].partition("/")[2].strip("/")
    return remote.partition(":")[2].strip("/")


def _toplevel(repo: Path | None) -> Path:
    if repo is not None:
        return repo
    proc = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if proc.returncode != 0 or not proc.stdout.strip():
        raise CannotRunError("not inside a git checkout; pass --repo")
    return Path(proc.stdout.strip())


# --- data/ before and after ---------------------------------------------------------


def data_entries(data_dir: Path) -> dict[str, list]:
    """What `data/` holds: `path -> ["file", size]` or `path -> ["folder", mtime_ns]`."""
    entries: dict[str, list] = {}
    if not data_dir.is_dir():
        return entries
    for path in sorted(data_dir.rglob("*")):
        rel = path.relative_to(data_dir).as_posix()
        if path.is_dir():
            entries[rel] = ["folder", path.stat().st_mtime_ns]
        elif path.is_file():
            entries[rel] = ["file", path.stat().st_size]
    return entries


def data_diff(before: dict[str, list], after: dict[str, list]) -> list[str]:
    """What changed between two `data_entries` readings. Empty when nothing did."""
    out = []
    for path in sorted(set(before) | set(after)):
        was, now = before.get(path), after.get(path)
        if was is None:
            out.append(f"added: data/{path}")
        elif now is None:
            out.append(f"removed: data/{path}")
        elif was[1] != now[1]:
            what = "a file was created, deleted or renamed inside" if was[0] == "folder" else f"{was[1]} -> {now[1]} bytes"
            out.append(f"{'folder changed' if was[0] == 'folder' else 'resized'}: data/{path} ({what})")
    return out


# --- Health, the port holder, and the one process an updater may stop ---------------


# Self-signed by design, as in wait_health.py: this is a loopback check on the
# install being released.
_UNVERIFIED = ssl.create_default_context()
_UNVERIFIED.check_hostname = False
_UNVERIFIED.verify_mode = ssl.CERT_NONE


def fetch_json(url: str, timeout: float = 4.0) -> dict | None:
    """The JSON object `url` returns, or None when it does not answer with one."""
    try:
        with urllib.request.urlopen(url, timeout=timeout, context=_UNVERIFIED) as resp:
            if resp.status != 200:
                return None
            return json.loads(resp.read().decode("utf-8"))
    except (OSError, ValueError):
        return None


def health_twice(port: int, timeout: float = 20.0, host: str = "127.0.0.1") -> str | None:
    """The base URL whose /health answered ok twice in a row, or None.

    Twice, as everywhere else in the harness: the updater's maintenance page
    binds the same port and answers every path. HTTPS is tried first because
    that is what a default deploy serves.
    """
    deadline = time.time() + timeout
    while True:
        for scheme in ("https", "http"):
            base = f"{scheme}://{host}:{port}"
            first = fetch_json(f"{base}/health")
            second = fetch_json(f"{base}/health")
            if first and second and first.get("status") == second.get("status") == "ok":
                return base
        if time.time() >= deadline:
            return None
        time.sleep(2)


def parse_netstat(text: str, port: int) -> int | None:
    """The PID listening on TCP `port` on any local address, from `netstat -ano -p TCP` output."""
    for line in text.splitlines():
        parts = line.split()
        # Proto  Local Address  Foreign Address  State  PID
        if len(parts) >= 5 and parts[0].upper() == "TCP" and parts[3].upper() == "LISTENING":
            if parts[1].rpartition(":")[2] == str(port):
                return int(parts[4])
    return None


def port_holder(port: int) -> int | None:
    if sys.platform != "win32":
        raise CannotRunError("the port-holder lookup is written for Windows (netstat); check by hand what listens on the port")
    proc = subprocess.run([str(_system32("netstat.exe")), "-ano", "-p", "TCP"], capture_output=True, text=True, errors="replace")
    return parse_netstat(proc.stdout, port)


def process_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        synchronize = 0x00100000
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(synchronize, False, pid)
        if handle:
            kernel32.CloseHandle(handle)
            return True
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def read_pid(root: Path) -> int | None:
    """The PID in data/gitv.pid, the one app/main.py writes at startup."""
    path = root / "data" / "gitv.pid"
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def stop_decision(holder: int | None, recorded: int | None, recorded_alive: bool) -> tuple[bool, str]:
    """May an updater that stops whatever holds the port run on this install now?

    The updater kills the PID in data/gitv.pid and then whatever still holds the
    port. Both must be this install's own server, or there must be nothing to
    stop. Never run another install's updater without its port.
    """
    if holder is not None:
        if recorded == holder:
            return True, f"the port holder ({holder}) is the PID in data/gitv.pid"
        named = f"names {recorded}" if recorded is not None else "names nothing"
        return False, f"the port is held by PID {holder} but data/gitv.pid {named}: not this install's server"
    if recorded is not None and recorded_alive:
        return False, f"data/gitv.pid names PID {recorded}, which is alive but not listening; an updater would kill it"
    return True, "nothing is listening and data/gitv.pid names no live process; there is nothing to stop"


def server_report(root: Path, port: int, timeout: float = 20.0) -> tuple[bool, list[str], str | None]:
    """/health twice, and the port holder against data/gitv.pid. Returns (ok, lines, base URL)."""
    base = health_twice(port, timeout)
    recorded = read_pid(root)
    holder = port_holder(port)
    lines = [
        f"health       : {'answered twice at ' + base if base else f'no answer on port {port} (https or http)'}",
        f"port holder  : {holder}",
        f"data/gitv.pid: {recorded}",
    ]
    ok = base is not None and holder is not None and holder == recorded
    return ok, lines, base


# --- The database -------------------------------------------------------------------


def _uri(path: Path, extra: str = "") -> str:
    return f"file:{quote(path.as_posix(), safe='/:')}?mode=ro{extra}"


def manual_backup(root: Path, name: str) -> list[str]:
    """Copy the database through SQLite's backup API from a read-only connection.

    A running server is not disturbed and the write-ahead log is included. The
    copy is then checked through an immutable connection, which creates no -wal
    or -shm beside it.
    """
    if Path(name).name != name or not name.endswith(".db"):
        raise CannotRunError(f"{name!r} is not a bare file name ending in .db")
    src_path = root / "data" / "gitinthevan.db"
    dst_path = root / "data" / name
    if dst_path.exists():
        return [f"REFUSED: {name} already exists"]

    src = sqlite3.connect(_uri(src_path), uri=True)
    dst = sqlite3.connect(str(dst_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    con = sqlite3.connect(_uri(dst_path, "&immutable=1"), uri=True)
    try:
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        migrations = con.execute("SELECT COUNT(*) FROM _migrations").fetchone()[0]
        tables = con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
    finally:
        con.close()
    sidecars = sorted(p.name for p in dst_path.parent.glob(dst_path.name + "-*"))

    ok = integrity == "ok" and not sidecars
    lines = [
        f"backup        : {name} ({dst_path.stat().st_size:,} bytes)",
        f"integrity     : {integrity}",
        f"migrations    : {migrations}",
        f"tables        : {tables}",
        f"side-car files: {sidecars or 'none'}",
    ]
    return lines + (["RESULT         : OK"] if ok else ["RESULT         : FAIL"])


def live_integrity(db_path: Path) -> tuple[str, int]:
    """`PRAGMA integrity_check` and the migration count, read-only so a running server is not disturbed."""
    con = sqlite3.connect(_uri(db_path), uri=True)
    try:
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        migrations = con.execute("SELECT COUNT(*) FROM _migrations").fetchone()[0]
    finally:
        con.close()
    return integrity, migrations


# --- Git, the zipball and the working tree ------------------------------------------


def git(repo: Path, *args: str, input_bytes: bytes | None = None) -> bytes:
    proc = subprocess.run(["git", "-C", str(repo), *args], input=input_bytes, capture_output=True)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()
        raise CannotRunError(f"git {' '.join(args[:2])} failed in {repo}: {detail or f'exit {proc.returncode}'}")
    return proc.stdout


def blob_hash(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def commit_files(repo: Path, commit: str) -> dict[str, str]:
    """`path -> blob hash` for every file of a commit."""
    files = {}
    for entry in git(repo, "ls-tree", "-r", "-z", commit).split(b"\0"):
        if entry:
            meta, path = entry.split(b"\t", 1)
            files[path.decode("utf-8")] = meta.split()[2].decode()
    return files


def identity(archive: dict[str, bytes], expected: dict[str, str]) -> dict[str, list[str]]:
    """An archive's files against a commit's blobs, by git blob hash.

    `line_endings` lists files that match only once CRLF is taken back to LF.
    An archive applies the repository's checkout conversions, and this
    repository marks `*.bat` as `eol=crlf`: batch files are CRLF in a release
    zip and LF in the commit. Anything else that differs is a real difference.
    """
    missing = sorted(set(expected) - set(archive))
    extra = sorted(set(archive) - set(expected))
    line_endings, different = [], []
    for rel in sorted(set(archive) & set(expected)):
        if blob_hash(archive[rel]) == expected[rel]:
            continue
        if blob_hash(archive[rel].replace(b"\r\n", b"\n")) == expected[rel]:
            line_endings.append(rel)
        else:
            different.append(rel)
    return {"missing": missing, "extra": extra, "different": different, "line_endings": line_endings}


def zip_report(zip_path: Path, commit: str, version: str, repo: Path) -> tuple[bool, list[str]]:
    """A release zipball against the commit it must be: structure, version, and every file's blob."""
    expected = commit_files(repo, commit)
    with zipfile.ZipFile(zip_path) as zf:
        corrupt = zf.testzip()
        names = zf.namelist()
        archive = {i.filename.split("/", 1)[1]: zf.read(i) for i in zf.infolist() if not i.filename.endswith("/")}
    roots = sorted({n.split("/")[0] for n in names})
    root = roots[0] if len(roots) == 1 else ", ".join(roots) or "none"
    # GitHub names the zipball's folder owner-repo-<commit>, shortened.
    root_ok = len(roots) == 1 and root.rpartition("-")[2] == commit[: len(root.rpartition("-")[2])]
    pyproject = PYPROJECT_VERSION.search(archive.get("pyproject.toml", b"").decode("utf-8", "replace"))
    heading = next((ln for ln in archive.get("CHANGELOG.md", b"").decode("utf-8", "replace").splitlines()
                    if ln.startswith("## [")), "")
    found = identity(archive, expected)

    lines = [
        f"size          : {zip_path.stat().st_size:,} bytes, {len(archive)} files ({len(expected)} in the commit)",
        f"archive test  : {'clean' if corrupt is None else 'CORRUPT at ' + corrupt}",
        f"root folder   : {root}",
        f"pyproject     : {pyproject.group(1) if pyproject else 'no version line'} (expected {version})",
        f"changelog     : {heading or 'no version heading'}",
        f"in commit only: {found['missing'] or 'none'}",
        f"in zip only   : {found['extra'] or 'none'}",
        f"different     : {found['different'] or 'none'}",
        f"CRLF in zip   : {found['line_endings'] or 'none'}",
    ]
    ok = (
        corrupt is None
        and root_ok
        and pyproject is not None
        and pyproject.group(1) == version
        and CHANGELOG_HEADING.match(heading) is not None
        and heading.startswith(f"## [{version}] - ")
        and not found["missing"]
        and not found["extra"]
        and not found["different"]
    )
    return ok, lines


def zip_fetch(root: Path, tag: str, slug: str) -> Path:
    """The release zipball into data/gitinthevan.zip, the file the updater consumes."""
    dest = root / "data" / ZIP_NAME
    if dest.exists():
        raise CannotRunError(f"{dest} already exists; the updater would consume whatever it is")
    _require("gh")
    with dest.open("wb") as fh:
        proc = subprocess.run(["gh", "api", f"repos/{slug}/zipball/{tag}"], stdout=fh, stderr=subprocess.PIPE)
    if proc.returncode != 0 or dest.stat().st_size == 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()
        dest.unlink(missing_ok=True)
        raise CannotRunError(f"gh api zipball {tag} failed: {detail or 'empty archive'}")
    return dest


def tree_report(repo: Path, commit: str) -> tuple[bool, list[str]]:
    """The working tree against a commit: every file hashed as git would add it.

    A file that differs only in line endings hashes the same, so an updater that
    extracted an archive over the checkout leaves no mismatch here.
    """
    expected = commit_files(repo, commit)
    present = [p for p in expected if (repo / p).is_file()]
    missing = [p for p in expected if p not in set(present)]
    hashes = git(repo, "hash-object", "--stdin-paths", input_bytes=("\n".join(present) + "\n").encode("utf-8"))
    digests = hashes.decode("utf-8", "replace").split()
    different = [p for p, digest in zip(present, digests) if digest != expected[p]] if len(digests) == len(present) else present
    status = git(repo, "status", "--short").decode("utf-8", "replace").splitlines()
    untracked = [line[3:] for line in status if line.startswith("??")]
    # Listed as modified by git, identical once normalized: the checkout's line
    # endings were replaced by the archive's. `git checkout -- .` restores them.
    phantoms = [line[3:] for line in status if line.startswith(" M") and line[3:] not in set(different)]

    lines = [
        f"HEAD          : {git(repo, 'rev-parse', '--short', 'HEAD').decode().strip()} (commit {commit[:7]})",
        f"tracked files : {len(expected)}",
        f"missing       : {missing or 'none'}",
        f"different     : {different or 'none'}",
        f"untracked     : {untracked or 'none'}",
        f"line endings  : {len(phantoms)} file(s) differ only in line endings (git status lists them as modified)",
    ]
    return not missing and not different, lines


# --- The updater --------------------------------------------------------------------


def updater_command(script: Path, root: Path, port: int, timeout_s: int = 1800) -> str:
    """PowerShell that runs an updater detached, with no redirected pipes, and exits with its code.

    Detached because the updater's maintenance page inherits open handles and
    would block a piped stdout forever.
    """
    win_script = str(script).replace("/", "\\")
    win_root = str(root).replace("/", "\\")
    return (
        "$p = Start-Process -FilePath 'cmd.exe' "
        f"-ArgumentList '/c','\"{win_script}\" --auto {port}' "
        f"-WorkingDirectory '{win_root}' -WindowStyle Hidden -PassThru; "
        f"$p.WaitForExit({timeout_s * 1000}) | Out-Null; "
        "if (-not $p.HasExited) { $p.Kill(); exit 124 }; "
        "exit $p.ExitCode"
    )


def run_updater(root: Path, port: int, timeout_s: int = 1800) -> int:
    if sys.platform != "win32":
        raise CannotRunError("the live upgrade is driven through scripts/update-windows.bat; elsewhere run the install's own updater by hand, with its port")
    script = root / UPDATER
    if not script.is_file():
        raise CannotRunError(f"{script} is not there")

    recorded = read_pid(root)
    holder = port_holder(port)
    allowed, why = stop_decision(holder, recorded, recorded is not None and process_alive(recorded))
    print(f"port          : {port}")
    print(f"port holder   : {holder}")
    print(f"data/gitv.pid : {recorded}")
    print(f"precondition  : {why}")
    if not allowed:
        print("RESULT        : REFUSED -- nothing was run")
        return 1

    started = time.time()
    proc = subprocess.run(
        [str(_system32(os.path.join("WindowsPowerShell", "v1.0", "powershell.exe"))), "-NoProfile", "-Command",
         updater_command(script, root, port, timeout_s)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout_s + 120,
    )
    elapsed = time.time() - started
    if proc.stdout.strip():
        print(proc.stdout.strip())
    if proc.stderr.strip():
        print(proc.stderr.strip(), file=sys.stderr)
    code = proc.returncode
    print(f"updater       : exit {code} after {elapsed:.0f} s" + (" (timed out; it was stopped)" if code == 124 else ""))
    print(f"its log       : {root / 'data' / 'updater.log'}")
    return 0 if code == 0 else 1


# --- Everything after the update ----------------------------------------------------


def pyproject_version(path: Path) -> str | None:
    found = PYPROJECT_VERSION.search(path.read_text(encoding="utf-8", errors="replace"))
    return found.group(1) if found else None


def after_update(root: Path, port: int, reference_path: Path, commit: str, timeout: float = 300.0) -> int:
    db_counts = _sibling("db_counts")
    reference = db_counts.load_reference(reference_path)
    if reference is None:
        raise CannotRunError(f"{reference_path} is not this tool's `live` reading; take one before the update runs")
    results: list[tuple[str, bool, list[str]]] = []

    ok, lines, base = server_report(root, port, timeout)
    results.append(("server: /health twice, port holder == data/gitv.pid", ok, lines))

    served = (fetch_json(f"{base}/openapi.json") or {}).get("info", {}).get("version") if base else None
    wanted = pyproject_version(root / "pyproject.toml")
    results.append(("served version is the release's", served is not None and served == wanted,
                    [f"openapi.json: {served}   pyproject.toml: {wanted}"]))

    left = root / "data" / ZIP_NAME
    results.append(("the updater consumed data/gitinthevan.zip", not left.exists(),
                    ["the zip is gone" if not left.exists() else "the zip is still there: extraction did not finish"]))

    status, report = db_counts.verify_report(root / "data", root, reference)
    results.append(("the updater's backup lost nothing (db_counts verify)", status == 0, report.splitlines()))

    integrity, migrations = live_integrity(root / "data" / "gitinthevan.db")
    before = reference.get("counts", {}).get("_migrations")
    results.append(("live database integrity", integrity == "ok",
                    [f"integrity: {integrity}   migrations: {before} before the update, {migrations} now"]))

    ok, lines = tree_report(root, commit)
    results.append(("working tree is the released commit", ok, lines))

    failed = 0
    for label, ok, lines in results:
        failed += not ok
        print(f"[{'ok' if ok else 'FAIL'}] {label}")
        for line in lines:
            print(f"      {line}")
    print("RESULT: " + ("OK" if not failed else f"FAIL -- {failed} check(s) above"))
    return 1 if failed else 0


# --- The commands -------------------------------------------------------------------


def cmd_notes(args: argparse.Namespace) -> int:
    section = changelog_section(Path(args.changelog).read_text(encoding="utf-8"), args.version)
    # Bytes, with LF. `print` writes the platform's own line ending: saved
    # with `>` on Windows, its output carried CRLF into the release body on
    # the first live use (0.54.0), and `notes-verify` failed on that body.
    sys.stdout.buffer.write((section + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()
    return 0


def cmd_notes_verify(args: argparse.Namespace) -> int:
    _require("gh")
    repo = _toplevel(args.repo)
    slug = repo_slug(git(repo, "remote", "get-url", "origin").decode("utf-8", "replace"))
    section = changelog_section((repo / "CHANGELOG.md").read_text(encoding="utf-8"), args.version)
    release = json.loads(
        subprocess.run(["gh", "release", "view", args.tag, "--json", "name,tagName,isDraft,isPrerelease,publishedAt,body"],
                       capture_output=True, text=True, errors="replace").stdout or "{}"
    )
    latest = subprocess.run(["gh", "api", f"repos/{slug}/releases/latest", "--jq", ".tag_name"],
                            capture_output=True, text=True, errors="replace").stdout.strip()
    ok, lines = notes_verdict(release, latest, args.tag, section)
    print(f"release       : {release.get('name')}  published {release.get('publishedAt')}")
    for line in lines:
        print(line)
    print("RESULT        : " + ("OK" if ok else "FAIL"))
    return 0 if ok else 1


def cmd_data_snapshot(args: argparse.Namespace) -> int:
    out = Path(args.file)
    out.write_text(json.dumps(data_entries(Path(args.root) / "data")), encoding="utf-8")
    print(f"saved {out}")
    return 0


def cmd_data_compare(args: argparse.Namespace) -> int:
    before = json.loads(Path(args.file).read_text(encoding="utf-8"))
    after = data_entries(Path(args.root) / "data")
    changes = data_diff(before, after)
    for line in changes:
        print(line)
    print("RESULT: " + ("OK, data/ is unchanged" if not changes else f"DIFFERENT -- {len(changes)} change(s) above"))
    return 1 if changes else 0


def cmd_server(args: argparse.Namespace) -> int:
    ok, lines, _ = server_report(Path(args.root), args.port, args.timeout)
    for line in lines:
        print(line)
    print("RESULT        : " + ("OK" if ok else "FAIL"))
    return 0 if ok else 1


def cmd_manual_backup(args: argparse.Namespace) -> int:
    lines = manual_backup(Path(args.root), args.name)
    for line in lines:
        print(line)
    return 0 if lines[-1].endswith("OK") else 1


def cmd_zip_fetch(args: argparse.Namespace) -> int:
    repo = _toplevel(args.repo)
    slug = repo_slug(git(repo, "remote", "get-url", "origin").decode("utf-8", "replace"))
    dest = zip_fetch(Path(args.root), args.tag, slug)
    print(f"fetched {dest} ({dest.stat().st_size:,} bytes)")
    print(f"next    : zip-check {dest.name} <commit> <version> --repo {repo}")
    return 0


def cmd_zip_check(args: argparse.Namespace) -> int:
    ok, lines = zip_report(Path(args.zip), args.commit, args.version, _toplevel(args.repo))
    for line in lines:
        print(line)
    print("RESULT        : " + ("OK" if ok else "FAIL"))
    return 0 if ok else 1


def cmd_run_updater(args: argparse.Namespace) -> int:
    return run_updater(Path(args.root), args.port, args.timeout)


def cmd_after_update(args: argparse.Namespace) -> int:
    return after_update(Path(args.root), args.port, Path(args.reference), args.commit, args.timeout)


def build_parser() -> argparse.ArgumentParser:
    """The command line. Each field is `(flag, kind, help)` for a required argument
    or `(flag, kind, help, default)` for an optional one. An optional's default
    belongs here and nowhere else: argparse hands over None for anything it was
    not given, and `server` crashed on its first live use because its help text
    promised twenty seconds that nothing supplied."""
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name: str, func, *fields: tuple) -> None:
        sub = commands.add_parser(name)
        for flag, kind, help_text, *default in fields:
            sub.add_argument(flag, type=kind, help=help_text, **({"default": default[0]} if default else {}))
        sub.set_defaults(func=func)

    command("notes", cmd_notes, ("version", str, "the version whose changelog section to print"),
            ("--changelog", str, "path to CHANGELOG.md (default: the checkout containing this file)"))
    command("notes-verify", cmd_notes_verify, ("tag", str, "the published tag"), ("version", str, "the changelog version"),
            ("--repo", str, "the checkout to read (default: the current one)"))
    command("data-snapshot", cmd_data_snapshot, ("root", str, "the install"), ("file", str, "where to write the reading"))
    command("data-compare", cmd_data_compare, ("root", str, "the install"), ("file", str, "the earlier reading"))
    command("server", cmd_server, ("root", str, "the install"), ("port", int, "its port"),
            ("--timeout", float, "seconds to wait for /health (default 20)", 20.0))
    command("manual-backup", cmd_manual_backup, ("root", str, "the install"), ("name", str, "file name ending in .db"))
    command("zip-fetch", cmd_zip_fetch, ("root", str, "the install"), ("tag", str, "the release tag"),
            ("--repo", str, "the checkout naming the GitHub repository (default: the current one)"))
    command("zip-check", cmd_zip_check, ("zip", str, "the zipball"), ("commit", str, "the commit it must be"),
            ("version", str, "the version it must carry"), ("--repo", str, "the checkout holding the commit (default: the current one)"))
    command("run-updater", cmd_run_updater, ("root", str, "the install"), ("port", int, "its port, always passed explicitly"),
            ("--timeout", int, "seconds to let the updater run (default 1800)", 1800))
    command("after-update", cmd_after_update, ("root", str, "the install"), ("port", int, "its port"),
            ("reference", str, "the db_counts.py live reading taken before the update"), ("commit", str, "the released commit"),
            ("--timeout", float, "seconds to wait for /health (default 300)", 300.0))
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    if args.command == "notes" and args.changelog is None:
        args.changelog = str(HERE.parent.parent / "CHANGELOG.md")
    try:
        return args.func(args)
    except CannotRunError as exc:
        print(f"COULD NOT RUN : {exc}", file=sys.stderr)
        return 2
    except (LookupError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"COULD NOT RUN : {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
