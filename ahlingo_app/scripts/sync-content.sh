#!/usr/bin/env bash
# Copy a content database into the app bundle and record its version.
# Usage: scripts/sync-content.sh [path/to/content.db]
# Default source: the old mobile app's bundled content.db.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
src="${1:-$here/../ahlingo_mobile/assets/databases/content.db}"
dest="$here/src-tauri/resources"
version="$(sqlite3 "$src" "SELECT value FROM database_metadata WHERE key = 'version'")"
[ -n "$version" ] || { echo "no database_metadata version in $src" >&2; exit 1; }
mkdir -p "$dest"
cp "$src" "$dest/content.db"
printf '%s\n' "$version" > "$dest/content_version.txt"
echo "content.db version $version -> $dest"
