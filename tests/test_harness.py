"""Tests for the cross-platform test harness (testing/harness.py).

No network and no SSH: these cover config parsing, the teardown guard, log
redaction/scanning, the line-ending integrity of the shipped scripts, and the
upgrade step's backup gate.

The teardown guard matters most. `down` deletes directories on machines that
hold real work, so every rejection path is asserted here rather than trusted.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HARNESS_PATH = ROOT / "testing" / "harness.py"


def _load_harness():
    """testing/ is not a package, so load by path."""
    spec = importlib.util.spec_from_file_location("gitv_harness", HARNESS_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules["gitv_harness"] = module
    spec.loader.exec_module(module)
    return module


harness = _load_harness()


class TestConfigParsing:
    def test_parses_keys_comments_and_blank_lines(self, tmp_path):
        cfg_file = tmp_path / "h.env"
        cfg_file.write_text(
            "# a comment\n"
            "\n"
            "TARGET_LINUX=root@10.0.2.50\n"
            "LINUX_FOLDER=~/github   # trailing comment\n"
            "ADMIN_PASSWORD=testpassword1\n",
            encoding="utf-8",
        )
        cfg = harness.load_config(cfg_file)

        assert cfg["TARGET_LINUX"] == "root@10.0.2.50"
        assert cfg["LINUX_FOLDER"] == "~/github", "inline comment should be stripped"
        assert cfg["ADMIN_PASSWORD"] == "testpassword1"

    def test_windows_path_with_backslashes_survives(self, tmp_path):
        cfg_file = tmp_path / "h.env"
        cfg_file.write_text("WINDOWS_FOLDER=E:\\github\\_gitv-testing\n", encoding="utf-8")

        assert harness.load_config(cfg_file)["WINDOWS_FOLDER"] == "E:\\github\\_gitv-testing"

    def test_missing_file_names_the_example(self, tmp_path):
        with pytest.raises(harness.HarnessError, match="harness.env.example"):
            harness.load_config(tmp_path / "absent.env")

    def test_blank_target_is_reported_as_disabled(self, tmp_path):
        cfg_file = tmp_path / "h.env"
        cfg_file.write_text("TARGET_LINUX=\nLINUX_FOLDER=~/github\n", encoding="utf-8")
        cfg = harness.load_config(cfg_file)

        with pytest.raises(harness.HarnessError, match="disabled"):
            harness.build_target(cfg, "linux")

    def test_unknown_target_rejected(self):
        with pytest.raises(harness.HarnessError, match="unknown target"):
            harness.build_target({}, "solaris")

    def test_localhost_target_skips_ssh(self):
        cfg = {"TARGET_WINDOWS": "localhost", "WINDOWS_FOLDER": "E:\\github"}
        target = harness.build_target(cfg, "windows")

        assert target.is_local is True
        assert target.kind == "windows"

    def test_shipped_example_config_is_parseable_and_complete(self):
        cfg = harness.load_config(ROOT / "testing" / "harness.env.example")

        for key in ("REPO_URL", "BRANCH", "GITV_PORT", "ADMIN_USER",
                    "ADMIN_PASSWORD", "ARCHIVE_DIR"):
            assert key in cfg, f"{key} missing from harness.env.example"

    def test_example_admin_password_satisfies_the_apps_own_rules(self):
        """A password the app rejects would fail every run at admin creation."""
        from app.services.auth import validate_password_strength

        cfg = harness.load_config(ROOT / "testing" / "harness.env.example")

        assert validate_password_strength(cfg["ADMIN_PASSWORD"]) is None


class TestTeardownGuard:
    """`down` deletes directories. Every refusal path is asserted."""

    def _state(self, run_dir: str, run_id: str = "20260818-101500-1234"):
        return harness.RunState(
            run_id=run_id, target="windows", kind="windows", dest="localhost",
            run_dir=run_dir, branch="main", port=8100, mock_port=8199,
        )

    def _target(self, folder: str = "E:\\github\\_gitv-testing"):
        return harness.TargetSpec(
            name="windows", dest="localhost", folder=folder, kind="windows",
        )

    def test_accepts_a_well_formed_run_directory(self):
        state = self._state("E:\\github\\_gitv-testing\\_gitv-testruns\\20260818-101500-1234")
        harness.assert_safe_to_delete(state, self._target())

    @pytest.mark.parametrize("bad", ["/", "~", ".", ""])
    def test_rejects_root_like_paths(self, bad):
        with pytest.raises(harness.HarnessError, match="root-like"):
            harness.assert_safe_to_delete(self._state(bad), self._target())

    @pytest.mark.parametrize("bad", ["C:\\", "E:/", "D:"])
    def test_rejects_drive_roots(self, bad):
        with pytest.raises(harness.HarnessError, match="drive root"):
            harness.assert_safe_to_delete(self._state(bad), self._target())

    def test_rejects_a_path_outside_the_run_root(self):
        """The nightmare case: a real project directory."""
        state = self._state("E:\\github\\GitInTheVan-Public")
        with pytest.raises(harness.HarnessError, match="_gitv-testruns"):
            harness.assert_safe_to_delete(state, self._target("E:\\github"))

    def test_rejects_the_configured_parent_folder(self):
        folder = "E:\\github\\_gitv-testruns"
        state = self._state(folder)
        with pytest.raises(harness.HarnessError, match="parent folder"):
            harness.assert_safe_to_delete(state, self._target(folder))

    def test_rejects_when_run_id_is_not_in_the_path(self):
        """Guards against a stale state file aiming at another run's directory."""
        state = self._state("E:\\github\\_gitv-testing\\_gitv-testruns\\some-other-run")
        with pytest.raises(harness.HarnessError, match="run id"):
            harness.assert_safe_to_delete(state, self._target())


class TestLogHandling:
    def test_credentials_are_redacted_from_the_archive(self, tmp_path):
        log = tmp_path / "app.log"
        log.write_text(
            'endpoint created with api_key="sk-abcdef1234567890"\n'
            "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9abcdef\n"
            "user key gitv_Ab12Cd34Ef56Gh78\n"
            "this line is fine\n",
            encoding="utf-8",
        )

        count = harness.redact_tree(tmp_path)
        text = log.read_text(encoding="utf-8")

        assert count >= 3
        assert "abcdef1234567890" not in text
        assert "eyJhbGciOiJIUzI1NiJ9abcdef" not in text
        assert "Ab12Cd34Ef56Gh78" not in text
        assert "this line is fine" in text

    def test_scan_reports_problem_lines_only(self, tmp_path):
        (tmp_path / "a.log").write_text(
            "INFO all good\n"
            "ERROR something broke\n"
            "DEBUG noisy\n"
            "Traceback (most recent call last):\n",
            encoding="utf-8",
        )

        hits = harness.scan_tree(tmp_path)

        assert len(hits) == 2
        assert {h[1] for h in hits} == {2, 4}

    def test_clean_logs_produce_no_hits(self, tmp_path):
        (tmp_path / "a.log").write_text("INFO started\nINFO ready\n", encoding="utf-8")

        assert harness.scan_tree(tmp_path) == []


