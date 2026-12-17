# AhLingo style guide

AhLingo follows the "soft UI" that AhLibrary uses (https://ahlibrary.tailed5a29.ts.net/).
Both sit on web-kit (`src/kit/`, synced from `~/git/web-kit`, never edited here). The
soft layer is `src/styles/soft.css`, loaded after the kit and `app.css`.

## Rules

1. **One frame.** Each window is one large rounded surface (`.frame`, 28px radius) on a
   tinted page background. On a phone the frame fills the screen with no radius.
2. **Cards are tints, not boxes.** A card's background is its accent mixed into the
   surface (`color-mix(in srgb, var(--accent) 10–22%, var(--surface))`). Never a
   shadow, never a border, never a coloured top stripe. Hover darkens the tint a little.
3. **Only two things cast a shadow.** These are the phone tab bar and pop-up menus.
4. **Controls are borderless.** Buttons, inputs and chips are filled shapes
   (`--soft`, `--soft-2`). Focus shows as a 2px `--frost` ring.
5. **Accents rotate in a fixed order** (`--c0` frost, `--c1` go/green, `--c2`
   sun-dark, `--c3` plum). Use them for siblings, such as the three suggested topics
   or the four skills, so neighbours never share a colour.
6. **Radii.** Cards are 20px (`--r-card`), tiles inside cards 16px, controls 12px
   (`--r-ctl`), pills and chips 999px. The square "go" button is 10px.
7. **Icons are bundled Fluent Emoji** (`components/Icon.svelte`, files in
   `src/assets/emoji/`, MIT). Don't use system emoji in the UI, because they differ on
   macOS, Windows, Linux and Android and may be missing entirely. Don't use text
   glyphs (⇄ ✎ ▢) either. Icons in the nav are greyed (`dim`) until the item is
   active. Add an icon by downloading the `Color` SVG from microsoft/fluentui-emoji,
   checking it for scripts and external links, and saving it under a short name.
8. **Type.** The font is Nunito. `h1` is 1.7rem (1.45rem on a phone) and `h2` is
   1.2rem, both with tight letter-spacing. Numbers in stats are 800 weight. Muted text
   uses `--ink-soft`.
9. **Words.** Write labels and messages in Aoife's own voice (the `aoife-writing-style`
   skill). Keep it plain and a little warm, with no hype ("Perfect! 🎉"). Don't use em
   dashes, and don't use colons to elaborate. Never feature one language in the
   chrome: the app is for any language.

## Layout

| Width | Navigation | Home |
|---|---|---|
| > 1250px | Full rail: logo, six places, tutor promo | Main column + 21.5rem side column |
| 1100–1250px | Full rail | Two equal columns, side panels first |
| 720–1100px | Icon-only rail | Two equal columns |
| < 720px | Bottom tab bar (Home, Topics, Review, Tutor, More) | One column, horizontal card scroller |

There are six places: Home, Topics, Review, Tutor, Progress and Settings, plus About
under More. Choosing a place resets the router stack, so Back only moves within a
place. The tab bar respects `env(safe-area-inset-bottom)`, and pages leave room for it.

## Components

These live in `soft.css` unless noted otherwise.

- `.panel`: a soft-tinted container. Inside it, `.card` and `.stat` turn back to
  `--surface`.
- `.sec__head`: an `h2` on the left and a quiet text button on the right ("All topics").
- `.stats` with `.stat`: a 2×2 grid of number tiles, each a big number, an icon and a
  short label.
- `.meter` with `<i style="width:%">`: a thin progress bar that takes `--c` as its
  colour.
- `.go`: the square "›" button at the end of a card, coloured with `--c`.
- `.chip` and `.chip--on`: choice pills (language, level, theme).
- `.button`, `.button--primary` and `.button--danger`: filled, no border.
- Home only (`screens/Home.svelte`):
  - `.hcard`: a topic card with an icon on a tinted art area, a title, a progress
    meter and a go button.
  - `.skill`: a skill tile with an icon on a white square, text, a meter and a count.
  - The progress ring.
  - `.cal`: the practice calendar, 7 rows by 20 weeks.
- Shell only (`App.svelte`): `.rail`, `.rail__nav`, `.rail__promo`, `.tabbar` and
  `.tabbar__menu`.

## Screens

Every screen is now on the soft layer. Each top-level screen opens with a
`.page-head`: a tinted icon square, the title, and one line under it.

| Screen | What it looks like |
|---|---|
| Home | Summary: suggested topics, the four skills, a level panel with a ring and stat tiles, Review, and a 20-week calendar. |
| Topics | Skill filter chips (All skills plus the four types) over a grid of topic cards. Each card has an icon, a meter and a go button. A filter replaces the route, so Back doesn't step through filters. |
| Practice | Type icon and kicker, then the exercise card tinted in the type's colour. |
| Session | A segmented step bar (one segment per exercise, tinted right, wrong or skipped), and a summary panel with a ring and three stat tiles. |
| Exercises | Answers are `.tile`s: filled, borderless, tinted green when right and red when wrong. Word pairs keep rows lined up. Hints use `.note` with the bulb icon. The result bar is a tinted strip with the tick or cross icon. |
| Review | A panel with the count and "Go over N now", then `.list` rows. Each row opens just that exercise. |
| Progress | Ring and stat tiles, meters per skill and per topic, and a year-long calendar (20 weeks on a phone). |
| Tutor | Chat list in a soft side panel (behind "Earlier chats" on a phone), a soft conversation area with `--frost-deep` user bubbles and `--surface` tutor bubbles, and starter chips built from this level's topics. The sidebar's tutor card is hidden here. |
| Settings | Grouped panels with icon headings: Learning (with appearance), Exercises, Tutor, and Your progress. |
| About | A panel with what the app is, and a credits list (Wiktionary and kaikki.org, Fluent Emoji, fonts). |
| Welcome | One panel under a large owl. |

Shared components:
- `components/Ring.svelte` is the progress ring.
- `components/Calendar.svelte` is the practice calendar.
- `lib/activity.ts` has the streak, totals and calendar maths.
- `typeMeta()` in `lib/api.ts` gives each exercise type's label, icon and colour.

## Checking a change

- `npm run check` must be clean.
- Look at the browser preview at 1440px and 390px, in light and dark.
  - `?preview=<screen>` opens one screen. `theme=dark`, `lang=Ukrainian`, `type=<exercise type>` and `tutor=1` (a connected tutor with two old chats) change what it shows.
  - Top-level screens open as places. Practice and Session open on top of Home.
- No system emoji may be left in the UI: `grep -rnP '[\x{1F300}-\x{1FAFF}]' src/screens src/components src/exercises src/App.svelte` should find nothing.
- Icons were run through `npx svgo@3 --multipass` (752 KB down to about 570 KB, with no visible change). Run it again on any new icon.
- `cargo test` must pass for any Rust change.
- `npx tauri build --debug --no-bundle` must build.
