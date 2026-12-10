# Cross-platform test harness

Provisions a throwaway GitInTheVan install on a target machine, exercises it,
archives the logs, and deletes itself. One command per platform instead of a
manual afternoon.

It deliberately runs the repo's **real** deploy scripts rather than
reimplementing them: the end-user install path is what is being verified, so
anything that diverges here would test the wrong thing.

## Setup

```
cp testing/harness.env.example testing/harness.env
```

Fill in the hosts. `harness.env` is gitignored — it holds machine addresses and
a throwaway admin password.

SSH must already work without a password prompt (`ssh <target> whoami` should
print a username and exit). The harness runs with `BatchMode=yes`, so a missing
key fails fast instead of hanging on a prompt.

The Windows target is special: set `TARGET_WINDOWS=localhost` and no SSH is used
at all — commands run directly on this machine.

## Usage

```
remote-test.bat -env .\testing\harness.env -target linux -branch main up test hold
   ... test by hand from any machine on the network ...
remote-test.bat -env .\testing\harness.env -target linux logs down
```

Or unattended:

```
remote-test.bat -env .\testing\harness.env -target docker -branch main all
```

On macOS/Linux, call `python testing/harness.py` directly with the same
arguments.

| Subcommand | Does |
|---|---|
| `up` | clone at `-branch`, run the real deploy script, start the mock upstream, create the admin user, seed an endpoint, wait for health |
| `test` | run `scripts/flow_test.py` against the instance, then cross-network checks from this machine |
| `upgrade` | archive `-upgrade-to` into `data/gitinthevan.zip` and run the install's own update script with `--auto <port>`, then wait for health. Native targets only; the script that runs is the one on disk in the install, i.e. `-branch`'s |
| `hold` | print the URL and credentials, then wait for Enter |
| `logs` | pull logs into `testing/artifacts/<run-id>/`, redact credentials, scan for problems |
| `down` | stop the instance and delete the run directory |
| `all` | `up test logs down`, no hold |

Subcommands chain and run left to right. Run state is written to
`testing/runs/<run-id>.json`, so `logs` and `down` work from a later session —
they pick the most recent run for the target unless you pass `-run <run-id>`.

| Flag | Meaning |
|---|---|
| `-env` | config file (default `testing/harness.env`) |
| `-target` | `macos`, `linux`, `docker`, or `windows` |
| `-branch` | branch to clone; defaults to `BRANCH` in the config |
| `-upgrade-to` | branch, tag, or commit to archive for `upgrade`; defaults to `BRANCH` |
| `-run` | operate on a specific run id rather than the latest |
| `-replicate` | copy endpoints from the local database instead of using the mock upstream |
| `-jump` | ProxyJump host for this run, overriding the config; `-jump none` connects directly |

### The upgrade step checks the updater's backup

The update scripts back the database up before touching it, and `upgrade`
holds that backup to account. Just before the updater runs it records every
table's row count (read-only, through `remote/db_counts.py` on the install's
own Python); afterwards it reads the newest `data/gitinthevan_backup_*.db` the
updater wrote. A difference fails the run.

Two things it says out loud rather than deciding for you:

- **An empty check.** The database keeps its newest rows in the write-ahead
  log until a checkpoint, and a copy of the main file alone misses them —
  which is what every updater did before 0.53.1 (0.53.0's live test: 76
  migrations in the copy against 79 in the database). When the log held
  nothing un-checkpointed, a complete backup and a main-file copy read the
  same, so a match is reported as proving nothing ("vacuous").
- **An updater that predates the fix.** Provisioning at an old tag to test
  upgrading *from* it is the normal use. Its incomplete backup is a known
  defect, not a regression in what such a run tests, so it is a warning and
  a note in the run record, not a failure.

The same helper checks a real install being updated by hand. Save its
reading before the update and verify it afterwards:

```
python testing/remote/db_counts.py <install root> live > pre-update.json
python testing/remote/db_counts.py <install root> verify pre-update.json
```

`verify` compares the updater's backup with the saved reading (they must
match exactly, because the backup is taken before anything else runs), then
the database as it is now with the backup, and exits non-zero when a row is
missing. The update script that runs is the one already on disk, so the
first update after installing this check is still made by the older script.

### Release helpers, and the rule about them

The hand-run steps of the release procedure (the project rules' standing
release checklist) are commands
in `remote/release_steps.py`, not scripts rebuilt for each release: the
changelog section that becomes a release body, a `data/` snapshot before and
after a full test run, health and the port holder, the manual database backup,
the release zipball against its commit, the Windows updater launched detached,
and every check made after the update. Each is listed with its arguments in the
module's docstring. **Update them in place; never rebuild one by hand**
(maintainer directive, 2026-12-08). A throwaway script is an untested one: the
0.53.2 helpers failed on Python 3.10 the first time they ran.

`remote/mutate.py` serves the testing standard the same way: it breaks one
line, runs the tests and always puts the file back. Both modules are
stdlib-only and run on Python 3.10, and `tests/test_remote_helpers.py` holds
them to that and to every comparison they make.

A mutation tests only the tests it runs. Give it the test aimed at the line,
and when one survives check that selection first: `ERRORED … deselected`
means the `-k` matched nothing, and a test can pass because it never runs the
line broken (Passenger has its own walk, not the shared `side_call`). What is
left after that is a missing test.

