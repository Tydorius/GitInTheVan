"""The checked-in helpers under testing/remote: the release procedure's steps,
the mutation runner, and the Python 3.10 rule for every testing script.

Each comparison here is one a release or a review depended on by hand: an
archive that is not the released commit, a backup that lost rows, an updater
pointed at another install's server, a mutation left in a file by mistake. The
tests that guard a comparison carry the case it must catch.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
STEPS_PATH = ROOT / "testing" / "remote" / "release_steps.py"
CHANGELOG = """\
# Changelog

## [0.54.0] - 2026-12-09

### Added
- Context window per endpoint.

## [0.53.2] - 2026-12-08

### Fixed
- Timestamps carry their offset.
- Storage rows keep their actions.

## [0.53.20] - 2026-12-01

### Fixed
- A later version whose number starts with 0.53.2.
"""
SECTION_0532 = [
    "## [0.53.2] - 2026-12-08",
    "",
    "### Fixed",
    "- Timestamps carry their offset.",
    "- Storage rows keep their actions.",
]


@pytest.fixture(scope="module")
def steps():
    spec = importlib.util.spec_from_file_location("gitv_release_steps", STEPS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestChangelogSection:
    def test_a_middle_section_runs_from_its_heading_to_its_last_bullet(self, steps):
        assert steps.changelog_section(CHANGELOG, "0.53.2").splitlines() == SECTION_0532

    def test_the_first_section_stops_at_the_next_heading(self, steps):
        lines = steps.changelog_section(CHANGELOG, "0.54.0").splitlines()
        assert lines[0] == "## [0.54.0] - 2026-12-09" and lines[-1] == "- Context window per endpoint."

    def test_a_version_is_not_a_prefix_of_another(self, steps):
        assert steps.changelog_section(CHANGELOG, "0.53.2").splitlines() == SECTION_0532
        assert steps.changelog_section(CHANGELOG, "0.53.20").count("## [") == 1

    def test_a_version_with_no_section_is_an_error(self, steps):
        with pytest.raises(LookupError):
            steps.changelog_section(CHANGELOG, "0.99.0")


class TestNotesVerdict:
    SECTION = "## [0.54.0] - 2026-12-09\n\n### Added\n- Context window per endpoint."

    @staticmethod
    def _release(**overrides):
        release = {"tagName": "v0.54.0", "isDraft": False, "isPrerelease": False, "body": TestNotesVerdict.SECTION}
        release.update(overrides)
        return release

    def test_the_published_body_is_the_section_apart_from_a_trailing_newline(self, steps):
        body = self.SECTION + "\n"
        ok, lines = steps.notes_verdict(self._release(body=body), "v0.54.0", "v0.54.0", self.SECTION)
        assert ok and not [line for line in lines if line.startswith("FAIL")]

    @pytest.mark.parametrize(
        "override, latest",
        [
            ({"isDraft": True}, "v0.54.0"),
            ({"isPrerelease": True}, "v0.54.0"),
            ({"tagName": "v0.53.9"}, "v0.54.0"),
            ({}, "v0.53.9"),
            ({"body": "## [0.54.0] - 2026-12-09\n\n### Added\n- Context window per endpoint, edited."}, "v0.54.0"),
            ({"body": "## [0.54.0] - 2026-12-09\r\n\r\n### Added\r\n- Context window per endpoint, edited.\r\n"}, "v0.54.0"),
        ],
        ids=["draft", "prerelease", "another tag", "not the latest", "edited body", "edited body with CRLF"],
    )
    def test_any_other_state_fails_and_names_which(self, steps, override, latest):
        ok, lines = steps.notes_verdict(self._release(**override), latest, "v0.54.0", self.SECTION)
        assert not ok
        assert [line for line in lines if line.startswith("FAIL")], "a failed check must be named"

    def test_a_body_published_with_crlf_is_its_section_and_is_said_to_carry_them(self, steps):
        """0.54.0's body on GitHub. `notes` wrote the platform's own line
        endings until its first live use, and GitHub keeps the ones a body was
        published with."""
        ok, lines = steps.notes_verdict(
            self._release(body=self.SECTION.replace("\n", "\r\n") + "\r\n"), "v0.54.0", "v0.54.0", self.SECTION
        )

        assert ok and not [line for line in lines if line.startswith("FAIL")]
        assert [line for line in lines if line.startswith("note")] == [
            "note: the body carries CR line endings; its text is the section's"
        ]


class TestDataFolder:
    def test_an_unchanged_folder_compares_clean(self, steps, tmp_path):
        (tmp_path / "data" / "logs").mkdir(parents=True)
        (tmp_path / "data" / "gitv.pid").write_text("123")
        before = steps.data_entries(tmp_path / "data")
        assert before["logs"][0] == "folder" and before["gitv.pid"] == ["file", 3]
        assert steps.data_diff(before, steps.data_entries(tmp_path / "data")) == []

    def test_added_removed_and_resized_files_are_each_named(self, steps, tmp_path):
        data = tmp_path / "data"
        data.mkdir()
        (data / "kept.db").write_bytes(b"12345")
        (data / "gone.db").write_bytes(b"1")
        before = steps.data_entries(data)
        (data / "kept.db").write_bytes(b"1234567890")
        (data / "gone.db").unlink()
        (data / "new.log").write_bytes(b"")
        assert steps.data_diff(before, steps.data_entries(data)) == [
            "removed: data/gone.db",
            "resized: data/kept.db (5 -> 10 bytes)",
            "added: data/new.log",
        ]

    def test_a_file_created_and_deleted_again_still_shows(self, steps, tmp_path):
        """The suite's probe into data/backups (2026-12-08): the file list is identical afterwards."""
        folder = tmp_path / "data" / "backups"
        folder.mkdir(parents=True)
        (folder / "old.db").write_bytes(b"x")
        hour_ago = time.time() - 3600
        os.utime(folder, (hour_ago, hour_ago))
        before = steps.data_entries(tmp_path / "data")

        (folder / ".probe").write_text("ok")
        (folder / ".probe").unlink()

        after = steps.data_entries(tmp_path / "data")
        assert sorted(before) == sorted(after), "the file list alone cannot see this"
        assert steps.data_diff(before, after) == ["folder changed: data/backups (a file was created, deleted or renamed inside)"]

    def test_a_folder_that_never_existed_reads_as_empty(self, steps, tmp_path):
        assert steps.data_entries(tmp_path / "nope") == {}
        assert steps.data_diff({}, {}) == []


