# AHLingo - AGENTS.md

## Project Overview

AHLingo is a language learning platform with two major components:

1. **Content Generation System** (Python) - AI-powered pipeline that generates language learning exercises using local LLMs
2. **Mobile App** (React Native) - Cross-platform Android/iOS app that consumes the generated exercise data

**Languages Supported**: French, Ukrainian, Spanish, German, Italian
**Difficulty Levels**: Beginner, Intermediate, Advanced
**Exercise Types**: Conversations, Word Pairs, Translations, Fill-in-the-Blank

---

## Repository Structure

```
ahlingo/
├── content/                          # Content generation system
│   ├── generate_content.py           # Main entry point for exercise generation
│   ├── generate_images.py            # Main entry point for image generation
│   ├── generate_audio.py             # Main entry point for pronunciation-audio packs
│   ├── generation/
│   │   ├── core/
│   │   │   ├── llm_client.py         # OpenAI-compatible client (json_schema / tool-call structured output)
│   │   │   ├── prompts.py            # System prompts, CEFR descriptors, cache-friendly prompt blocks
│   │   │   ├── exercise_generator.py # Batched curriculum-spine / exercise / repair generation
│   │   │   ├── batch_validator.py    # Batched LLM validation with per-item verdicts
│   │   │   ├── pipeline.py           # Per-unit pipeline: checks → similarity → validation → repair
│   │   │   ├── quality_layers.py     # Dictionary + LanguageTool glue used by the pipeline
│   │   │   ├── audio_key.py          # Audio clip key (contract with the app)
│   │   │   ├── audio_packs.py        # Text collection, voice backends, clip cache, pack writing
│   │   │   ├── image_generator.py    # ComfyUI/FLUX.1 clip-art image generation
│   │   │   ├── descriptors_generator.py # Image prompt/descriptor generation
│   │   │   └── model_downloader.py   # Downloads models/LoRAs for the image pipeline
│   │   ├── models/
│   │   │   ├── curriculum_models.py  # Schemas for spine, batched exercises and verdicts
│   │   │   ├── models.py             # Legacy single-exercise + image models
│   │   │   └── validation_models.py  # Validation result models (also tool schemas)
│   │   ├── utils/
│   │   │   ├── assistants.py         # Default example templates per language
│   │   │   ├── checks.py             # Deterministic checks, transliteration, similarity index
│   │   │   ├── dictionary.py         # Wiktionary (kaikki.org) index build + vocabulary enrichment
│   │   │   ├── grammar_check.py      # LanguageTool wrapper (rule filtering, stress stripping)
│   │   │   ├── exercise_converters.py # Text conversion & validation prompts (legacy validator)
│   │   │   └── database_validator.py # Bulk re-validation of exercises already in the DB
│   │   ├── config/
│   │   │   └── database_generation.json # Generation config (languages, topics, LLM settings)
│   │   └── CONTENT_GENERATION.md     # Detailed generation docs
│   ├── database/
│   │   ├── database_manager.py       # SQLite schema + CRUD operations (+ additive migrations)
│   │   ├── content_store.py          # Single-connection batched writer used by generation
│   │   ├── split_database.py         # Generated DB -> content.db + userdata_template.db
│   │   ├── publish_content.py        # content.db + manifest (+ audio section) -> GitHub releases
│   │   ├── enrich_vocabulary.py      # Re-apply dictionary grounding to an existing DB
│   │   └── database_populator.py     # Database population utilities
│   └── tests/                        # Generation tests
├── ahlingo_mobile/                   # React Native mobile app
│   ├── App.tsx                       # Root component
│   ├── src/
│   │   ├── navigation/
│   │   │   └── AppNavigator.tsx      # React Navigation stack config
│   │   ├── screens/                  # 18 screen components
│   │   ├── components/               # Reusable UI components
│   │   ├── services/                 # Database, TTS, chatbot, stats services
│   │   ├── store/                    # Redux Toolkit store + slices
│   │   ├── contexts/                 # React contexts (ThemeContext)
│   │   ├── hooks/                    # Custom React hooks
│   │   ├── types/                    # TypeScript type definitions
│   │   └── utils/                    # Database utils, constants, helpers
│   ├── assets/databases/             # Bundled SQLite databases
│   ├── android/                      # Android native project
│   ├── ios/                          # iOS native project (Xcode)
│   ├── e2e/                          # Detox E2E tests
│   └── package.json
├── database/                         # Generated SQLite database (Git LFS)
│   └── languageLearningDatabase.db
├── scripts/                          # Build and utility scripts
├── requirements.txt                  # Python dependencies
└── .pre-commit-config.yaml
```