A fault found on the helpers' first live use (2026-12-10, publishing 0.54.0):
`notes` wrote the platform's own line endings, so a file saved with `>` on
Windows carried CRLF into the release body, and `notes-verify` reported that
body as not the changelog section — the text was identical. `notes` writes LF
on every platform now, and `notes-verify` sets line endings aside and says
when a body carries CR, so 0.54.0's body verifies as it was published. Its
test runs the command as a real process with its output redirected to a file,
the way the docstring shows it: a function called under pytest writes no line
ending, and could not see the fault.

### The live playtest

`live_playtest.py` is the standing live check, and a check driven by hand
belongs in it as a scenario, not in a script written for the day. It boots a
throwaway server on a free port with a temporary database, and runs numbered
scenarios against it; `--only <n>,<n>` runs some of them.

```
.venv/Scripts/python.exe testing/live_playtest.py                 # all nine; 1-8 need the model server
.venv/Scripts/python.exe testing/live_playtest.py --only 9        # context window; no model server needed
```

Scenario 9 (0.54.0) points its endpoints at an in-process stub that reports
the model it was asked for, so it compares the injection budget with the model
actually sent. Run the copy that sits in the tree being tested: the throwaway
server starts in this file's repository and writes under that tree's `data/`.

### Jump hosts

Set a jump per target rather than globally — a single `SSH_JUMP` would also
route directly reachable machines through the bastion:

```
MACOS_SSH_JUMP=                    # directly reachable, no jump
LINUX_SSH_JUMP=root@10.0.0.1
DOCKER_SSH_JUMP=root@10.0.0.1
```

Precedence is `-jump`, then `<TARGET>_SSH_JUMP`, then `SSH_JUMP`. A
target-specific key that is present but empty means "no jump" — that is how you
opt one target out of a global fallback.

Note that a **port** cannot go in `SSH_OPTS`: that string is shared between
`ssh` and `scp`, which disagree (`ssh -p` is the port, `scp -p` preserves
timestamps). Use a `~/.ssh/config` host alias, which both honour, and which can
carry `ProxyJump` too:

```
Host gitv-linux
    HostName dock-21
    Port 2222
    User linuxuser
    ProxyJump root@10.0.0.1
    IdentityFile ~/.ssh/id_ed25519_gitvlinux
```

Then `TARGET_LINUX=gitv-linux` and no jump setting is needed at all.

Exit codes: `0` pass, `1` a test or log scan failed, `2` harness error
(bad config, unreachable target, provisioning failure).


### Ports

Each target serves on `GITV_PORT`, overridable per target with `<TARGET>_PORT`:

```
GITV_PORT=8100
DOCKER_PORT=8200                   # linux and docker share a host
```

This is not cosmetic. The linux test box is a container running *on* the docker
host, and it publishes its port on that host's network -- so with one global port
the docker target can never start, and compose fails with "port is already allocated".
No teardown clears that, because nothing is stale: both targets genuinely want the
same port on the same machine. The mock upstream sits at the target's port + 99.

## Targets

| Target | Exercises |
|---|---|
| `macos` | `scripts/deploy-macos.sh` |
| `linux` | `scripts/deploy-linux.sh` |
| `docker` | `Dockerfile` + `docker-compose.*.yml`, run **directly on** a Docker host — nothing is nested |
| `windows` | `scripts\deploy-windows.bat`, on this machine |

## The mock upstream

By default the harness starts `testing/remote/mock_upstream.py` on the target — a
stdlib-only OpenAI-compatible stub — and points the seeded endpoint at it.

That is the default for a reason. `Endpoint.api_key` is stored in plaintext
(`app/models/endpoint.py`), so replicating real endpoints copies live billable
credentials onto throwaway machines. The mock also makes runs deterministic,
free, and possible with no internet.

`-replicate` copies your local endpoints when you genuinely need a real provider.
The log archiver redacts credential-shaped strings on the way out, but the keys
still sit in the test instance's database until teardown.

## Safety

Teardown deletes directories, so it is gated four ways. A run directory is
always `<FOLDER>/_gitv-testruns/<run-id>/`, and `down` refuses unless:

1. the path contains `_gitv-testruns`,
2. the path contains its own run id,
3. it is not the configured parent folder, a drive root, `/`, `~`, or `.`,
4. a `.gitv-testrun` marker file exists **on the target** whose contents match
   the run id — checked immediately before removal, so a stale local state file
   cannot aim a delete at the wrong directory.

`testing/artifacts/` is never touched by teardown. Delete archives yourself when
you no longer need them.

## Notes

- The deploy scripts end by running the server in the foreground, so the harness
  backgrounds them and decides readiness by polling `/health` until it answers
  `{"status":"ok"}` twice. One response proves nothing — the updater's
  maintenance page binds the same port and answers every path. The deploy exit
  code is not trusted on its own either: it exits `0` when the port is already
  in use.
- The macOS and Linux update scripts end the same way, so `upgrade` cannot run
  one over SSH in the foreground: the session stays open until the harness
  times out, long after the update has finished (both targets, 2026-11-30).
  `remote/run-updater-posix.sh` backgrounds the script and returns once
  `data/gitv.pid` names a live process other than the server that ran before
  the update. If the script exits first or runs out of time (1800 s), the
  helper stops it and any maintenance page it started, and the step fails with
  the tail of its output.
- `ADMIN_PASSWORD` must satisfy the app's own rules: 8+ characters with at least
  one letter and one digit. The harness checks this before provisioning rather
  than letting `/api/auth/setup` fail with a bare 400.
- `GITV_PORT` defaults to `8100`, off the standard `8000`, so a run cannot
  collide with a real instance on the target.
- For Docker, `flow_test.py` runs from *this* machine rather than on the target:
  `scripts/` is not copied into the image, so there is no in-container copy.
