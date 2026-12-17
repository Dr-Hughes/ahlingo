#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Build a content update for the app and (optionally) publish it on GitHub.

The app (ahlingo_app/src-tauri/src/updates.rs) reads a manifest from a fixed
release tag, ``content``:

    https://github.com/<repo>/releases/download/content/content-manifest.json

The manifest names a versioned release asset, so old versions stay available:

    {"version": 161, "url": ".../releases/download/content-v161/content.db",
     "sha256": "...", "size": 1234567, "schema": 1}

With --audio-dir (e.g. dist/audio, written by content/generate_audio.py) the
manifest gains an optional top-level "audio" section that older apps ignore:

    "audio": {"fr": {"voice": "kokoro ff_siwis", "mime": "audio/webm", "total_size": N,
                     "packs": [{"id": "<unit>", "file": "<unit>-<sha12>.sqlite",
                                "url": ".../releases/download/audio-fr/<file>",
                                "sha256": "...", "size": N, "items": N}]}, ...}

Pack files live in one release per language (tag ``audio-<code>``). Their names
are content-addressed, so --upload only adds the files the release lacks.

Without --upload this only writes ``content.db`` and ``content-manifest.json``
to --out-dir and prints the ``gh`` commands it would run. With --upload it runs
them (needs ``gh`` logged in with write access to the repo).

Usage (from the repo root):
    uv run python content/database/publish_content.py \\
        --source database/languageLearningDatabase_v2.db --version 161
    uv run python content/database/publish_content.py \\
        --source database/languageLearningDatabase_v2.db --version 161 --upload

``--schema`` is the content schema the app must understand (CONTENT_SCHEMA in
updates.rs). Keep it at 1 while changes stay additive (new nullable columns or
tables the app ignores); bump both together when the app starts to need
something an older build can't read, so older apps skip that update.
"""

import argparse
import hashlib
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from split_database import build_content_db  # noqa: E402
from generation.core.audio_packs import audio_manifest  # noqa: E402

DEFAULT_REPO = "Dr-Hughes/ahlingo"
MANIFEST_TAG = "content"


def manifest_url(repo: str) -> str:
    return f"https://github.com/{repo}/releases/download/{MANIFEST_TAG}/content-manifest.json"


def published_version(repo: str):
    """Version in the live manifest, or None if there isn't one yet."""
    try:
        with urllib.request.urlopen(manifest_url(repo), timeout=30) as r:
            return int(json.load(r)["version"])
    except Exception:
        return None


