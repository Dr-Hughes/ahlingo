#!/usr/bin/env bash
# Copy the shared web-kit theme into the app. Edit tokens in web-kit, then re-run this.
# Usage: scripts/sync-kit.sh [path/to/web-kit]   (default: ~/git/web-kit)
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
kit="${1:-$HOME/git/web-kit}"
dest="$here/src/kit"
mkdir -p "$dest/fonts"
cp "$kit"/{tokens.css,base.css,components.css,fonts.css} "$dest/"
cp "$kit"/fonts/*.woff2 "$kit"/fonts/LICENSE-* "$dest/fonts/"
( cd "$kit" && git rev-parse --short HEAD ) > "$dest/VERSION" 2>/dev/null || true
echo "web-kit $(cat "$dest/VERSION" 2>/dev/null) -> $dest"