---

## Content Generation System

### Architecture

Curriculum-first, batched generation against **any OpenAI-compatible endpoint** (standard `openai` SDK). Structured output uses `response_format: json_schema` (constrained decoding) by default, with automatic fallback to a forced tool call; every reply is validated into a Pydantic model with a repair turn on error. Full docs: `content/generation/CONTENT_GENERATION.md`.

**Pipeline per unit (language × level × topic)**: curriculum spine (lessons + vocabulary, 1 call; 6+2 words per lesson, best 6 accepted kept, lessons left with < 5 words topped up by a small call) → pairs derived from each lesson's stored vocabulary → conversations / translations / fill-in-blank written in batches against the spine → for every item: deterministic auto-fixes (gender only for nouns, trims, blank refill, homoglyphs) → dictionary grounding (vocabulary) → deterministic checks → LanguageTool → similarity/dedupe → batched LLM validation (one call per batch, per-item verdicts) → only rejected items regenerated with the issues as feedback (≤2 rounds; the same failure twice → a fresh item instead) → one SQLite transaction per batch. Units run in a small worker pool sharing one WAL connection. Re-running resumes (lessons that already have an exercise of a type are skipped).

### Key File: `content/generate_content.py`

Run from repo root (`uv run python content/generate_content.py ...`). CLI options:
- `--config`, `--db-path` (default `database/languageLearningDatabase.db`)
- `--languages French,Ukrainian`, `--levels beginner,advanced`, `--topics "A;B"` (topics contain commas; `;` separates), `--exercise-types pairs,conversations,translations,fill_in_blank`, `--max-units N`
- Endpoint (CLI > env > config): `--base-url`/`--api-key`/`--model` (env `AHLINGO_LLM_BASE_URL`/`_API_KEY`/`_MODEL`), `--validation-base-url`/`--validation-api-key`/`--validation-model` (env `AHLINGO_VALIDATION_LLM_*`; defaults to the generation endpoint/model). No `auto` model: startup errors if the model is not served.
- `--lessons N`, `--batch-size TYPE=N` (repeatable), `--concurrency N`, `--generation-thinking on|off`, `--validation-thinking on|off`, `--validation-batch-size N`, `--no-think`, `--no-validate`, `--repair-rounds N`
- `--dictionary on|off`, `--dictionary-dir DIR`, `--languagetool on|off`
- `--dry-run` (works on a temp copy of the DB), `--debug`, `--failures-dir`
- `--add-language/--add-level/--add-topic`, `--retry-failures logs/generation/run_X.json` (regenerates only the failed lessons; `--languages/--levels/--topics` narrow it; thin stored lessons are topped up, not regenerated)

### Configuration: `content/generation/config/database_generation.json`

- `llm.generation` / `llm.validation`: `base_url`, `api_key` (optional, empty for keyless servers), `model`, `timeout`, `max_tokens`, `structured_output` (`json_schema`|`tools`), `thinking_control` (`chat_template_kwargs`|`none`), `schema_length_limits` (send generous `maxLength` caps; oMLX honours them), `thinking_sampling` / `non_thinking_sampling`, optional `reasoning_effort`
- languages, levels, topics, exercise types
- `generation_settings`: `lessons_per_combination` (lessons per unit = exercises per type, default 10), `vocab_per_lesson`, `vocab_overgenerate` (2), `vocab_topup`, `min_pairs` (5), `fresh_on_repeat`, `batch_sizes` per type, `concurrency`, `thinking_generation` (off) / `thinking_validation` (on), `validation_batch_size`, `validation_threshold` (6), `similarity_threshold` (0.6), `repair_rounds` (2), `dedupe_prompt_limit`, optional `exercise_temperatures`, `dictionary` (`enabled`, `index_dir`, `spellcheck_unknown`), `languagetool` (`enabled`, `language_map`, `disabled_categories`/`disabled_rules`/`extra_disabled_rules`/`disabled_rules_by_language`, `ignore_words`, `ignore_capitalized`)

