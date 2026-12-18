#!/usr/bin/env bash
# Build the docs site strictly, mirroring CI (.github/workflows/docs.yml).
#
# The two env vars silence the advisory "MkDocs 2.0" notices printed by the
# mkdocs-material theme and by mkdocs-gen-files (via its `properdocs`
# dependency).  Those notices are plain stderr prints — they do NOT go through
# mkdocs' logging, so `--strict` never aborts on them; the vars only keep the
# output clean.  See docs/dev_notes.md §1.
set -euo pipefail
cd "$(dirname "$0")/.."

DISABLE_MKDOCS_2_WARNING=true NO_MKDOCS_2_WARNING=true exec mkdocs build --strict "$@"