class TestRunState:
    def test_round_trips(self, tmp_path, monkeypatch):
        monkeypatch.setattr(harness, "RUNS_DIR", tmp_path)
        state = harness.RunState(
            run_id="r1", target="linux", kind="posix", dest="root@host",
            run_dir="/root/github/_gitv-testruns/r1", branch="main",
            port=8100, mock_port=8199, commit="abc123",
        )
        state.save()

        loaded = harness.RunState.load("r1")

        assert loaded.commit == "abc123"
        assert loaded.run_dir == state.run_dir

    def test_missing_state_is_an_error(self, tmp_path, monkeypatch):
        monkeypatch.setattr(harness, "RUNS_DIR", tmp_path)
        with pytest.raises(harness.HarnessError, match="no run state"):
            harness.RunState.load("nope")

    def test_latest_picks_the_matching_target(self, tmp_path, monkeypatch):
        monkeypatch.setattr(harness, "RUNS_DIR", tmp_path)
        for run_id, target in (("r1", "linux"), ("r2", "macos")):
            harness.RunState(
                run_id=run_id, target=target, kind="posix", dest="x",
                run_dir=f"/x/_gitv-testruns/{run_id}", branch="main",
                port=8100, mock_port=8199,
            ).save()

        assert harness.RunState.latest("macos").run_id == "r2"


class TestShippedScriptIntegrity:
    """A stray CR inside a .bat silently corrupted a path once already.

    `file` still reported CRLF and the bare-LF count was zero, so neither of
    the obvious checks caught it. This asserts the byte-level property.
    """

    def _script_files(self) -> list[Path]:
        return [
            *(ROOT / "scripts").glob("*.sh"),
            *(ROOT / "scripts").glob("*.bat"),
            *(ROOT / "testing").glob("*.bat"),
            *(ROOT / "testing" / "remote").glob("*.sh"),
        ]

    def test_no_stray_carriage_returns(self):
        offenders = []
        for path in self._script_files():
            text = path.read_bytes().decode("utf-8")
            for i, ch in enumerate(text):
                if ch == "\r" and (i + 1 >= len(text) or text[i + 1] != "\n"):
                    offenders.append(f"{path.name} at offset {i}")
        assert not offenders, f"stray CR (corrupted escape?) in: {offenders}"

    def test_batch_files_are_crlf_and_shell_scripts_are_lf(self):
        for path in self._script_files():
            data = path.read_bytes()
            if path.suffix == ".bat":
                assert b"\r\n" in data, (
                    f"{path.name} must use CRLF -- cmd.exe misparses LF-only .bat "
                    f"files under non-interactive invocation"
                )
            else:
                assert b"\r\n" not in data, f"{path.name} must use LF endings"

    def test_remote_scripts_are_syntactically_valid(self):
        """bash -n on the provisioning scripts, mirroring the deploy-script checks."""
        import shutil
        import subprocess

        bash = shutil.which("bash")
        if not bash:
            pytest.skip("bash unavailable")

        for path in (ROOT / "testing" / "remote").glob("*.sh"):
            proc = subprocess.run([bash, "-n", str(path)], capture_output=True, text=True)
            assert proc.returncode == 0, f"{path.name}: {proc.stderr}"

    def test_harness_and_remote_python_compile(self):
        import py_compile

        targets = [HARNESS_PATH, *(ROOT / "testing" / "remote").glob("*.py")]
        assert len(targets) >= 3, "expected harness plus the remote helpers"
        for path in targets:
            py_compile.compile(str(path), doraise=True)


class TestJumpHostResolution:
    """A single global jump host is wrong on a mixed network.

    Routing a directly reachable machine through a bastion is pointless at
    best and broken at worst, so the jump is resolved per target.
    """

    def test_target_specific_key_wins_over_the_global_default(self):
        cfg = {"SSH_JUMP": "root@bastion", "LINUX_SSH_JUMP": "root@other"}

        assert harness.resolve_jump(cfg, "linux") == "root@other"

    def test_global_default_applies_when_no_specific_key_exists(self):
        cfg = {"SSH_JUMP": "root@bastion"}

        assert harness.resolve_jump(cfg, "docker") == "root@bastion"

    def test_present_but_empty_key_opts_a_target_out(self):
        """The macOS case: reachable directly while others need the bastion."""
        cfg = {"SSH_JUMP": "root@bastion", "MACOS_SSH_JUMP": ""}

        assert harness.resolve_jump(cfg, "macos") == ""

    def test_no_configuration_means_no_jump(self):
        assert harness.resolve_jump({}, "linux") == ""

    def test_cli_override_beats_configuration(self):
        cfg = {"SSH_JUMP": "root@bastion", "LINUX_SSH_JUMP": "root@other"}

        assert harness.resolve_jump(cfg, "linux", "root@cli") == "root@cli"

    @pytest.mark.parametrize("value", ["none", "NONE", " none ", ""])
    def test_cli_none_disables_the_jump(self, value):
        cfg = {"SSH_JUMP": "root@bastion"}

        assert harness.resolve_jump(cfg, "linux", value) == ""

    def test_build_target_attaches_the_resolved_jump(self):
        cfg = {
            "TARGET_LINUX": "linuxuser@dock-21", "LINUX_FOLDER": "~/github",
            "SSH_JUMP": "root@bastion",
        }

        assert harness.build_target(cfg, "linux").jump == "root@bastion"

    def test_transport_passes_the_jump_to_ssh_and_scp(self):
        target = harness.TargetSpec(
            name="linux", dest="linuxuser@dock-21", folder="~/github",
            kind="posix", jump="root@bastion",
        )

        transport = harness.Transport(target, "-o BatchMode=yes")

        assert transport.jump == "root@bastion"
        assert "-J" in transport._ssh_base()
        assert "root@bastion" in transport._ssh_base()

    def test_no_jump_means_no_proxyjump_flag(self):
        target = harness.TargetSpec(
            name="macos", dest="tydorius@host", folder="~/github", kind="posix",
        )

        assert "-J" not in harness.Transport(target, "").ssh_opts
        assert "-J" not in harness.Transport(target, "")._ssh_base()


