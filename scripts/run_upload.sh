#!/usr/bin/env bash
# Run an upload command and keep its output where it can be read.
#
# The Actions run log is not always reachable afterwards, and a failure that
# cannot be read is a failure that cannot be fixed. This wrapper keeps the
# output of a failed run inside the repository, so the next person (or the
# next agent) sees the traceback without hunting through the Actions UI.
#
# Usage:
#   bash scripts/run_upload.sh python -m shorts_engine.auto_chat_upload --privacy public
#
# On success the error file is removed. On failure it is written to
# $ERROR_FILE (default: shorts_engine/last_run_error.txt) and the original
# exit code is returned.

set -uo pipefail

TARGET="${ERROR_FILE:-shorts_engine/last_run_error.txt}"
OUTPUT="$(mktemp)"
trap 'rm -f "$OUTPUT"' EXIT

"$@" > "$OUTPUT" 2>&1
status=$?

# The output is echoed so the run log still shows the progress.
cat "$OUTPUT"

if [ "$status" -ne 0 ]; then
  mkdir -p "$(dirname "$TARGET")"
  # Never let a credential reach the repository: the command line is scrubbed
  # just like the output.
  command_line="$(printf '%s' "$*" | sed -E \
    -e 's/("refresh_token"[[:space:]]*:[[:space:]]*")[^"]*"/\1***"/g' \
    -e 's/ya29\.[A-Za-z0-9._-]+/ya29.***/g')"
  {
    echo "# command: $command_line"
    echo "# exit code: $status"
    echo
    sed -E \
      -e 's/("refresh_token"[[:space:]]*:[[:space:]]*")[^"]*"/\1***"/g' \
      -e 's/("access_token"[[:space:]]*:[[:space:]]*")[^"]*"/\1***"/g' \
      -e 's/ya29\.[A-Za-z0-9._-]+/ya29.***/g' \
      "$OUTPUT"
  } > "$TARGET"
  echo "::error::The command failed. Its output was saved to $TARGET"
else
  rm -f "$TARGET"
fi

exit "$status"
