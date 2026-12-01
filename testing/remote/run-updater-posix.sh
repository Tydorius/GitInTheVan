#!/bin/bash
# Run a throwaway install's own update script on a macOS or Linux target, and
# return once it has restarted the server.
#
# Invoked by testing/harness.py over SSH. The update script is called exactly
# as `up` calls the deploy script: the real one, unmodified.
#
# The update script ends in a foreground `python -m app.main`, so it never
# returns while the server is up. Run over SSH in the foreground it kept the
# session open until the harness gave up -- observed on both posix targets on
# 2026-11-30: every step had completed and the server was healthy, and the
# harness was still waiting. So it is backgrounded like the deploy script,
# and the hand-over is recognised by the server's own pid file naming a live
# process other than the one that ran before the update.
#
# Arguments (all required, positional):
#   $1 run directory       e.g. ~/github/_gitv-testruns/20260818-101500-ab12
#   $2 port                the isolated run port, passed to the update script
#   $3 timeout seconds     how long to wait for the restarted server
#
# Exit 0 once the server has been restarted. Anything else means it was not:
# the update script's own status when it exited early, 124 when it ran out of
# time. Both print the tail of its output. Whatever it left running is
# stopped first: teardown knows neither pid, and a maintenance page left
# holding the port blocks every later run on this machine.
set -u

RUN_DIR="$1"
PORT="$2"
TIMEOUT="$3"

SRC="$RUN_DIR/GitInTheVan"
LOGS="$RUN_DIR/harness-logs"
PID_FILE="$SRC/data/gitv.pid"
MAINT_PID_FILE="$SRC/data/_maintenance.pid"
mkdir -p "$LOGS"

log() { echo "[updater] $*"; }

stop_what_the_updater_started() {
    [ -z "${UPDATER_PID:-}" ] || kill "$UPDATER_PID" 2>/dev/null
    # The update script writes this file when it starts the maintenance page
    # and removes it when it stops the page, and any leftover copy was removed
    # before the launch below -- so a file that exists now was written by this
    # run, and names this run's page.
    mpid=$(cat "$MAINT_PID_FILE" 2>/dev/null || true)
    if [ -n "$mpid" ] && kill -0 "$mpid" 2>/dev/null; then
        kill "$mpid" 2>/dev/null
    fi
    return 0
}

# $1 exit status, $2 reason
fail() {
    stop_what_the_updater_started
    echo "[updater] ERROR: $2" >&2
    echo "--- update script output (tail) ---" >&2
    tail -n 40 "$LOGS/updater.log" 2>/dev/null >&2
    exit "$1"
}

case "$(uname -s)" in
    Darwin) UPDATER="update-macos.sh" ;;
    Linux)  UPDATER="update-linux.sh" ;;
    *)      echo "[updater] ERROR: unsupported platform: $(uname -s)" >&2; exit 1 ;;
esac
if [ ! -f "$SRC/scripts/$UPDATER" ]; then
    echo "[updater] ERROR: no scripts/$UPDATER in $SRC" >&2
    exit 1
fi

# app/main.py writes the pid file at startup. The update script removes it
# when it stops the old server, so "names a live process that is not the old
# one" cannot become true before the server has been restarted -- and cannot
# be satisfied by the old server still running while the update has not
# reached it yet.
OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
rm -f "$MAINT_PID_FILE"

log "running scripts/$UPDATER --auto $PORT (backgrounded; the restarted server is polled below)"
cd "$SRC" || { echo "[updater] ERROR: cannot enter $SRC" >&2; exit 1; }
nohup bash "scripts/$UPDATER" --auto "$PORT" > "$LOGS/updater.log" 2>&1 &
UPDATER_PID=$!
# Teardown stops whatever fronts the server through this file. It named the
# deploy script, which has exited along with the server it was running.
echo "$UPDATER_PID" > "$RUN_DIR/.deploy.pid"

DEADLINE=$(( $(date +%s) + TIMEOUT ))
while [ "$(date +%s)" -lt "$DEADLINE" ]; do
    NEW_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [ -n "$NEW_PID" ] && [ "$NEW_PID" != "$OLD_PID" ] && kill -0 "$NEW_PID" 2>/dev/null; then
        log "server restarted as PID $NEW_PID"
        exit 0
    fi
    if ! kill -0 "$UPDATER_PID" 2>/dev/null; then
        wait "$UPDATER_PID" 2>/dev/null
        fail "$?" "scripts/$UPDATER exited before it restarted the server"
    fi
    sleep 3
done

fail 124 "scripts/$UPDATER did not restart the server within ${TIMEOUT}s"