### Generation modules (`content/generation/`)

- `core/llm_client.py` – `LLMSettings` resolution, `LLMClient.generate()` (thinking toggle via `extra_body.chat_template_kwargs.enable_thinking`, sampling profiles, token accounting)
- `core/prompts.py` – fixed system prompt + CEFR descriptors (Beginner=A1–A2, Intermediate=B1–B2, Advanced=C1; stored strings unchanged) + prompt blocks in prefix-cache-friendly order
- `core/exercise_generator.py` – `generate_spine`, `generate_exercises`, `generate_all_types`, `repair_items`, `generate_lesson_vocab` (top-up / fresh words for one lesson), `generate_with_fallback` (halves failing batches)
- `core/batch_validator.py`, `core/pipeline.py` (`UnitPipeline`), `models/curriculum_models.py` (schemas), `utils/checks.py` (deterministic checks, blank construction, Ukrainian transliteration, `SimilarityIndex`)
- `content/database/revalidate_exercises.py` – re-validate stored exercises with the pipeline validator (thinking on); `--apply` deletes rejected ones so a normal generation run refills those lessons (dry run by default)
- Legacy: `utils/exercise_converters.py` + `models/validation_models.py` + `utils/database_validator.py` (bulk re-validation of an existing DB)

### Validation

0a. Auto-fixes in code before any check (`checks.normalize_item`): gender only for nouns / plural only for nouns+adjectives, target-language asides stripped from English glosses, over-long example/explanation fields trimmed at a sentence boundary, a blanked fill-in-blank sentence refilled with its answer, Latin look-alike letters in Ukrainian words swapped, repeated-speaker turns merged; small length tolerance (translations ≤ 35 words, fill-in-blank sentences ≤ 30). String fields carry generous schema-only `maxLength` caps.
0. Dictionary grounding (vocabulary): stressed form / gender / plural / `gen. sg.` form taken from English Wiktionary (kaikki.org extract, local SQLite index in `~/.cache/ahlingo/dictionaries/<code>.sqlite`) when the word is found and its gloss matches; provenance in `vocabulary.dict_source`/`dict_verified`/`ipa`. Wiktionary is CC BY-SA 4.0: shipped data derived from it needs attribution. Build: `uv run python -I content/generation/utils/dictionary.py build --lang uk --input <kaikki .jsonl.gz>` (downloads are untrusted data: keep outside the repo, never commit)
1. Deterministic: fill-in-blank blank cut in code from the full sentence (exactly one `_`, `blank_position` computed, answer a whole word occurring once, distractors distinct ignoring case/accents and absent from the sentence); script checks (Ukrainian Cyrillic only, no ы/э/ъ/ё; no Cyrillic in French/English); French nouns carry articles; Ukrainian stress-mark sanity; conversation structure; no empty fields
1b. LanguageTool (local, `language_tool_python`, Java ≥ 17) on target-language text of every item; matches are repair issues; skipped with a warning if unavailable
2. Similarity vs existing items (same language/level/topic) and items accepted this run (folded exact match or word-Jaccard ≥ 0.6)
3. Batched LLM validation, thinking on: per-item `score`, `acceptable`, `issues` (+ `unambiguous` for fill-in-blank; `stress_correct`/`case_note_correct` for Ukrainian vocabulary – doubted stress/notes are stored NULL)
4. Rejected items are repaired with their issues as feedback (Ukrainian words rejected only over stress/case note are kept with those fields NULL); final failures (with full attempt history) go to the run report `logs/generation/run_*.json`

### Database Schema