class TestShellScriptErrorHandling:
    r"""Guards against the `set -e` + `$?` trap.

    `deploy-linux.sh` and `deploy-macos.sh` both ran a bare command and then
    inspected `$?` on the following line. Under `set -e` that line is
    unreachable: a bare command exiting non-zero terminates the shell at once.
    For the port check, non-zero meant "the port is free" -- the normal case on
    a clean machine -- so the script exited silently right after announcing
    that the server was starting, and `app.main` never ran. Neither script had
    ever been executed, so nothing caught it until the harness did.
    """

    def _set_e_scripts(self) -> list[Path]:
        return [
            p for p in (ROOT / "scripts").glob("*.sh")
            if p.read_text(encoding="utf-8").lstrip().startswith("#!/bin/bash\nset -e")
            or "\nset -e\n" in p.read_text(encoding="utf-8")
        ]

    def test_there_are_set_e_scripts_to_check(self):
        assert self._set_e_scripts(), "fixture check: expected set -e shell scripts"

    def test_no_exit_status_tested_after_a_bare_command(self):
        offenders = []
        for path in self._set_e_scripts():
            for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if "[ $? -eq" in line or "[ $? -ne" in line:
                    offenders.append(f"{path.name}:{i}")
        assert not offenders, (
            "Under `set -e` the script dies before $? can be read. Use "
            "`if cmd; then` instead, or capture the status with `cmd || true` "
            "followed immediately by STATUS=$?. Offenders: " + ", ".join(offenders)
        )

    def test_deploy_scripts_start_the_server_on_the_configured_port(self):
        """The port check and the banner both hardcoded 8000.

        The app binds GITV_PORT from .env, so on any non-default install the
        script probed the wrong port and printed a URL that did not work.
        """
        for name in ("deploy-linux.sh", "deploy-macos.sh"):
            text = (ROOT / "scripts" / name).read_text(encoding="utf-8")

            assert 'GITV_PORT=$(grep -E "^GITV_PORT="' in text, (
                f"{name} does not read GITV_PORT from .env"
            )
            assert "connect_ex(('127.0.0.1',8000))" not in text, (
                f"{name} still probes a hardcoded port"
            )
            assert "localhost:8000" not in text, (
                f"{name} still advertises a hardcoded port in its banner"
            )
            assert text.rstrip().endswith("-m app.main"), (
                f"{name} must end by starting the server"
            )


class TestDocumentedCommandIntegrity:
    """A backslash-t escape expanded while editing eats the character after it.

    The harness example pointed at a testing directory that rendered as
    <TAB>esting in both CHANGELOG.md and README.md. The tab is invisible in a
    rendered diff and the path is simply wrong for anyone who copies the
    command. Same failure mode as the stray CR above, in prose not in a script.

    The file list is explicit rather than a glob: a glob also picks up
    untracked local Markdown, which makes the result depend on the developer
    machine and can name a local file in the assertion message.
    """

    DOCS = (
        "README.md",
        "CHANGELOG.md",
        "docs/user-guide.md",
        "docs/examples/map/README.md",
        "testing/README.md",
        "frontend/README.md",
    )

    def test_documented_files_all_exist(self):
        missing = [rel for rel in self.DOCS if not (ROOT / rel).exists()]
        assert not missing, f"listed doc file is gone; update DOCS: {missing}"

    def test_no_literal_tabs_in_documentation(self):
        offenders = []
        for rel in self.DOCS:
            text = (ROOT / rel).read_text(encoding="utf-8")
            for i, line in enumerate(text.splitlines(), 1):
                if chr(9) in line:
                    offenders.append(f"{rel}:{i}")
        assert not offenders, f"literal tab (expanded escape?) in: {offenders}"


class TestPortResolution:
    """Two targets can share a host, so the port cannot be one global value.

    The linux test box is a container running on the docker host and publishes
    its port on that host's network, so `docker` could not bind the same number
    and compose failed with "port is already allocated" -- a structural
    collision no teardown clears.
    """

    def test_target_override_wins(self):
        cfg = {"GITV_PORT": "8100", "DOCKER_PORT": "8200"}
        assert harness.resolve_port(cfg, "docker") == 8200
        assert harness.resolve_port(cfg, "linux") == 8100

    def test_falls_back_to_the_global_port(self):
        assert harness.resolve_port({"GITV_PORT": "8100"}, "docker") == 8100

    def test_empty_override_is_not_treated_as_zero(self):
        """A key left blank must fall back, not resolve to an invalid port."""
        cfg = {"GITV_PORT": "8100", "DOCKER_PORT": ""}
        assert harness.resolve_port(cfg, "docker") == 8100

    def test_default_when_nothing_is_configured(self):
        assert harness.resolve_port({}, "macos") == 8100