class TestStopDecision:
    def test_the_install_s_own_server_may_be_stopped(self, steps):
        ok, why = steps.stop_decision(26748, 26748, True)
        assert ok and "26748" in why

    def test_nothing_to_stop_is_allowed_including_a_stale_pid_file(self, steps):
        assert steps.stop_decision(None, None, False)[0]
        assert steps.stop_decision(None, 12916, False)[0]

    def test_another_process_on_the_port_is_refused(self, steps):
        ok, why = steps.stop_decision(4242, 26748, True)
        assert not ok and "4242" in why and "26748" in why

    def test_an_unrecorded_process_on_the_port_is_refused(self, steps):
        ok, why = steps.stop_decision(4242, None, False)
        assert not ok and "4242" in why

    def test_a_live_pid_that_is_not_listening_is_refused(self, steps):
        ok, why = steps.stop_decision(None, 9999, True)
        assert not ok and "9999" in why


class TestParseNetstat:
    # Decoys first: a connection whose foreign port is the one wanted, a UDP
    # service on it, and a listener whose port number merely starts with it.
    NETSTAT = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    127.0.0.1:51003        127.0.0.1:8000         ESTABLISHED     5555
  UDP    0.0.0.0:8000           *:*                                    1234
  TCP    0.0.0.0:80000          0.0.0.0:0              LISTENING       7
  TCP    0.0.0.0:8000           0.0.0.0:0              LISTENING       18280
  TCP    [::]:8100              [::]:0                 LISTENING       31936
