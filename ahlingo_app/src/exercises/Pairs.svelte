<script lang="ts">
  import { untrack } from 'svelte';
  import type { ExerciseDetail, PairRow } from '../lib/api';
  import { shuffle } from '../lib/util';
  import { speak } from '../lib/speech';
  import { session, languageTag } from '../lib/session.svelte';

  let { detail, onanswer }: { detail: ExerciseDetail<PairRow>; onanswer: (correct: boolean) => void } = $props();

  type Card = { pair: number; text: string };
  // Each exercise mounts this component afresh, so read it once.
  const rows = untrack(() => detail.rows);
  const left: Card[] = shuffle(rows.map((r, i) => ({ pair: i, text: r.language_2_content })));
  const right: Card[] = shuffle(rows.map((r, i) => ({ pair: i, text: r.language_1_content })));

  let pickedLeft = $state<number | null>(null);
  let pickedRight = $state<number | null>(null);
  let matched = $state<Set<number>>(new Set());
  let wrong = $state<{ l: number; r: number } | null>(null);
  let mistakes = $state(0);

  function pick(side: 'l' | 'r', pair: number) {
    if (matched.has(pair) || wrong) return;
    if (side === 'l') {
      pickedLeft = pair;
      speak(left.find(c => c.pair === pair)!.text, session.settings.language);
    } else pickedRight = pair;
    if (pickedLeft === null || pickedRight === null) return;
    if (pickedLeft === pickedRight) {
      matched = new Set([...matched, pickedLeft]);
      pickedLeft = pickedRight = null;
      if (matched.size === rows.length) onanswer(mistakes === 0);
    } else {
      mistakes++;
      wrong = { l: pickedLeft, r: pickedRight };
      setTimeout(() => {
        wrong = null;
        pickedLeft = pickedRight = null;
      }, 700);
    }
  }

  function cls(side: 'l' | 'r', pair: number): string {
    if (matched.has(pair)) return 'tile--done';
    if (wrong && (side === 'l' ? wrong.l : wrong.r) === pair) return 'tile--wrong tile--shake';
    if ((side === 'l' ? pickedLeft : pickedRight) === pair) return 'tile--on';
    return '';
  }
</script>

<p class="muted prompt">Match each {session.settings.language} word with its English meaning.</p>
<div class="columns" style="--rows: {rows.length}">
  {#each left as card (card.pair)}
    <button class="tile pair {cls('l', card.pair)}" lang={languageTag(session.settings.language)} disabled={matched.has(card.pair)} onclick={() => pick('l', card.pair)}>
      {card.text}
    </button>
  {/each}
  {#each right as card (card.pair)}
    <button class="tile pair {cls('r', card.pair)}" lang="en" disabled={matched.has(card.pair)} onclick={() => pick('r', card.pair)}>
      {card.text}
    </button>
  {/each}
</div>
<p class="muted tally" aria-live="polite">{matched.size} / {rows.length} matched{mistakes ? ` · ${mistakes} mistake${mistakes > 1 ? 's' : ''}` : ''}</p>

<style>
  .prompt { margin: 0 0 1rem; }
  /* left column then right column, filled top to bottom, so rows line up */
  .columns { display: grid; grid-template-columns: 1fr 1fr; grid-template-rows: repeat(var(--rows), auto); grid-auto-flow: column; gap: .6rem .7rem; }
  .pair { min-height: 3.2rem; text-align: center; }
  .tally { text-align: center; margin: 1rem 0 0; font-size: .9rem; }
</style>