def build(
    source: Path,
    out_dir: Path,
    version: int,
    repo: str,
    schema: int,
    audio_dir: Path = None,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    db = out_dir / "content.db"
    if db.exists():
        db.unlink()
    build_content_db(source, db, version)
    data = db.read_bytes()
    manifest = {
        "version": version,
        "url": f"https://github.com/{repo}/releases/download/content-v{version}/content.db",
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
        "schema": schema,
    }
    if audio_dir is not None:
        audio = audio_manifest(audio_dir, repo)
        if audio:
            manifest["audio"] = audio
    (out_dir / "content-manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n"
    )
    return manifest


def gh_commands(out_dir: Path, version: int, repo: str):
    db = str(out_dir / "content.db")
    man = str(out_dir / "content-manifest.json")
    return [
        [
            "gh",
            "release",
            "create",
            f"content-v{version}",
            db,
            "--repo",
            repo,
            "--title",
            f"Content v{version}",
            "--notes",
            f"AhLingo exercise content, version {version}.",
            "--latest=false",
        ],
        # The fixed tag that holds the manifest; created once, then reused.
        ["gh", "release", "view", MANIFEST_TAG, "--repo", repo],
        [
            "gh",
            "release",
            "create",
            MANIFEST_TAG,
            "--repo",
            repo,
            "--title",
            "Content manifest",
            "--notes",
            "Points the app at the newest content release.",
            "--latest=false",
        ],
        ["gh", "release", "upload", MANIFEST_TAG, man, "--repo", repo, "--clobber"],
    ]


LANGUAGE_NAMES = {
    "fr": "French",
    "uk": "Ukrainian",
    "es": "Spanish",
    "de": "German",
    "it": "Italian",
}


def audio_release_create(code: str, repo: str):
    name = LANGUAGE_NAMES.get(code, code)
    return [
        "gh",
        "release",
        "create",
        f"audio-{code}",
        "--repo",
        repo,
        "--title",
        f"Audio ({name})",
        "--notes",
        f"AhLingo pronunciation audio packs for {name}, one file per unit.",
        "--latest=false",
    ]


def release_assets(tag: str, repo: str):
    """Asset names of a release, or None if the release doesn't exist."""
    r = subprocess.run(
        [
            "gh",
            "release",
            "view",
            tag,
            "--repo",
            repo,
            "--json",
            "assets",
            "--jq",
            ".assets[].name",
        ],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return None
    return set(r.stdout.split())


def upload_audio(audio_dir: Path, section: dict, repo: str):
    for code, lang in section.items():
        tag = f"audio-{code}"
        have = release_assets(tag, repo)
        if have is None:
            subprocess.run(audio_release_create(code, repo), check=True)
            have = set()
        files = [
            str(audio_dir / code / p["file"])
            for p in lang["packs"]
            if p["file"] not in have
        ]
        print(
            f"{tag}: {len(files)} new pack(s), {len(lang['packs']) - len(files)} already uploaded"
        )
        for i in range(0, len(files), 50):
            subprocess.run(
                ["gh", "release", "upload", tag, *files[i : i + 50], "--repo", repo],
                check=True,
            )


def main(argv=None):
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--source", required=True, help="Generated database")
    p.add_argument(
        "--version", type=int, required=True, help="New content version (must increase)"
    )
    p.add_argument(
        "--out-dir", help="Output directory (default: dist/content-v<version>)"
    )
    p.add_argument("--repo", default=DEFAULT_REPO)
    p.add_argument("--schema", type=int, default=1)
    p.add_argument(
        "--audio-dir",
        help="Audio packs (<dir>/<code>/*.sqlite) to list in the manifest",
    )
    p.add_argument(
        "--upload", action="store_true", help="Create the GitHub releases and upload"
    )
    args = p.parse_args(argv)

    source = Path(args.source)
    if not source.exists():
        sys.exit(f"source not found: {source}")
    out_dir = Path(args.out_dir or f"dist/content-v{args.version}")

    live = published_version(args.repo)
    if live is not None and args.version <= live:
        sys.exit(
            f"version {args.version} is not newer than the published version {live}"
        )

    audio_dir = Path(args.audio_dir) if args.audio_dir else None
    if audio_dir is not None and not audio_dir.is_dir():
        sys.exit(f"audio dir not found: {audio_dir}")
    m = build(source, out_dir, args.version, args.repo, args.schema, audio_dir)
    print(
        f"Built {out_dir / 'content.db'} ({m['size']:,} bytes, sha256 {m['sha256'][:12]}…)"
    )
    print(f"Manifest: {out_dir / 'content-manifest.json'}")
    print(f"Published version now: {live if live is not None else 'none'}")
    for code, lang in m.get("audio", {}).items():
        print(
            f"Audio {code}: {len(lang['packs'])} packs, {lang['total_size']:,} bytes ({lang['voice']})"
        )

    cmds = gh_commands(out_dir, args.version, args.repo)
    if not args.upload:
        print("\nTo publish (or rerun with --upload):")
        print("  " + " ".join(cmds[0]))
        for code in m.get("audio", {}):
            print(
                f"  gh release view audio-{code} --repo {args.repo} || "
                + " ".join(audio_release_create(code, args.repo))
            )
            print(
                f"  gh release upload audio-{code} {audio_dir / code}/<packs the release lacks> --repo {args.repo}"
            )
        print(
            f"  gh release view {MANIFEST_TAG} --repo {args.repo} || "
            + " ".join(cmds[2])
        )
        print("  " + " ".join(cmds[3]))
        print("\nTo also bundle it in the next app build:")
        print(
            f"  (cd ahlingo_app && npm run sync:content -- {(out_dir / 'content.db').resolve()})"
        )
        return

    if m.get("audio"):
        # Packs first: the manifest must never name a file that isn't uploaded yet.
        upload_audio(audio_dir, m["audio"], args.repo)
    subprocess.run(cmds[0], check=True)
    if subprocess.run(cmds[1], capture_output=True).returncode != 0:
        subprocess.run(cmds[2], check=True)
    subprocess.run(cmds[3], check=True)
    print(
        f"Published content v{args.version}. Apps pick it up from {manifest_url(args.repo)}"
    )


if __name__ == "__main__":
    main()