"""

    def test_the_listener_on_the_port_on_any_local_address(self, steps):
        assert steps.parse_netstat(self.NETSTAT, 8000) == 18280
        assert steps.parse_netstat(self.NETSTAT, 8100) == 31936

    def test_connections_and_longer_port_numbers_are_not_listeners(self, steps):
        assert steps.parse_netstat(self.NETSTAT, 80000) == 7
        assert steps.parse_netstat(self.NETSTAT, 51003) is None
        assert steps.parse_netstat(self.NETSTAT, 9999) is None


class TestIdentity:
    def test_every_real_difference_is_named(self, steps):
        expected = {n: steps.blob_hash(d) for n, d in
                    [("same.txt", b"same\n"), ("changed.txt", b"was\n"), ("dropped.txt", b"gone\n")]}
        archive = {"same.txt": b"same\n", "changed.txt": b"now\n", "added.txt": b"new\n"}
        assert steps.identity(archive, expected) == {
            "missing": ["dropped.txt"], "extra": ["added.txt"], "different": ["changed.txt"], "line_endings": [],
        }

    def test_a_batch_file_is_crlf_in_an_archive_and_lf_in_the_commit(self, steps):
        expected = {"run.bat": steps.blob_hash(b"@echo off\n")}
        found = steps.identity({"run.bat": b"@echo off\r\n"}, expected)
        assert found["different"] == [] and found["line_endings"] == ["run.bat"]

    def test_line_endings_do_not_hide_a_changed_batch_file(self, steps):
        expected = {"run.bat": steps.blob_hash(b"@echo off\n")}
        assert steps.identity({"run.bat": b"@echo on\r\n"}, expected)["different"] == ["run.bat"]


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True)
    return proc.stdout.decode("utf-8", "replace").strip()


@pytest.fixture
def release_commit(tmp_path):
    """A small repository with one release commit, and a function that archives it.

    `batch_crlf` writes the batch file the way GitHub's archive does: with the
    repository's `eol=crlf` rule applied, while the commit stores it as LF.
    """
    if shutil.which("git") is None:
        pytest.skip("git is not on PATH")
    repo = tmp_path / "repo"
    (repo / "app").mkdir(parents=True)
    (repo / "scripts").mkdir()
    # Written as bytes with LF: the form a commit stores, whatever this platform does with text writes.
    (repo / "pyproject.toml").write_bytes(b'version = "0.54.0"\n')
    (repo / "CHANGELOG.md").write_bytes(CHANGELOG.encode("utf-8"))
    (repo / "app" / "main.py").write_bytes(b"print(1)\n")
    (repo / "scripts" / "run.bat").write_bytes(b"@echo off\n")
    _git(repo, "init", "-q")
    for key, value in (("user.email", "t@example.com"), ("user.name", "t"), ("core.autocrlf", "false")):
        _git(repo, "config", key, value)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "release")
    commit = _git(repo, "rev-parse", "HEAD")

    def archive(path: Path, root: str, changes: dict[str, bytes | None] | None = None) -> Path:
        changes = changes or {}
        files = {rel: (repo / rel).read_bytes() for rel in
                 ("pyproject.toml", "CHANGELOG.md", "app/main.py", "scripts/run.bat")}
        for rel, data in changes.items():
            if data is None:
                files.pop(rel)
            else:
                files[rel] = data
        files["scripts/run.bat"] = files["scripts/run.bat"].replace(b"\n", b"\r\n")
        with zipfile.ZipFile(path, "w") as zf:
            for rel, data in files.items():
                zf.writestr(f"{root}/{rel}", data)
        return path

    return repo, commit, archive


class TestZipCheck:
    def test_a_faithful_archive_of_the_commit_passes(self, steps, release_commit, tmp_path):
        repo, commit, archive = release_commit
        ok, lines = steps.zip_report(archive(tmp_path / "ok.zip", f"owner-repo-{commit[:7]}"), commit, "0.54.0", repo)
        assert ok, lines
        assert "CRLF in zip   : ['scripts/run.bat']" in lines

    def test_a_changed_file_fails_and_is_named(self, steps, release_commit, tmp_path):
        repo, commit, archive = release_commit
        ok, lines = steps.zip_report(
            archive(tmp_path / "bad.zip", f"owner-repo-{commit[:7]}", {"app/main.py": b"print(2)\n"}),
            commit, "0.54.0", repo,
        )
        assert not ok and "different     : ['app/main.py']" in lines

    def test_a_file_the_commit_does_not_have_fails(self, steps, release_commit, tmp_path):
        repo, commit, archive = release_commit
        path = archive(tmp_path / "extra.zip", f"owner-repo-{commit[:7]}")
        with zipfile.ZipFile(path, "a") as zf:
            zf.writestr(f"owner-repo-{commit[:7]}/local-notes.txt", b"private")
        ok, lines = steps.zip_report(path, commit, "0.54.0", repo)
        assert not ok and "in zip only   : ['local-notes.txt']" in lines

    def test_a_root_folder_that_is_not_the_commit_fails(self, steps, release_commit, tmp_path):
        repo, commit, archive = release_commit
        ok, lines = steps.zip_report(archive(tmp_path / "ref.zip", "owner-repo-v0.54.0"), commit, "0.54.0", repo)
        assert not ok and "root folder   : owner-repo-v0.54.0" in lines

    def test_another_version_in_pyproject_fails(self, steps, release_commit, tmp_path):
        repo, commit, archive = release_commit
        other = archive(tmp_path / "v.zip", f"owner-repo-{commit[:7]}", {"pyproject.toml": b'version = "0.53.2"\n'})
        ok, lines = steps.zip_report(other, commit, "0.54.0", repo)
        assert not ok and "pyproject     : 0.53.2 (expected 0.54.0)" in lines

    def test_an_undated_changelog_heading_fails(self, steps, release_commit, tmp_path):
        repo, commit, archive = release_commit
        undated = archive(tmp_path / "d.zip", f"owner-repo-{commit[:7]}",
                          {"CHANGELOG.md": CHANGELOG.replace("## [0.54.0] - 2026-12-09", "## [0.54.0]")})
        ok, lines = steps.zip_report(undated, commit, "0.54.0", repo)
        assert not ok and "changelog     : ## [0.54.0]" in lines


class TestTreeReport:
    def test_a_checkout_of_the_commit_passes(self, steps, release_commit):
        repo, commit, _ = release_commit
        ok, lines = steps.tree_report(repo, commit)
        assert ok and "different     : none" in lines and "untracked     : none" in lines, lines

    def test_an_edited_file_fails_and_is_named(self, steps, release_commit):
        repo, commit, _ = release_commit
        (repo / "app" / "main.py").write_bytes(b"print(2)\n")
        ok, lines = steps.tree_report(repo, commit)
        assert not ok and "different     : ['app/main.py']" in lines

    def test_line_endings_alone_are_not_a_difference(self, steps, release_commit):
        """An updater that extracted an archive over a checkout with other line endings."""
        repo, commit, _ = release_commit
        _git(repo, "config", "core.autocrlf", "true")
        (repo / "app" / "main.py").write_bytes(b"print(1)\r\n")
        ok, lines = steps.tree_report(repo, commit)
        assert ok and "different     : none" in lines, lines

    def test_an_untracked_file_is_listed_and_is_not_a_difference(self, steps, release_commit):
        repo, commit, _ = release_commit
        (repo / "notes.txt").write_text("mine", encoding="utf-8")
        ok, lines = steps.tree_report(repo, commit)
        assert ok and "untracked     : ['notes.txt']" in lines


class TestManualBackup:
    @staticmethod
    def _install(tmp_path: Path) -> tuple[Path, sqlite3.Connection]:
        root = tmp_path / "install"
        (root / "data").mkdir(parents=True)
        db = sqlite3.connect(root / "data" / "gitinthevan.db")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE _migrations (id INTEGER)")
        db.execute("CREATE TABLE t (x INTEGER)")
        db.commit()
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return root, db

    def test_the_copy_holds_rows_still_in_the_write_ahead_log(self, steps, tmp_path):
        root, db = self._install(tmp_path)
        try:
            db.execute("INSERT INTO t VALUES (1)")
            db.commit()
            main_only = tmp_path / "main-only.db"
            shutil.copyfile(root / "data" / "gitinthevan.db", main_only)
            lone = sqlite3.connect(main_only)
            try:
                assert lone.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0, "the row was checkpointed; the test proves nothing"
            finally:
                lone.close()

            lines = steps.manual_backup(root, "manual.db")
        finally:
            db.close()

        assert lines[-1] == "RESULT         : OK" and "migrations    : 0" in lines
        copy = sqlite3.connect(root / "data" / "manual.db")
        try:
            assert copy.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 1
        finally:
            copy.close()
        assert not (root / "data" / "manual.db-wal").exists()
        assert not (root / "data" / "manual.db-shm").exists()

    def test_an_existing_backup_is_never_overwritten(self, steps, tmp_path):
        root, db = self._install(tmp_path)
        db.close()
        (root / "data" / "manual.db").write_bytes(b"earlier backup")
        lines = steps.manual_backup(root, "manual.db")
        assert lines == ["REFUSED: manual.db already exists"]
        assert (root / "data" / "manual.db").read_bytes() == b"earlier backup"

    def test_a_name_that_is_not_a_bare_file_name_is_refused(self, steps, tmp_path):
        root, db = self._install(tmp_path)
        db.close()
        for name in ("../elsewhere.db", "sub/manual.db", "manual.txt"):
            with pytest.raises(steps.CannotRunError):
                steps.manual_backup(root, name)
        assert sorted(p.name for p in (root / "data").iterdir()) == ["gitinthevan.db"]
        assert not (tmp_path / "elsewhere.db").exists()


class TestSmallHelpers:
    @pytest.mark.parametrize("remote, slug", [
        ("https://github.com/Tydorius/GitInTheVan.git", "Tydorius/GitInTheVan"),
        ("https://github.com/Tydorius/GitInTheVan", "Tydorius/GitInTheVan"),
        ("git@github.com:Tydorius/GitInTheVan.git", "Tydorius/GitInTheVan"),
    ])
    def test_the_repository_slug_from_either_remote_form(self, steps, remote, slug):
        assert steps.repo_slug(remote) == slug

    def test_the_updater_runs_detached_with_no_pipes_and_its_port(self, steps):
        command = steps.updater_command(Path("E:/inst/scripts/update-windows.bat"), Path("E:/inst"), 8000, 1800)
        assert command == (
            "$p = Start-Process -FilePath 'cmd.exe' "
            "-ArgumentList '/c','\"E:\\inst\\scripts\\update-windows.bat\" --auto 8000' "
            "-WorkingDirectory 'E:\\inst' -WindowStyle Hidden -PassThru; "
            "$p.WaitForExit(1800000) | Out-Null; "
            "if (-not $p.HasExited) { $p.Kill(); exit 124 }; "
            "exit $p.ExitCode"
        )
        assert "-RedirectStandard" not in command and "2>&1" not in command

    def test_the_harness_launches_the_updater_through_the_same_builder(self):
        """One launch, one place: the harness's upgrade step and a live install."""
        source = (ROOT / "testing" / "harness.py").read_text(encoding="utf-8")
        assert "updater_command(" in source and "Start-Process" not in source


