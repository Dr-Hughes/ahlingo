# AhLingo app (Tauri 2)

The cross-platform AhLingo app for iOS, Android, macOS, Linux and Windows. It replaces the React Native app in `../ahlingo_mobile`.

- **UI**: Svelte 5 + TypeScript + Vite, themed with [web-kit](~/git/web-kit) (Nord tokens, Nunito). web-kit is copied into `src/kit/` by `npm run sync:kit`; change the theme in web-kit, not here. `src/styles/cyrillic.css` adds Nunito's Cyrillic subset for Ukrainian, because web-kit ships Latin only.
- **Core**: Rust (`src-tauri/`). SQLite via rusqlite, with the same two-database model as before:
  - `content.db` is read-only. It is compiled into the binary and copied to the app data dir when its version changes.
  - `userdata.db` holds progress, settings and chats, and is never replaced.

  Content is attached as schema `content`. All SQL lives in `src-tauri/src/queries.rs`. `commands.rs` only wraps those functions as Tauri commands, and `src/lib/api.ts` is the typed client.
- **Chat tutor**: any OpenAI-compatible `/v1` endpoint, set in Settings. Requests go through `tauri-plugin-http` (Rust side), so CORS doesn't apply. There is no on-device model.
- **Speech**: interim Web Speech API where the platform has a voice (`src/lib/speech.ts`). It is to be replaced by pre-generated audio bundled in `content.db`.

Exercise rows reach the UI as JSON objects with every column. New nullable content columns (grammar notes, fill-in-blank explanations, turn translations, stress marks) therefore need UI work only, not Rust changes. The exercise components already render `grammar_note`, `explanation`/`why_wrong_*` and conversation `translation` when present.

## Develop

```bash
npm install
npm run sync:content [path/to/content.db]   # default: ../ahlingo_mobile/assets/databases/content.db
npm run sync:kit [path/to/web-kit]          # default: ~/git/web-kit
npm run tauri dev                           # desktop app with hot reload
npm run dev                                 # UI only, in a browser, on fixtures (see below)
npm run check                               # svelte-check + tsc
npm run test:rust                           # query tests against the real content.db
npx tauri build                             # release bundle for this OS
```

`content.db` must exist in `src-tauri/resources/` before any Rust build (it is `include_bytes!`'d). Run `sync:content` first.

### Browser preview

`npm run dev` outside Tauri answers the Rust commands from `src/dev/fixtures.json` (real rows exported from content.db). It opens the screen named in the URL, e.g.:

- `/?preview=practice&type=fill_in_blank&lang=Ukrainian&theme=dark`

Screens: `welcome`, `home`, `topics`, `practice`, `session`, `stats`, `mistakes`, `settings`, `chat`, `about`. This is for fast UI work and screenshots; it is excluded from production builds.

## Content updates

New exercises can reach installed apps without an app release. The app reads a
manifest from the GitHub release tagged `content`
(`https://github.com/Dr-Hughes/ahlingo/releases/download/content/content-manifest.json`,
override at build time with `AHLINGO_CONTENT_MANIFEST_URL`). If the manifest names
a newer version, the app downloads that `content.db`, checks its size, SHA-256,
version and integrity, and stages it as `content.next.db`. It is swapped in at the
next start (`db::ensure_content_db`), which always keeps the newest of the installed
file, the staged download and the copy bundled in the binary. Progress is keyed on
`exercise_name`, so it survives the swap. Users can turn off the daily background
check in Settings.

To publish, from the repo root:

```bash
uv run python content/database/publish_content.py --source database/<generated>.db --version <N>           # build + show gh commands
uv run python content/database/publish_content.py --source database/<generated>.db --version <N> --upload  # publish
```

Versions must increase. Keep the manifest's `schema` at 1 while content changes are
additive; when the app starts to need something older builds can't read, bump
`CONTENT_SCHEMA` in `src-tauri/src/updates.rs` and pass `--schema` to match, so older
apps skip that update instead of breaking.

To grow content later, rerun generation with a larger `--lessons` (or new
`--add-language` / `--add-topic`). Existing lessons are kept and only the missing
ones are generated, so their `exercise_name`s, and learners' progress, are unchanged.

## Mobile

iOS and Android builds need rustup-managed targets: Homebrew's Rust can't add them. Install rustup, then run:

```bash
rustup target add aarch64-apple-ios aarch64-apple-ios-sim aarch64-linux-android armv7-linux-androideabi x86_64-linux-android
npx tauri ios init && npx tauri ios dev
npx tauri android init && npx tauri android dev   # needs ANDROID_HOME and NDK_HOME
```

The identifier is `com.deltasolutions.ahlingo`, which matches the old Android app, so the new build installs as an upgrade (versionCode 2000000 > 160). The old iOS app used `org.ah.ahlingo`. Decide before the first iOS release whether to keep that ID, via a platform-specific config.

User progress from the React Native app is not migrated: it lives in that app's own data directory.

## Pronunciation audio

Audio comes in optional packs, one download per language, that are listed in the content manifest (`audio` key). They are made by `content/generate_audio.py` and published by `content/database/publish_content.py --audio-dir dist/audio --upload`. Learners download them from Settings, under Pronunciation.
- In the app, `src-tauri/src/audio.rs` downloads the packs, checks each one and finds the clip for a text.
- `src/lib/speech.ts` plays the recording if there is one and uses the device's own voice otherwise.
- A clip's key is computed from the text the app speaks. The Rust code and `content/generation/core/audio_key.py` must compute it the same way. Both have the same test values.

## Web version (for testing over a private network)

```bash
npm run web          # builds dist-web/ and runs src-tauri's ahlingo-web on 127.0.0.1:5180
```

`ahlingo-web` answers the same commands as the app, over `POST /api/<command>`, and serves the browser build.
- Its data goes in `~/.local/share/ahlingo-web` (`--data DIR` to change). There is no login, and everyone who can reach it shares the same users and progress, so keep it on a private network.
- Tutor requests go through `/llm`, but only to hosts listed in `AHLINGO_WEB_LLM_HOSTS`.
- To reach it from your tailnet: `tailscale serve --bg --https=8443 http://127.0.0.1:5180`. To stop that: `tailscale serve --https=8443 off`.