The SQLite database (`database/languageLearningDatabase.db`) has these key tables:
- `exercises_info` - Core metadata (exercise_name, language_id, topic_id, difficulty_id, exercise_type, lesson_id, has_been_validated) + nullable `lesson_order`, `grammar_note`, `quality_score`
- `languages` (+ nullable BCP-47 `code`, e.g. `fr`/`uk`), `difficulties`, `topics` - Lookup tables
- `pair_exercises` - Word pairs (exercise_id FK, language_1/2, content_1/2) + nullable `language_2_stressed`, `language_2_transliteration`, `vocabulary_id`
- `conversation_exercises` - Dialogue turns (exercise_id FK, order, speaker, message) + nullable `english_translation`
- `conversation_summaries` - Summary per exercise
- `translation_exercises` - Sentence translations (exercise_id FK, language_1/2, content_1/2)
- `fill_in_blank_exercises` - Blank exercises (exercise_id FK, sentence, correct_answer, incorrect_1/2, blank_position, translation) + nullable `explanation`, `why_wrong_1`, `why_wrong_2`
- `lessons` (new) - one row per curriculum lesson: `lesson_id` (e.g. `fr-beginner-food-drinks-and-restaurants-L03`), unit ids, `lesson_order`, title, scenario, grammar_focus
- `vocabulary` (new) - per language/level/topic/lesson: lemma, display_form (French nouns with article), english, part_of_speech, gender, plural, stressed (Ukrainian, U+0301), transliteration, case_government, example_sentence/translation, quality_score + nullable `dict_source`, `dict_verified`, `ipa` (dictionary provenance)
- `exercise_vocabulary` (new) - exercise ↔ vocabulary links
- `pronunciation_audio` - TTS audio blobs
- `users`, `user_exercise_attempts`, `user_settings` - User data
- `chat_details`, `chat_histories` - Chatbot sessions
- `database_metadata` - Version tracking

Schema changes are additive only (nullable columns / new tables via `LanguageDB._update_schema`): the app reads exercise tables with `SELECT *`.

`content/database/enrich_vocabulary.py --db X.db [--apply]` re-applies dictionary grounding to an existing DB (vocabulary + derived `pair_exercises.language_2_stressed`/`language_2_content`); dry run by default.

`content/database/split_database.py --source X.db --out-dir DIR [--version N]` builds the app's `content.db` + `userdata_template.db` with `exercise_id` indexes on every detail table and an `exercises_info(language_id, difficulty_id, topic_id, exercise_type)` index (it does not bump the app's version constant).

### Audio Generation

`content/generate_audio.py` (library: `content/generation/core/audio_packs.py`) pre-generates pronunciation audio as **per-unit packs** the app downloads per language. The `pronunciation_audio` table is legacy and unused by the app.

- **What is voiced** (target language only, never vocabulary example sentences): pairs `language_2_content` (synthesised from `language_2_stressed`, else `vocabulary.stressed`); translations `language_2_content` trimmed; fill-in-blank `sentence` with its first `_` replaced by `correct_answer` (what `FillBlank.svelte` speaks); every conversation `message`.
- **Voices** (config `audio` block in `database_generation.json`, keyed by `languages.code`): French = Kokoro-82M `ff_siwis` over the oMLX `/v1/audio/speech` endpoint; Ukrainian = Piper `uk_UA-ukrainian_tts-medium` locally via onnxruntime (speaker `tetiana`; in conversations the second distinct speaker is `mykyta`, further speakers alternate). Ukrainian words use the DB stress; other text without U+0301 is stressed with `ukrainian-word-stress` (Stanza); digits are spelled out with `num2words` (the voice has no digits). Models live outside the repo in `~/.cache/ahlingo/tts/` (untrusted data: run with `python -I`).
- **Format**: Opus 24 kbps mono WebM (`audio/webm`), silence trimmed, 60 ms padding each end (ffmpeg with libopus required).
- **Key** (contract with the app, `audio_key.py`): `sha256(norm(text))[:32]` hex, `norm` = NFC → drop U+0301 → collapse whitespace → trim, over the *display* text the app passes to `speak()`.
- **Pack**: one per unit (`lesson_id` minus `-LNN`, e.g. `fr-beginner-food-drinks-and-restaurants`), SQLite `audio(key, text, dur_ms, data)` + `meta(k, v)` (`lang`, `unit`, `voice`, `mime`, `format_version`=1), named `<unit>-<sha256[:12]>.sqlite` (unchanged content keeps its name), written to `dist/audio/<code>/`; stale packs are removed.
- **Cache**: `~/.cache/ahlingo/audio/cache.sqlite`, keyed by voice + speaker + format + synthesis text (plus cached stress-tagger output), so a re-run only synthesises new text.
- **Run**: `uv sync --extra audio`, then `uv run --extra audio python -I content/generate_audio.py --db database/<db>.db --languages fr,uk` (`--out dist/audio`, `--dry-run` counts texts and estimates time, `--verify` checks every spoken text has a clip).
- **Publish**: `publish_content.py --audio-dir dist/audio` adds an optional top-level `audio` section to `content-manifest.json` (`{code: {voice, mime, total_size, packs: [{id, file, url, sha256, size, items}]}}`); `--upload` creates release `audio-<code>` if missing and uploads only the pack files it lacks, before the manifest.
- **Credits**: French voice Kokoro-82M (Apache-2.0) trained on the SIWIS French Speech Synthesis Database (CC BY 4.0); Ukrainian voice Piper `ukrainian_tts` (MIT, dataset CC0). The app's About screen must credit them; licence texts go to `dist/audio/LICENSES.md`.