@pytest.fixture
def health_server():
    """A plain-HTTP /health on a free port, answering as the app does, run by this process."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - stdlib signature
            body = b'{"status":"ok"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):  # noqa: A003 - stdlib signature
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


class TestCommandLine:
    """The commands as they are typed, with the optionals left out. `server`
    crashed on its first live use (2026-12-09, against the live install): its
    help text promised a default timeout and the command line delivered None.
    The functions had tests; the command line did not."""

    def test_an_omitted_optional_is_the_default_its_help_text_promises(self, steps):
        parser = steps.build_parser()
        assert parser.parse_args(["server", "r", "8000"]).timeout == 20.0
        assert parser.parse_args(["run-updater", "r", "8000"]).timeout == 1800
        assert parser.parse_args(["after-update", "r", "8000", "ref.json", "abc123"]).timeout == 300.0
        assert parser.parse_args(["server", "r", "8000", "--timeout", "3"]).timeout == 3.0

    def test_notes_saved_with_a_redirect_has_lf_line_endings(self, tmp_path):
        """As the docstring shows it used: `notes 0.53.2 > notes.md`. On the
        first live use, publishing 0.54.0, the saved file had CRLF, the
        release body kept them, and `notes-verify` failed on this command's
        own output. A function called under pytest writes no line ending, so
        the command runs as a real process here."""
        changelog = tmp_path / "CHANGELOG.md"
        changelog.write_text(CHANGELOG, encoding="utf-8")
        saved = tmp_path / "notes.md"

        with saved.open("wb") as out:
            subprocess.run(
                [sys.executable, str(STEPS_PATH), "notes", "0.53.2", "--changelog", str(changelog)],
                stdout=out, check=True,
            )

        assert saved.read_bytes() == ("\n".join(SECTION_0532) + "\n").encode("utf-8")

    def test_health_twice_finds_a_plain_http_server_and_reports_its_base_url(self, steps, health_server):
        assert steps.health_twice(health_server, timeout=5.0) == f"http://127.0.0.1:{health_server}"

    def test_no_answer_within_the_timeout_is_none(self, steps):
        import socket

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            closed_port = probe.getsockname()[1]

        assert steps.health_twice(closed_port, timeout=0.0) is None

    def test_server_runs_from_the_command_line_with_no_optional_given(self, steps, health_server, tmp_path, capsys):
        """/health twice from a real server, and the port holder read from netstat
        against the pid file. The listener is this process, so the file names it."""
        if sys.platform != "win32":
            pytest.skip("the port-holder lookup reads netstat")
        (tmp_path / "data").mkdir()
        (tmp_path / "data" / "gitv.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")

        assert steps.main(["server", str(tmp_path), str(health_server)]) == 0

        out = capsys.readouterr().out
        assert f"answered twice at http://127.0.0.1:{health_server}" in out
        assert f"port holder  : {os.getpid()}" in out and "RESULT        : OK" in out


class TestPortableSyntax:
    def test_every_testing_script_parses_as_python_3_10(self):
        """remote-test.bat falls back to whatever python is on PATH, and that is 3.10 on more than one machine."""
        offenders = []
        for path in sorted((ROOT / "testing").rglob("*.py")):
            found = syntax_newer_than_310(path.read_text(encoding="utf-8"), str(path))
            if found:
                offenders.append(found)
        assert not offenders, "Python newer than 3.10 syntax under testing/:\n" + "\n".join(offenders)

    def test_the_check_rejects_what_3_12_accepts_and_3_10_does_not(self, tmp_path):
        """Both forms broke the 0.53.2 release helpers on a 3.10 interpreter."""
        for source in ('print(f"{len(re.sub(r"\\d+", "", s))}")\n', 'print(f"{d["k"]}")\n',
                       "try:\n    pass\nexcept* E:\n    pass\n"):
            assert syntax_newer_than_310(source, "planted.py"), source
        # Accepted by 3.10, so they must pass: an escaped quote in the text, a
        # triple-quoted f-string holding single quotes, braces as text.
        for source in ('x = f"-ArgumentList \'/c\',\\"{name}\\" --auto {port}"\n', 't = f"""{d["k"]}"""\n', 'y = f"a{{b}} {x}"\n'):
            assert syntax_newer_than_310(source, "planted.py") is None, source


def syntax_newer_than_310(source: str, filename: str) -> str | None:
    """The first thing in `source` that Python 3.10 would refuse, or None.

    `ast.parse(feature_version=...)` covers grammar that arrived later, such as
    `except*`. It does not see the f-string rules Python 3.12 relaxed, which
    live in the tokenizer: a backslash inside an expression, and the string's
    own quote used again inside it. On 3.10 and 3.11 the parse itself refuses
    those, so the token scan only runs where it is needed.
    """
    import io
    import tokenize

    try:
        ast.parse(source, filename=filename, feature_version=(3, 10))
    except SyntaxError as exc:
        return f"{filename}:{exc.lineno}: {exc.msg}"
    if not hasattr(tokenize, "FSTRING_START"):
        return None

    delimiters: list[str] = []
    depth = 0
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        kind, text = tok.type, tok.string
        if kind == tokenize.FSTRING_START:
            delimiters.append(text.lstrip("rbfRBFuU"))
        elif kind == tokenize.FSTRING_END:
            delimiters.pop()
        elif delimiters:
            quote = delimiters[-1]
            if kind == tokenize.OP and text == "{":
                depth += 1
            elif kind == tokenize.OP and text == "}":
                depth -= 1
            elif depth > 0 and ("\\" in text or kind == tokenize.COMMENT):
                return f"{filename}:{tok.start[0]}: a backslash or a comment inside an f-string expression (3.12+)"
            elif kind == tokenize.STRING and text.lstrip("rbfRBFuU").startswith(quote):
                return f"{filename}:{tok.start[0]}: the f-string's own quote used inside it (3.12+)"
            elif kind == tokenize.FSTRING_MIDDLE and quote in text.replace("\\" + quote[0], ""):
                return f"{filename}:{tok.start[0]}: the f-string's own quote used inside it (3.12+)"
    return None


@pytest.fixture(scope="module")
def mutate():
    spec = importlib.util.spec_from_file_location("gitv_mutate", ROOT / "testing" / "remote" / "mutate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def tiny_project(tmp_path):
    """A one-function module and the one test that depends on it.

    The nested run gets the project as its rootdir. It starts in the
    repository and its one argument is on Temp, outside it; without a
    rootdir pytest walks the whole of Temp to find where collection starts,
    which is slow and fails when another program removes an entry mid-walk.
    """
    (tmp_path / "calc.py").write_text("def double(x):\n    return x * 2\n", encoding="utf-8")
    (tmp_path / "test_calc.py").write_text(
        "from calc import double\n\n\ndef test_double():\n    assert double(3) == 6\n", encoding="utf-8"
    )
    return tmp_path / "calc.py", ["--rootdir", str(tmp_path), str(tmp_path / "test_calc.py")]


class TestMutate:
    def test_a_mutation_a_test_notices_is_caught_and_undone(self, mutate, tiny_project, capsys):
        code, pytest_args = tiny_project
        before = code.read_bytes()
        rc = mutate.main(["--file", str(code), "--old", "x * 2", "--new", "x * 3", "--", *pytest_args])
        out = capsys.readouterr().out
        assert rc == 0 and "calc.py:2" in out and "1 failed" in out and "RESULT: CAUGHT" in out
        assert "failed: " in out and "::test_double" in out
        assert code.read_bytes() == before

    def test_the_tests_that_failed_are_read_from_the_short_summary(self, mutate):
        """With and without a message, and not at all when the summary is off."""
        noisy = (
            "FAILED tests/a.py::test_one - AssertionError: assert 6 == 5\n"
            "FAILED tests/b.py::TestTwo::test_two: test_two.py:4: assert\n"
            "ERROR tests/c.py::test_three\n"
            "======== 2 failed, 1 error in 0.10s ========\n"
        )
        assert mutate.failed_tests(noisy) == [
            "tests/a.py::test_one", "tests/b.py::TestTwo::test_two", "tests/c.py::test_three"
        ]
        assert mutate.failed_tests("3 passed in 0.01s\n") == []
        assert mutate.failed_tests("") == []

    def test_a_mutation_no_test_depends_on_is_survived_and_undone(self, mutate, tiny_project, capsys):
        code, pytest_args = tiny_project
        before = code.read_bytes()
        rc = mutate.main(["--file", str(code), "--old", "x * 2", "--new", "x * 2  # changed", "--", *pytest_args])
        out = capsys.readouterr().out
        assert rc == 1 and "1 passed" in out and "RESULT: SURVIVED" in out
        assert code.read_bytes() == before

    def test_text_that_is_absent_or_ambiguous_is_refused_and_nothing_is_written(self, mutate, tiny_project, capsys):
        code, pytest_args = tiny_project
        assert mutate.main(["--file", str(code), "--old", "x * 3", "--new", "x * 9", "--", *pytest_args]) == 2
        code.write_text("a = 1\nb = 1\n", encoding="utf-8")
        twice = code.read_bytes()
        assert mutate.main(["--file", str(code), "--old", "= 1", "--new", "= 2", "--", *pytest_args]) == 2
        out = capsys.readouterr().out
        assert "occurs 0 times" in out and "occurs 2 times" in out
        assert code.read_bytes() == twice

    def test_a_file_that_cannot_be_read_is_one_the_mutation_could_not_be_applied_to(
        self, mutate, tmp_path, capsys
    ):
        """A wrong path is not a run to make: a batch of mutations reads exit 1
        as a test having failed."""
        missing = tmp_path / "nowhere" / "calc.py"

        rc = mutate.main(["--file", str(missing), "--old", "x * 2", "--new", "x * 3", "--", str(tmp_path)])

        out = capsys.readouterr().out
        assert rc == 2 and "COULD NOT APPLY" in out
        assert "RESULT" not in out and "Traceback" not in out
        assert not missing.parent.exists()

    def test_a_run_that_cannot_collect_is_errored_not_caught(self, mutate, tiny_project, capsys):
        code, pytest_args = tiny_project
        before = code.read_bytes()
        missing = ["--rootdir", str(code.parent), str(code.parent / "nope.py")]
        rc = mutate.main(["--file", str(code), "--old", "x * 2", "--new", "x * 3", "--", *missing])
        assert rc == 1 and "RESULT: ERRORED" in capsys.readouterr().out
        assert code.read_bytes() == before

    def test_a_mutation_that_spans_lines_matches_a_file_with_windows_line_endings(self, mutate, tmp_path, capsys):
        code = tmp_path / "crlf.py"
        code.write_bytes(b"def double(x):\r\n    y = x\r\n    return y * 2\r\n")
        (tmp_path / "test_crlf.py").write_text(
            "from crlf import double\n\n\ndef test_double():\n    assert double(3) == 6\n", encoding="utf-8"
        )
        before = code.read_bytes()
        rc = mutate.main(["--file", str(code), "--old", "y = x\n    return y * 2", "--new", "y = x\n    return y * 3",
                          "--", "--rootdir", str(tmp_path), str(tmp_path / "test_crlf.py")])
        assert rc == 0 and "crlf.py:2" in capsys.readouterr().out
        assert code.read_bytes() == before

    def test_the_summary_is_the_test_run_s_own_line(self, mutate):
        noisy = "warnings summary\n  something.py:1: DeprecationWarning\n-- Docs: https://docs.pytest.org/\n3 failed, 40 passed in 9.07s\n"
        assert mutate.summary_line(noisy, "") == "3 failed, 40 passed in 9.07s"
        assert mutate.summary_line("", "ERROR: not found\n") == "ERROR: not found"