class TestUpgradeSubcommand:
    # What the database-counts helper reports for a healthy upgrade: the WAL
    # held rows, and the updater's backup has them.
    COUNTS_LIVE = (
        '{"wal_bytes": 8192, "counts": {"users": 1, "endpoints": 1}, "main_only_counts": {}}\n'
    )
    COUNTS_BACKUP = (
        '{"backup": "data/gitinthevan_backup_20260101_000000.db", '
        '"counts": {"users": 1, "endpoints": 1}, "updater_uses_backup_api": true}\n'
    )

    @staticmethod
    def _transport(commands: list[str], pushed: list[str], live: str | None = None, backup: str | None = None):
        live = live or TestUpgradeSubcommand.COUNTS_LIVE
        backup = backup or TestUpgradeSubcommand.COUNTS_BACKUP

        def answer(cmd: str) -> str:
            if "git archive" in cmd:
                return "UPGRADE_SHA=deadbeef1234\n"
            if "db_counts.py" in cmd:
                return live if cmd.rstrip().endswith(" live") else backup
            return ""

        class FakeTransport:
            def run(self, cmd, check=False, timeout=60):
                commands.append(cmd)
                return type("P", (), {"returncode": 0, "stdout": answer(cmd), "stderr": ""})()

            def push(self, local, remote):
                pushed.append(remote)

        return FakeTransport()

    @staticmethod
    def _windows_state(tmp_path):
        win = harness.TargetSpec(name="windows", dest="localhost", folder=str(tmp_path), kind="windows")
        state = harness.RunState(
            run_id="r-win-upg", target="windows", kind="windows", dest="localhost",
            run_dir=str(tmp_path / "_gitv-testruns" / "r-win-upg"),
            branch="v0.45.2", port=8142, mock_port=8199,
        )
        return win, state

    def test_resolves_updater_script_per_target(self):
        win = harness.TargetSpec(name="windows", dest="localhost", folder="E:\\t", kind="windows")
        mac = harness.TargetSpec(name="macos", dest="m", folder="~/t", kind="posix")
        lin = harness.TargetSpec(name="linux", dest="l", folder="~/t", kind="posix")
        assert harness._resolve_updater_script(win) == "scripts\\update-windows.bat"
        assert harness._resolve_updater_script(mac) == "scripts/update-macos.sh"
        assert harness._resolve_updater_script(lin) == "scripts/update-linux.sh"

    def test_rejects_docker_target(self):
        docker = harness.TargetSpec(name="docker", dest="d", folder="~/t", kind="docker")
        state = harness.RunState(
            run_id="r1", target="docker", kind="docker", dest="d",
            run_dir="/tmp/_gitv-testruns/r1", branch="v0.45.2", port=8200, mock_port=8299,
        )
        with pytest.raises(harness.HarnessError, match="native targets"):
            harness.cmd_upgrade({}, docker, None, state, type("A", (), {"upgrade_to": "main"})())

    def test_windows_upgrade_passes_isolated_port_explicitly(self, monkeypatch, tmp_path):
        win, state = self._windows_state(tmp_path)
        monkeypatch.setattr(harness, "RUNS_DIR", tmp_path / "runs")
        monkeypatch.setattr(harness, "wait_healthy", lambda base, timeout=300: True)

        commands: list[str] = []
        pushed: list[str] = []
        transport = self._transport(commands, pushed)

        args = type("A", (), {"upgrade_to": "v0.46.1"})()
        harness.cmd_upgrade({"BRANCH": "main"}, win, transport, state, args)

        assert any("git archive" in c and "data\\gitinthevan.zip" in c for c in commands)
        assert any("update-windows.bat\" --auto 8142" in c for c in commands)
        assert state.commit == "deadbeef1234"
        assert "upgraded to v0.46.1" in state.notes
        # The backup gate ran: its helper reached the run directory, was asked
        # for the database before the updater and for the backup after it.
        assert any(p.replace("\\", "/").endswith("/db_counts.py") for p in pushed)
        counts_commands = [c for c in commands if "db_counts.py" in c]
        assert [c.rstrip()[-1] for c in counts_commands] == ["e", "p"]
        updater_at = next(i for i, c in enumerate(commands) if "update-windows.bat" in c)
        assert counts_commands[0] in commands[:updater_at] and counts_commands[1] in commands[updater_at:]
        assert "updater backup complete" in state.notes

    def test_an_incomplete_backup_from_a_fixed_updater_fails_the_upgrade(self, monkeypatch, tmp_path):
        win, state = self._windows_state(tmp_path)
        monkeypatch.setattr(harness, "RUNS_DIR", tmp_path / "runs")
        monkeypatch.setattr(harness, "wait_healthy", lambda base, timeout=300: True)
        short = (
            '{"backup": "data/gitinthevan_backup_20260101_000000.db", '
            '"counts": {"users": 1}, "updater_uses_backup_api": true}\n'
        )
        commands: list[str] = []
        transport = self._transport(commands, [], backup=short)

        args = type("A", (), {"upgrade_to": "main"})()
        with pytest.raises(harness.HarnessError, match="NOT a complete copy.*endpoints: 1 -> 0"):
            harness.cmd_upgrade({"BRANCH": "main"}, win, transport, state, args)
        assert "upgraded to main" not in state.notes, "a failed gate must not record a completed upgrade"

    def test_an_incomplete_backup_from_an_updater_that_predates_the_fix_is_only_a_warning(
        self, monkeypatch, tmp_path
    ):
        win, state = self._windows_state(tmp_path)
        monkeypatch.setattr(harness, "RUNS_DIR", tmp_path / "runs")
        monkeypatch.setattr(harness, "wait_healthy", lambda base, timeout=300: True)
        short = (
            '{"backup": "data/gitinthevan_backup_20260101_000000.db", '
            '"counts": {"users": 1}, "updater_uses_backup_api": false}\n'
        )
        commands: list[str] = []
        transport = self._transport(commands, [], backup=short)

        args = type("A", (), {"upgrade_to": "main"})()
        harness.cmd_upgrade({"BRANCH": "main"}, win, transport, state, args)
        assert any("updater backup incomplete" in n and "endpoints: 1 -> 0" in n for n in state.notes)
        assert "upgraded to main" in state.notes

    def test_counts_the_harness_could_not_read_fail_the_upgrade(self, monkeypatch, tmp_path):
        win, state = self._windows_state(tmp_path)
        monkeypatch.setattr(harness, "RUNS_DIR", tmp_path / "runs")
        monkeypatch.setattr(harness, "wait_healthy", lambda base, timeout=300: True)

        class DeafTransport:
            def run(self, cmd, check=False, timeout=60):
                return type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})()

            def push(self, local, remote):
                pass

        args = type("A", (), {"upgrade_to": "main"})()
        with pytest.raises(harness.HarnessError, match="could not read the live database counts"):
            harness.cmd_upgrade({"BRANCH": "main"}, win, DeafTransport(), state, args)

    # ---- posix targets ----

    @staticmethod
    def _posix_state(name: str):
        target = harness.TargetSpec(name=name, dest="box", folder="~/github", kind="posix")
        state = harness.RunState(
            run_id=f"r-{name}-upg", target=name, kind="posix", dest="box",
            run_dir=f"/home/tester/github/_gitv-testruns/r-{name}-upg",
            branch="main", port=8100, mock_port=8199,
        )
        return target, state

    @pytest.mark.parametrize("name", ["linux", "macos"])
    def test_posix_upgrade_never_runs_the_update_script_in_the_foreground(self, monkeypatch, tmp_path, name):
        """The posix update scripts end in a foreground server.

        Run over SSH in the foreground they never return. On 2026-11-30 both
        targets finished every step and restarted the server, and the harness
        sat on the open session until it timed out. The remote helper
        backgrounds the script and reports the restart instead.
        """
        target, state = self._posix_state(name)
        monkeypatch.setattr(harness, "RUNS_DIR", tmp_path / "runs")
        monkeypatch.setattr(harness, "wait_healthy", lambda base, timeout=300: True)

        commands: list[str] = []
        pushed: list[str] = []
        harness.cmd_upgrade(
            {"BRANCH": "main"}, target, self._transport(commands, pushed), state,
            type("A", (), {"upgrade_to": "main"})(),
        )

        helper = f"{state.run_dir}/run-updater-posix.sh"
        assert helper in pushed, "the helper must reach the run directory"
        script = f"update-{name}.sh"
        assert all(script not in c for c in commands), (
            f"the update script was invoked directly: {next(c for c in commands if script in c)}"
        )
        runs = [c for c in commands if helper in c]
        assert runs == [f"bash {helper} {state.run_dir} {state.port} 1800"], runs
        assert pushed.index(helper) < commands.index(runs[0]), "the helper must be on the target before it is run"
        # Teardown stops the restarted server through this file, so it has to be
        # refreshed from the pid the new server wrote, after the helper returned.
        refresh = next(i for i, c in enumerate(commands) if ".server.pid" in c and "gitv.pid" in c)
        assert refresh > commands.index(runs[0])
        assert "upgraded to main" in state.notes

    def test_a_posix_update_script_that_never_restarted_the_server_fails_the_upgrade(self, monkeypatch, tmp_path):
        target, state = self._posix_state("linux")
        monkeypatch.setattr(harness, "RUNS_DIR", tmp_path / "runs")
        monkeypatch.setattr(harness, "wait_healthy", lambda base, timeout=300: True)
        inner = self._transport([], [])

        def run(cmd, check=False, timeout=60):
            if "run-updater-posix.sh" in cmd:
                return type("P", (), {"returncode": 124, "stdout": "", "stderr": "did not restart the server"})()
            return inner.run(cmd, check=check, timeout=timeout)

        transport = type("T", (), {"run": staticmethod(run), "push": inner.push})()
        args = type("A", (), {"upgrade_to": "main"})()
        with pytest.raises(harness.HarnessError, match=r"(?s)updater script exited 124 on linux.*did not restart"):
            harness.cmd_upgrade({"BRANCH": "main"}, target, transport, state, args)
        assert "upgraded to main" not in state.notes