### Python Dependencies

```
huggingface_hub  # Model downloads for the image generation pipeline
language_tool_python  # Local LanguageTool grammar/spelling check (needs Java)
openai           # LLM API client (OpenAI-compatible endpoints)
pydantic         # Data models / output schemas
tqdm             # Progress bars
```

Install: `pip install -r requirements.txt`, or `uv sync` (pyproject.toml covers the generation pipeline; `uv sync --extra audio` adds numpy, onnxruntime, num2words and ukrainian-word-stress for audio packs). Tests: `uv run pytest content/tests` (offline; the live-server test runs only with `AHLINGO_INTEGRATION=1`).

### Image Generation

`content/generate_images.py` drives a ComfyUI-based pipeline (via `content/generation/core/image_generator.py`) that produces flat vector clip-art illustrations per topic using FLUX.1 Dev (GGUF) plus a style LoRA. `content/generation/core/model_downloader.py` fetches the required models/LoRAs/upscalers into a local ComfyUI install (`--list` to see them, `--dry-run` to preview, `--pipeline` to print the node chain). Requires a running ComfyUI instance with the `ComfyUI-GGUF` custom node.

---

## Mobile App (React Native)

### Tech Stack

- **Framework**: React Native 0.80.0 with TypeScript
- **Navigation**: React Navigation (Native Stack + Bottom Tabs)
- **State**: Redux Toolkit
- **Database**: `react-native-sqlite-storage` (SQLite)
- **Storage**: `@react-native-async-storage/async-storage`
- **TTS**: `react-native-tts`
- **LLM**: `llama.rn` (on-device Llama inference for chatbot)
- **Testing**: Jest + React Native Testing Library + Detox (E2E)
- **Linting**: ESLint + Prettier

### Two-Database Architecture

The app uses **two SQLite databases**:
1. **`content.db`** (read-only) - Exercises, lessons, topics. Attached as `content` schema. Replaced on app update.
2. **`userdata.db`** (read-write) - User progress, settings, chat history. Never replaced.

At startup, `userdata.db` is opened and `content.db` is attached via `ATTACH DATABASE`. All content queries use the `content.` prefix (e.g., `content.exercises_info`).

### Database Initialization Flow

1. `App.tsx` → `initializeDatabase()` from `RefactoredDatabaseService`
2. `ensureDatabaseCopied()` copies databases from app bundle to device storage
3. Content DB version checked against `DATABASE_CONFIG.CONTENT_DB.VERSION` (currently 141)
4. If bundled version > installed version, old DB is replaced
5. User DB initialized from template if first launch
6. `content.db` attached to `userdata.db`
7. Schema migrations run if needed

### Database Bundle Location

Databases are bundled in `ahlingo_mobile/assets/databases/`:
- `content.db` - Exercise content
- `userdata_template.db` - Empty user schema template
- `languageLearningDatabase.db` - Legacy (for migration)

### Key Services (`ahlingo_mobile/src/services/`)

| Service | Purpose |
|---------|---------|
| `RefactoredDatabaseService.ts` | Re-exports all database services, backward compat |
| `DatabaseService.ts` | Basic queries: languages, difficulties, topics |
| `BaseExerciseService.ts` | Exercise fetching, attempt recording |
| `ConversationExerciseService.ts` | Conversation summaries |
| `MixedExerciseService.ts` | Mixed/shuffled exercise queries |
| `StatsService.ts` | User progress, failed exercises |
| `UserService.ts` | User management, settings |
| `TTSService.ts` | Text-to-speech |
| `ChatService.ts` | Chatbot session management |
| `LocalLlamaService.ts` | On-device LLM chat |
| `ModelService.ts` | Local model management |
| `OpenAIService.ts` | Remote LLM API calls |

### Screen Flow

