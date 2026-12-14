#!/usr/bin/env bash
# For developers without a managed worktree. The source checkout stays untouched.
set -euo pipefail

if [[ $# != 1 || ! $1 =~ ^[a-z0-9][a-z0-9-]*$ ]]; then
  echo 'Usage: bash scripts/new-task.sh <short-task-name>' >&2
  exit 2
fi

cd "$(dirname "$0")/.."
branch="task/$1"
dest="$HOME/.local/share/siki/tasks/$1"
remote=$(git remote get-url origin)
if git ls-remote --exit-code --heads "$remote" "refs/heads/$branch" >/dev/null; then
  echo "$branch already exists on origin. Choose a new task name." >&2
  exit 1
else
  status=$?
  [[ $status == 2 ]] || exit "$status"
fi

mkdir -p "$(dirname "$dest")"
mkdir "$dest"
git clone --no-local --branch main -- "$remote" "$dest"
git -C "$dest" switch --no-track -c "$branch" origin/main
printf '%s\n' "$dest"
