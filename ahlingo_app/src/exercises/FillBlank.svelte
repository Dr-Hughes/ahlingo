<script lang="ts">
  import { untrack } from 'svelte';
  import type { ExerciseDetail, FillBlankRow } from '../lib/api';
  import { shuffle } from '../lib/util';
  import { speak } from '../lib/speech';
  import { session } from '../lib/session.svelte';
  import Icon from '../components/Icon.svelte';

  let { detail, onanswer }: { detail: ExerciseDetail<FillBlankRow>; onanswer: (correct: boolean) => void } = $props();

  const row = untrack(() => detail.rows[0]);
  const options = shuffle([
    { text: row.correct_answer, why: row.explanation ?? null, right: true },
    { text: row.incorrect_1, why: row.why_wrong_1 ?? null, right: false },
    { text: row.incorrect_2, why: row.why_wrong_2 ?? null, right: false },
  ]);
  const [before, after] = (() => {
    const i = row.sentence.indexOf('_');
    return i < 0 ? [row.sentence, ''] : [row.sentence.slice(0, i), row.sentence.slice(i + 1)];
  })();

  let picked = $state<number | null>(null);

  function choose(i: number) {
    if (picked !== null) return;
    picked = i;
    speak(before + row.correct_answer + after, session.settings.language);
    onanswer(options[i].right);
  }
</script>

<p class="muted prompt">Choose the word that fills the gap.</p>
<p class="sentence">
  {before}<span class="gap" class:gap--filled={picked !== null}>{picked !== null ? row.correct_answer : '  '}</span>{after}
</p>
{#if row.translation}
  <p class="muted translation">{row.translation}</p>
{/if}

<div class="options">
  {#each options as opt, i}
    <button
      class="tile option"
      class:tile--right={picked !== null && opt.right}
      class:tile--wrong={picked === i && !opt.right}
      disabled={picked !== null}
      onclick={() => choose(i)}
    >
      {opt.text}
    </button>
  {/each}
</div>

{#if picked !== null}
  {@const why = options[picked].right ? options[picked].why : (options[picked].why ?? row.explanation)}
  {#if why}
    <p class="note"><Icon name="tip" size={22} /><span>{why}</span></p>
  {/if}
{/if}

<style>
  .prompt { margin: 0; }
  .sentence { font-size: 1.35rem; font-weight: 800; margin: .5rem 0; line-height: 1.6; }
  .gap { display: inline-block; min-width: 4.5rem; margin: 0 .15rem; padding: 0 .5rem; border-radius: 10px; background: var(--surface); text-align: center; }
  .gap--filled { background: color-mix(in srgb, var(--go) 22%, var(--surface)); }
  .translation { margin: 0 0 1.2rem; }
  .options { display: grid; gap: .6rem; }
  .option { font-weight: 800; font-size: 1.05rem; }
</style>