```
WelcomeScreen (first launch, create user)
  └── MainMenuScreen
        ├── TopicSelectionScreen → PairsGameScreen
        ├── TopicSelectionScreen → ConversationExercisesScreen
        ├── TopicSelectionScreen → TranslationExercisesScreen
        ├── TopicSelectionScreen → FillInTheBlankScreen
        ├── StudyTopicScreen → StudyTopicShuffleScreen → ExerciseShuffleStartScreen → [exercise screens] → ExerciseShuffleSummaryScreen
        ├── ChatbotScreen
        ├── StatsScreen
        ├── RetryMistakesScreen
        ├── SettingsScreen
        └── AboutScreen
```

### TypeScript Types (`ahlingo_mobile/src/types/index.ts`)

Key interfaces: `User`, `Language`, `Topic`, `Difficulty`, `ExerciseInfo`, `PairExercise`, `TranslationExercise`, `FillInBlankExercise`, `ConversationExercise`, `ChatDetail`, `ChatHistory`, `AppSettings`, `LocalModel`, `RootStackParamList`

### SQL Queries

All SQL queries are centralized in `ahlingo_mobile/src/utils/constants.ts` as `SQL_QUERIES`. Content queries use `content.` table prefix.

### Build & Run

```bash
cd ahlingo_mobile

# Install dependencies
npm install

# Start Metro bundler
npm start

# Run on Android
npm run android

# Run on iOS (macOS only, requires CocoaPods)
npm run ios

# Lint
npm run lint

# Type check
npm run type-check

# Format
npm run format

# Unit tests
npm test

# E2E tests (iOS)
npm run test:e2e:build:ios && npm run test:e2e:test:ios

# Build release APK
npm run build:apk
```

### Android Build (CI)

See `.github/workflows/android-build.yml`. Requires JDK 17, Android SDK. Produces debug APK at `android/app/build/outputs/apk/debug/app-debug.apk`.

---

## Updating Content Database

When you generate new content and want to ship it to the mobile app:

1. Run generation: `python content/generate_content.py`
2. Increment `DATABASE_CONFIG.CONTENT_DB.VERSION` in `ahlingo_mobile/src/utils/constants.ts`
3. Split the generated DB: `python content/database/split_database.py --source database/<db>.db --out-dir <dir> --version <same number>`
4. Place `content.db` and `userdata_template.db` in `ahlingo_mobile/assets/databases/`
5. The app will auto-update on next install (version check in `ensureDatabaseCopied()`)

---

## CI/CD

### Pre-commit Hooks (`.pre-commit-config.yaml`)

- **Black** - Python formatting
- **ESLint** - React Native linting (`npm run lint`)
- **Prettier** - Auto-format TypeScript/JSX
- **TypeScript** - Type checking (`tsc --noEmit`)
- **Pre-commit hooks** - JSON/XML/YAML validation, merge conflict detection, trailing whitespace, large file prevention
- **Database guard** - Prevents committing `.db` files

### GitHub Actions

- **Tests** (`.github/workflows/tests.yml`) - Python pytest on `content/tests`; manual (`workflow_dispatch`) only, since the integration tests require a locally running LLM server
- **Android Build** (`.github/workflows/android-build.yml`) - Debug APK build on push/PR to main
- **Mobile CI** (`.github/workflows/mobile-ci.yml`) - Type check, lint, format check, unit tests + coverage, and a basic security scan for the mobile app on push/PR to main

Note: workflow files only take effect from the repo root's `.github/workflows/` — a workflow file placed anywhere else (e.g. `ahlingo_mobile/.github/workflows/`) is never discovered or run by GitHub Actions.

---

## Key Conventions

- Content queries in the mobile app always use `content.` prefix (e.g., `content.exercises_info`)
- User data queries use no prefix (local `userdata.db`)
- Exercise types are stored as strings: `'pairs'`, `'conversation'`, `'translation'`, `'fill_in_blank'`
- Language in exercises is always `"English"` ↔ target language
- Difficulty levels are capitalized: `"Beginner"`, `"Intermediate"`, `"Advanced"`
- Database version is tracked in `database_metadata` table with key `"version"`
- `lesson_id` identifies a curriculum lesson (`<lang>-<level>-<topic-slug>-LNN`); one lesson has one exercise of each type
- Each exercise gets a unique `exercise_name` with timestamp + UUID suffix
