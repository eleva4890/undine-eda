#!/usr/bin/env bash
# The image's pinned clones predate git-setup's changeset record rule. Keep that
# rule local so the clone stays at the pinned commit and can still be pulled.
set -euo pipefail
cd "$UNDINE_ROOT/$1"
git diff --quiet HEAD -- .gitignore
undine git-setup "$1"
if ! git diff --quiet HEAD -- .gitignore; then
    # Only move the expected addition. Fail the build on any other change.
    { git show HEAD:.gitignore; echo '/changesets/*.json'; } | cmp - .gitignore
    echo '/changesets/*.json' >> .git/info/exclude
    git restore -- .gitignore
fi
git check-ignore -q changesets/cs-example.json