class TestUpdaterBackupGate:
    """The pure half of the upgrade step's backup check."""

    @staticmethod
    def _state():
        return harness.RunState(
            run_id="r-gate", target="linux", kind="posix", dest="l",
            run_dir="/tmp/_gitv-testruns/r-gate", branch="v0.52.0", port=8100, mock_port=8199,
        )

    @staticmethod
    def _reference(wal_held: bool = True) -> dict:
        whole = {"users": 1, "endpoints": 3}
        return {
            "wal_bytes": 4096, "counts": whole,
            "main_only_counts": {"users": 1, "endpoints": 1} if wal_held else dict(whole),
        }

    @staticmethod
    def _backup(endpoints: int, fixed_updater: bool = True) -> dict:
        return {"backup": "x.db", "counts": {"users": 1, "endpoints": endpoints},
                "updater_uses_backup_api": fixed_updater}

    def test_tables_are_compared_by_count_in_both_directions(self):
        assert harness.count_differences(
            {"a": 1, "b": 2, "gone": 5}, {"a": 1, "b": 1, "new": 7},
        ) == ["b: 2 -> 1", "gone: 5 -> 0", "new: 0 -> 7"]
        assert harness.count_differences({"a": 1}, {"a": 1}) == []

    def test_a_complete_backup_passes_and_is_recorded_as_a_real_check(self):
        state = self._state()
        assert harness.check_updater_backup(state, self._reference(), self._backup(3)) is True
        assert state.notes == ["updater backup complete"]

    def test_a_backup_missing_the_wal_rows_fails_the_gate(self):
        state = self._state()
        with pytest.raises(harness.HarnessError, match=r"NOT a complete copy.*endpoints: 3 -> 1"):
            harness.check_updater_backup(state, self._reference(), self._backup(1))

    def test_an_updater_that_predates_the_fix_warns_instead_of_failing(self):
        """Provisioning at an old tag to test upgrading FROM it is the normal
        use; its updater's incomplete backup is the known defect, not a
        regression in what such a run tests."""
        state = self._state()
        result = harness.check_updater_backup(state, self._reference(), self._backup(1, fixed_updater=False))
        assert result is True
        assert any("incomplete" in n and "endpoints: 3 -> 1" in n for n in state.notes)

    def test_a_match_proves_nothing_when_the_wal_held_nothing_and_says_so(self):
        state = self._state()
        result = harness.check_updater_backup(state, self._reference(wal_held=False), self._backup(3))
        assert result is False
        assert state.notes == ["updater backup matches (vacuous: nothing in the WAL)"]

    @pytest.mark.parametrize("proc", [
        {"returncode": 1, "stdout": "", "stderr": "boom"},
        {"returncode": 0, "stdout": "", "stderr": ""},
        {"returncode": 0, "stdout": '{"error": "no database at data/gitinthevan.db"}', "stderr": ""},
    ])
    def test_counts_that_cannot_be_read_are_an_error_not_a_pass(self, proc):
        target = harness.TargetSpec(name="linux", dest="l", folder="~/t", kind="posix")

        class DeadTransport:
            def run(self, cmd, check=False, timeout=60):
                return type("P", (), proc)()

        with pytest.raises(harness.HarnessError, match="database counts"):
            harness.read_db_counts(DeadTransport(), target, self._state(), "/x/GitInTheVan", "live")

    def test_the_helper_runs_on_each_target_with_the_installs_own_python_and_quoted_paths(self):
        posix = harness.TargetSpec(name="linux", dest="l", folder="~/t", kind="posix")
        assert harness.db_counts_command(posix, "/r/run dir", "/r/run dir/GitInTheVan", "live") == (
            "'/r/run dir/GitInTheVan/.venv/bin/python' '/r/run dir/db_counts.py' "
            "'/r/run dir/GitInTheVan' live"
        )
        windows = harness.TargetSpec(name="windows", dest="localhost", folder="E:\\t", kind="windows")
        assert harness.db_counts_command(windows, "E:/r/x", "E:/r/x/GitInTheVan", "backup") == (
            "& 'E:\\r\\x\\GitInTheVan\\.venv\\Scripts\\python.exe' 'E:\\r\\x\\db_counts.py' "
            "'E:\\r\\x\\GitInTheVan' backup"
        )


