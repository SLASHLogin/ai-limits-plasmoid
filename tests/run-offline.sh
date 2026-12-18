#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Run the whole suite with outbound network access blocked, so a test that
# would have contacted OpenAI, Anthropic, or GitHub fails instead of quietly
# succeeding against a real account.
#
# Two guards are needed, because the collector reaches the network two ways:
#   sitecustomize.py  blocks AF_INET/AF_INET6 sockets in every Python process,
#                     including the collector subprocesses the tests spawn;
#   bin/gh            shadows the real gh, which is a Go binary and so is not
#                     affected by the Python guard at all.
#   bin/codexbar      same, for the optional CodexBar CLI.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/.." && pwd)"

export PYTHONPATH="$here/nonet${PYTHONPATH:+:$PYTHONPATH}"
export PATH="$here/nonet/bin:$PATH"

# Usage history and the status cache are state the collector writes; keep
# the suite's out of the real ~/.local/state and ~/.cache.
XDG_STATE_HOME="$(mktemp -d)"
XDG_CACHE_HOME="$(mktemp -d)"
export XDG_STATE_HOME XDG_CACHE_HOME
trap 'rm -rf "$XDG_STATE_HOME" "$XDG_CACHE_HOME"' EXIT

status=0
for suite in "$here/test_helper.py" "$here/test_vendor_parsing.py"; do
    echo "== $(basename "$suite")"
    python3 "$suite" || status=1
done

# One test file per provider module, plus the toolkit's own tests.
echo "== providers/"
python3 -m unittest discover -s "$here/providers" -p 'test_*.py' -t "$here/providers" || status=1

echo "== verifying the guard is actually armed"
python3 - <<'PY'
import socket, sys
try:
    socket.create_connection(("example.com", 443), timeout=3)
except OSError as error:
    if type(error).__name__ != "NetworkAccessDenied":
        sys.exit(f"network blocked, but by {type(error).__name__}, not the guard")
    print("   guard armed: outbound sockets refused")
else:
    sys.exit("   GUARD NOT ARMED: an outbound connection succeeded")
PY

if ! command -v gh >/dev/null || gh api copilot_internal/user >/dev/null 2>&1; then
    echo "   GH STUB NOT ARMED: real gh is reachable" >&2
    exit 1
fi
echo "   gh stub armed: Copilot cannot be queried"

if ! command -v codexbar >/dev/null || codexbar usage --format json >/dev/null 2>&1; then
    echo "   CODEXBAR STUB NOT ARMED: a real codexbar is reachable" >&2
    exit 1
fi
echo "   codexbar stub armed: no external CLI is consulted"

exit $status
