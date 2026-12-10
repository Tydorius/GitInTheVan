"""Break one line, confirm a test notices, put the line back.

The testing standard is mutation: a test proves nothing until the code it
guards has been broken and the test has failed. Doing that by hand means
editing a file, running pytest, and remembering to undo. This does the three
steps and always restores the file, byte for byte.

    python testing/remote/mutate.py --file <path> --old <text> --new <text> -- <pytest arguments>

`--old` must occur exactly once in the file, so a mutation is one line and the
output says which. The run is `sys.executable -m pytest` with the arguments
after `--`. After it, the test run's summary line, the tests that failed (so a
line broken by some other test than the one aimed at it can be told apart), and
a verdict:

    CAUGHT     the run failed: a test depends on this line (what you want)
    SURVIVED   the run passed: no test depends on this line
    ERRORED    the run could not collect, or crashed

Exit 0 when caught, 1 when survived or errored, 2 when the mutation could not
be applied, a file that cannot be read included. The file is written back in
every case. Stdlib only, Python 3.10+.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

SUMMARY = re.compile(r"\b(passed|failed|error|errors|no tests ran)\b")
FAILED = re.compile(r"^(FAILED|ERROR) (\S+)")


def summary_line(stdout: str, stderr: str) -> str:
    """The test run's own last word: its summary line, or the last line printed."""
    for text in (stdout, stderr):
        for line in reversed(text.strip().splitlines()):
            if SUMMARY.search(line):
                return line.strip()
    lines = (stdout.strip() or stderr.strip() or "(no output)").splitlines()
    return lines[-1]


def failed_tests(stdout: str) -> list[str]:
    """The ids in pytest's short test summary that failed or errored, in its order.

    Empty when the summary was switched off; the verdict does not depend on it.
    """
    found = []
    for line in stdout.splitlines():
        match = FAILED.match(line)
        if match:
            # " - message" and "file:line:" forms both end the id before a separator.
            found.append(match.group(2).rstrip(":"))
    return found


def _crlf(text: str) -> str:
    """Line endings as a Windows checkout stores them."""
    return text.replace("\r\n", "\n").replace("\n", "\r\n")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0], allow_abbrev=False)
    parser.add_argument("--file", required=True, type=Path)
    parser.add_argument("--old", required=True, help="text that occurs exactly once in the file")
    parser.add_argument("--new", required=True, help="what replaces it")
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    pytest_args = args.pytest_args[1:] if args.pytest_args[:1] == ["--"] else args.pytest_args
    if not pytest_args:
        parser.error("give the pytest arguments after --")

    try:
        original = args.file.read_bytes()
        source = original.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"COULD NOT APPLY: {args.file} cannot be read as text ({exc})")
        return 2
    if "\r\n" in source:
        # A mutation may span lines: match it in the file's own line endings.
        args.old = _crlf(args.old)
        args.new = _crlf(args.new)
    found = source.count(args.old)
    if found != 1:
        print(f"COULD NOT APPLY: --old occurs {found} times in {args.file}; make it more specific")
        return 2
    line = source[: source.index(args.old)].count("\n") + 1
    print(f"mutating {args.file}:{line}")

    try:
        args.file.write_bytes(source.replace(args.old, args.new).encode("utf-8"))
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", *pytest_args], capture_output=True, text=True, errors="replace"
        )
    finally:
        args.file.write_bytes(original)
    restored = args.file.read_bytes() == original

    print(summary_line(proc.stdout, proc.stderr))
    failed = failed_tests(proc.stdout)
    if failed:
        print("failed: " + ", ".join(failed[:12]) + (f" (+{len(failed) - 12} more)" if len(failed) > 12 else ""))
    verdict = {0: "SURVIVED", 1: "CAUGHT"}.get(proc.returncode, "ERRORED")
    print(f"RESULT: {verdict}" + ("" if restored else "  -- THE FILE WAS NOT RESTORED; check it by hand"))
    return {"CAUGHT": 0, "SURVIVED": 1, "ERRORED": 1}[verdict] if restored else 2


if __name__ == "__main__":
    sys.exit(main())