class TestUpdaterHandover:
    """The remote helper that runs an update script on a posix target, for real.

    testing/remote/run-updater-posix.sh is run by bash against a stand-in
    install whose update script has the shape of the real one at the point
    that decides each outcome. Everything happens inside one shell: the
    stand-in processes are started, checked on and stopped by the same bash,
    because Git Bash numbers processes differently from Windows, so a pid
    Python started could not be checked on from the shell.
    """

    HELPER = ROOT / "testing" / "remote" / "run-updater-posix.sh"
    # Longer than any test; short enough that a stand-in the helper failed to
    # stop is gone on its own soon after.
    FOREVER = "sleep 60"

    # One upgrade through the real helper. Prints what it left behind as
    # KEY=VALUE lines; every stand-in process is stopped on exit.
    DRIVER = """#!/bin/bash
tmp='<<TMP>>'
command -v cygpath >/dev/null 2>&1 && tmp=$(cygpath -u "$tmp")
run_dir="$tmp/run"
mkdir -p "$run_dir/GitInTheVan/scripts" "$run_dir/GitInTheVan/data"
cat > "$run_dir/GitInTheVan/scripts/update-linux.sh" <<'STANDIN'
<<UPDATER>>
STANDIN
# The helper picks the update script by `uname -s`.
mkdir -p "$tmp/bin"
printf '#!/bin/bash\\necho Linux\\n' > "$tmp/bin/uname"
chmod +x "$tmp/bin/uname"
export PATH="$tmp/bin:$PATH"

pid_file="$run_dir/GitInTheVan/data/gitv.pid"
maint_pid_file="$run_dir/GitInTheVan/data/_maintenance.pid"
OLD=""; NEW=""; BYSTANDER=""
cleanup() {
    for p in "$OLD" "$NEW" "$BYSTANDER" $(cat "$run_dir/.deploy.pid" 2>/dev/null); do
        kill "$p" 2>/dev/null
    done
}
trap cleanup EXIT

# The server provisioning left running: alive, and named in the pid file.
<<FOREVER>> &
OLD=$!
echo "$OLD" > "$pid_file"
<<SETUP>>

start=$(date +%s)
bash '<<HELPER>>' "$run_dir" 8100 <<TIMEOUT>> >"$tmp/out.txt" 2>"$tmp/err.txt"
rc=$?
end=$(date +%s)
# A kill is a request: let anything the helper stopped be gone before asking.
sleep 1

alive() { if [ -n "$1" ] && kill -0 "$1" 2>/dev/null; then echo yes; else echo no; fi; }
NEW=$(cat "$pid_file" 2>/dev/null)
UPDATER=$(cat "$run_dir/.deploy.pid" 2>/dev/null)

echo "RC=$rc"
echo "SECONDS=$((end - start))"
echo "OLD_ALIVE=$(alive "$OLD")"
echo "NEW_IS_OLD=$([ "$NEW" = "$OLD" ] && echo yes || echo no)"
echo "NEW_ALIVE=$(alive "$NEW")"
echo "UPDATER_ALIVE=$(alive "$UPDATER")"
<<REPORT>>
echo "--- helper stdout"
cat "$tmp/out.txt"
echo "--- helper stderr"
cat "$tmp/err.txt"
exit $rc
"""

    # Stand-ins: the shape of the real script at the point that decides one
    # outcome. None of them `exec`s what blocks them, because neither does the
    # real one: it waits on a foreground child, and so stays the child's
    # parent. (Under Git Bash an `exec` is emulated, and a kill that lands
    # during one is lost -- which made a mutation survive one round in three.)
    RESTARTED = """#!/bin/bash
# The real script's tail: the old server's pid file goes, the new server is
# started, and the script then blocks for the whole of its lifetime.
rm -f data/gitv.pid
sleep 60 &
echo $! > data/gitv.pid
sleep 60
"""

    EXITED_EARLY = """#!/bin/bash
echo "[2/6] Installing dependencies..."
echo "ERROR: pip install failed (stand-in)" >&2
exit 3
"""

    NEVER_RESTARTED = """#!/bin/bash
# Still on an early step: the old server is untouched, and so is its pid file.
sleep 60
"""

    PAGE_LEFT_BEHIND = """#!/bin/bash
# The maintenance page is started early and outlives a script that dies.
sleep 60 &
echo $! > data/_maintenance.pid
exit 3
"""

    # A pid file left by some earlier run, naming a process that has nothing
    # to do with this one.
    STALE_PAGE_FILE = """sleep 60 &
BYSTANDER=$!
echo "$BYSTANDER" > "$maint_pid_file"
"""

    BYSTANDER_REPORT = """echo "BYSTANDER_ALIVE=$(alive "$BYSTANDER")"
echo "MAINT_ALIVE=$(alive "$(cat "$maint_pid_file" 2>/dev/null)")"
"""

    @classmethod
    def _drive(cls, tmp_path: Path, updater: str, *, timeout: int = 60,
               setup: str = "", report: str = "") -> dict:
        driver = (
            cls.DRIVER
            .replace("<<TMP>>", tmp_path.as_posix())
            .replace("<<UPDATER>>", updater.strip("\n"))
            .replace("<<HELPER>>", cls.HELPER.as_posix())
            .replace("<<FOREVER>>", cls.FOREVER)
            .replace("<<TIMEOUT>>", str(timeout))
            .replace("<<SETUP>>", setup.strip("\n"))
            .replace("<<REPORT>>", report.strip("\n"))
        )
        path = tmp_path / "drive.sh"
        path.write_text(driver, encoding="utf-8", newline="\n")
        bash = shutil.which("bash")
        if not bash:
            pytest.skip("bash unavailable")
        proc = subprocess.run([bash, path.as_posix()], capture_output=True, text=True, timeout=180)

        facts = {}
        reported = proc.stdout.split("--- helper stdout", 1)[0]
        for line in reported.splitlines():
            key, sep, value = line.partition("=")
            assert sep, f"the driver did not get as far as reporting: {proc.stdout!r} {proc.stderr!r}"
            facts[key] = value
        facts["rc"] = str(proc.returncode)
        return facts

    def test_it_returns_once_the_server_has_been_restarted(self, tmp_path):
        facts = self._drive(tmp_path, self.RESTARTED)

        assert facts["rc"] == "0"
        assert facts["NEW_IS_OLD"] == "no" and facts["NEW_ALIVE"] == "yes"
        # The update script fronts the restarted server, as the deploy script
        # did the first one, and teardown stops the server through this file.
        assert facts["UPDATER_ALIVE"] == "yes", "the helper must not stop a script that succeeded"
        assert facts["OLD_ALIVE"] == "yes"

    def test_a_script_that_exits_early_is_reported_with_its_own_status(self, tmp_path):
        """And a stale maintenance pid file is not acted on.

        The file may be left by an earlier run. It is removed before the
        launch, so one that exists afterwards was written by this run; without
        that the helper would kill whatever process the stale file named.
        """
        facts = self._drive(
            tmp_path, self.EXITED_EARLY, setup=self.STALE_PAGE_FILE, report=self.BYSTANDER_REPORT,
        )

        assert facts["rc"] == "3", facts
        assert facts["OLD_ALIVE"] == "yes" and facts["NEW_IS_OLD"] == "yes"
        assert facts["UPDATER_ALIVE"] == "no"
        assert facts["BYSTANDER_ALIVE"] == "yes", "a process named by a stale pid file was killed"

    def test_the_old_server_still_running_is_not_mistaken_for_the_restart(self, tmp_path):
        """Until the update reaches the old server, its pid file is still true.

        A helper that took "the pid file names a live process" as the
        hand-over would return while the update had hardly begun, and the
        harness would then read the old server's pid into `.server.pid` and
        judge the backup before one existed.
        """
        facts = self._drive(tmp_path, self.NEVER_RESTARTED, timeout=4)

        assert facts["rc"] == "124", facts
        assert int(facts["SECONDS"]) >= 4, "it gave up before the timeout rather than waiting"
        assert facts["UPDATER_ALIVE"] == "no", "a script that ran out of time must be stopped"
        assert facts["OLD_ALIVE"] == "yes"

    def test_a_maintenance_page_left_holding_the_port_is_stopped(self, tmp_path):
        """Teardown knows neither pid, and the page would hold the run port
        for every later run on the machine."""
        facts = self._drive(tmp_path, self.PAGE_LEFT_BEHIND, report=self.BYSTANDER_REPORT)

        assert facts["rc"] == "3", facts
        assert facts["MAINT_ALIVE"] == "no"

    @pytest.mark.parametrize("name", ["linux", "macos"])
    def test_the_real_update_scripts_keep_what_the_helper_relies_on(self, name):
        text = (ROOT / "scripts" / f"update-{name}.sh").read_text(encoding="utf-8")

        # The old server's pid file goes when the server is stopped, so the
        # file cannot name a live process again before the new server writes it.
        assert 'rm -f "$GITV_ROOT/data/gitv.pid"' in text
        # And the script blocks for the server's lifetime, which is why it
        # cannot be run in the foreground at all.
        assert text.rstrip().endswith('-m app.main >> "$GITV_ROOT/data/logs/server-stdout.log" 2>&1'), (
            f"update-{name}.sh no longer ends by running the server in the foreground; the "
            "helper's way of running it may no longer be needed, or no longer right"
        )


class TestDbCountsHelper:
    """The instrument the gate relies on, run for real against a database
    whose newest rows exist only in the write-ahead log."""

    OLD, NEW = 12, 28

    @staticmethod
    def _install(tmp_path: Path):
        """A WAL database with un-checkpointed rows, and a connection held
        open as a running server would hold it (closing the last connection
        checkpoints the WAL away)."""
        data = tmp_path / "data"
        data.mkdir()
        db = data / "gitinthevan.db"
        server = sqlite3.connect(db)
        server.execute("PRAGMA journal_mode=WAL")
        server.execute("CREATE TABLE probe (n INTEGER)")
        server.executemany("INSERT INTO probe VALUES (?)", [(i,) for i in range(TestDbCountsHelper.OLD)])
        server.commit()
        server.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        server.execute("PRAGMA wal_autocheckpoint=0")
        server.executemany(
            "INSERT INTO probe VALUES (?)",
            [(i,) for i in range(TestDbCountsHelper.OLD, TestDbCountsHelper.OLD + TestDbCountsHelper.NEW)],
        )
        server.commit()
        return db, server

    @staticmethod
    def _run(root: Path, mode: str):
        helper = ROOT / "testing" / "remote" / "db_counts.py"
        proc = subprocess.run(
            [sys.executable, str(helper), str(root), mode], capture_output=True, text=True, timeout=120,
        )
        lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("{")]
        return proc, (json.loads(lines[-1]) if lines else None)

    def test_live_mode_reports_the_whole_database_and_what_a_main_file_copy_would_hold(self, tmp_path):
        db, server = self._install(tmp_path)
        try:
            proc, report = self._run(tmp_path, "live")
            # Read the directory while the server connection is still open:
            # closing the last connection checkpoints the WAL away, which
            # would hide whether the helper left its scratch copy behind.
            left_behind = sorted(p.name for p in (tmp_path / "data").iterdir())
        finally:
            server.close()

        assert proc.returncode == 0, proc.stderr
        assert report["counts"] == {"probe": self.OLD + self.NEW}
        assert report["main_only_counts"] == {"probe": self.OLD}
        assert report["wal_bytes"] > 0
        # Its scratch copy is gone; only the database and its own files remain.
        assert left_behind == sorted(p.name for p in [db, Path(str(db) + "-wal"), Path(str(db) + "-shm")])

    def test_backup_mode_reads_the_newest_backup_and_judges_the_updater(self, tmp_path):
        db, server = self._install(tmp_path)
        try:
            data = tmp_path / "data"
            complete = data / "gitinthevan_backup_20260101_000000.db"
            con = sqlite3.connect(db)
            dst = sqlite3.connect(str(complete))
            con.backup(dst)
            dst.close()
            con.close()
            main_only = data / "gitinthevan_backup_20260102_000000.db"   # the newer, old-style one
            shutil.copyfile(db, main_only)
            scripts = tmp_path / "scripts"
            scripts.mkdir()
            updater = scripts / "update-linux.sh"

            updater.write_text("cp data/gitinthevan.db backup.db\n")
            _, old_style = self._run(tmp_path, "backup")
            updater.write_text('python -c "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); '
                               'd=sqlite3.connect(sys.argv[2]); s.backup(d); d.close(); s.close()"\n')
            _, fixed = self._run(tmp_path, "backup")
        finally:
            server.close()

        # Newest by name, which is the main-file-only copy: it reads as a
        # valid database missing the WAL's rows.
        assert old_style["backup"].endswith("gitinthevan_backup_20260102_000000.db")
        assert old_style["counts"] == {"probe": self.OLD}
        assert old_style["updater_uses_backup_api"] is False
        assert fixed["updater_uses_backup_api"] is True

    def test_nothing_to_report_is_an_error_not_an_empty_answer(self, tmp_path):
        proc, report = self._run(tmp_path, "live")
        assert proc.returncode == 1
        assert "error" in report

        proc, report = self._run(tmp_path, "backup")
        assert proc.returncode == 1
        assert "error" in report

    # ---- verify: the release procedure's check on a real install ----

    @staticmethod
    def _verify(root: Path, reference: Path):
        helper = ROOT / "testing" / "remote" / "db_counts.py"
        return subprocess.run(
            [sys.executable, str(helper), str(root), "verify", str(reference)],
            capture_output=True, text=True, timeout=120,
        )

    def _upgraded_install(self, tmp_path: Path, *, complete: bool, extra: str = ""):
        """A database with a few more tables than `probe`, a saved reference
        taken before the update, and the update's backup on disk.

        `complete` is whether the update script backs up through the backup
        API (as since 0.53.1) or copies the main file (as before). Returns
        the open server connection, so the test can keep writing.
        """
        db, server = self._install(tmp_path)
        for statement in (s.strip() for s in extra.split(";") if s.strip()):
            server.execute(statement)
        server.commit()
        _, report = self._run(tmp_path, "live")
        reference = tmp_path / "reference.json"
        reference.write_text(json.dumps(report), encoding="utf-8")

        data = tmp_path / "data"
        backup = data / "gitinthevan_backup_20260101_000000.db"
        if complete:
            src = sqlite3.connect(db)
            dst = sqlite3.connect(str(backup))
            src.backup(dst)
            dst.close()
            src.close()
        else:
            shutil.copyfile(db, backup)
        scripts = tmp_path / "scripts"
        scripts.mkdir(exist_ok=True)
        (scripts / "update-linux.sh").write_text(
            "s.backup(d)\n" if complete else "cp data/gitinthevan.db backup.db\n", encoding="utf-8",
        )
        return server, reference

    def test_verify_reports_a_backup_that_lost_rows_and_names_the_old_updater(self, tmp_path):
        """What a pre-0.53.1 update script leaves behind on an install whose
        newest rows are still in the write-ahead log."""
        server, reference = self._upgraded_install(tmp_path, complete=False)
        try:
            proc = self._verify(tmp_path, reference)
        finally:
            server.close()

        assert proc.returncode == 1, proc.stdout + proc.stderr
        assert "ROWS MISSING FROM THE BACKUP -- probe: 40 -> 12" in proc.stdout
        assert "predates 0.53.1" in proc.stdout
        assert "it held un-checkpointed rows" in proc.stdout
        assert proc.stdout.rstrip().endswith("RESULT: LOSS -- find it before calling the release done")

    def test_verify_passes_a_complete_backup_and_explains_what_came_after(self, tmp_path):
        extra = (
            "CREATE TABLE _migrations (name TEXT); INSERT INTO _migrations VALUES ('001'),('002'),('003');"
            "CREATE TABLE audit_logs (id INTEGER);"
        )
        server, reference = self._upgraded_install(tmp_path, complete=True, extra=extra)
        try:
            # What an upgrade with one migration, and a server starting
            # afterwards, write: nothing removed, a few rows added.
            server.execute("INSERT INTO _migrations VALUES ('004')")
            server.execute("INSERT INTO audit_logs VALUES (1), (2)")
            server.commit()
            proc = self._verify(tmp_path, reference)
        finally:
            server.close()

        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "through SQLite's backup API" in proc.stdout
        assert "backup vs database before the update: identical across 3 table(s)" in proc.stdout
        assert "_migrations: 3 -> 4 (this release's migrations)" in proc.stdout
        assert "audit_logs: 0 -> 2 (rows added since)" in proc.stdout
        assert proc.stdout.rstrip().endswith("RESULT: OK")

    def test_verify_fails_when_rows_vanish_unless_the_retention_cap_removed_them(self, tmp_path):
        extra = "CREATE TABLE llm_call_metrics (id INTEGER); INSERT INTO llm_call_metrics VALUES (1),(2),(3);"
        server, reference = self._upgraded_install(tmp_path, complete=True, extra=extra)
        try:
            server.execute("DELETE FROM llm_call_metrics WHERE id = 3")
            server.commit()
            pruned = self._verify(tmp_path, reference)
            server.execute("DELETE FROM probe WHERE n < 5")
            server.commit()
            lost = self._verify(tmp_path, reference)
        finally:
            server.close()

        assert pruned.returncode == 0, pruned.stdout
        assert "llm_call_metrics: 3 -> 2 (rows the retention cap removed)" in pruned.stdout

        assert lost.returncode == 1
        assert "probe: 40 -> 35 (ROWS GONE SINCE THE BACKUP)" in lost.stdout

    def test_verify_says_when_nothing_was_in_the_log_so_the_check_proves_nothing(self, tmp_path):
        """A database with nothing un-checkpointed: a main-file copy is
        complete too, so a match is not evidence. The report says so."""
        db, server = self._install(tmp_path)
        server.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        server.commit()
        server.close()
        _, report = self._run(tmp_path, "live")
        reference = tmp_path / "reference.json"
        reference.write_text(json.dumps(report), encoding="utf-8")
        shutil.copyfile(db, tmp_path / "data" / "gitinthevan_backup_20260101_000000.db")
        (tmp_path / "scripts").mkdir()
        (tmp_path / "scripts" / "update-linux.sh").write_text("cp x y\n", encoding="utf-8")

        proc = self._verify(tmp_path, reference)

        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "cannot tell the two apart" in proc.stdout
        assert "RESULT: OK" in proc.stdout

    def test_verify_needs_a_reference_it_can_read(self, tmp_path):
        assert self._verify(tmp_path, tmp_path / "absent.json").returncode == 2

        junk = tmp_path / "junk.txt"
        junk.write_text("not json\n", encoding="utf-8")
        proc = self._verify(tmp_path, junk)
        assert proc.returncode == 2
        assert "not this script's `live` output" in proc.stderr
