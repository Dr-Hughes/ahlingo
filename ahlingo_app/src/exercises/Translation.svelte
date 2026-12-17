<script lang="ts">
  import { untrack } from 'svelte';
  import type { ExerciseDetail, TranslationRow } from '../lib/api';
  import { normalise, shuffle } from '../lib/util';
  import { speak } from '../lib/speech';
  import { session } from '../lib/session.svelte';
  import Icon from '../components/Icon.svelte';

  let { detail, onanswer }: { detail: ExerciseDetail<TranslationRow>; onanswer: (correct: boolean) => void } = $props();

  const row = untrack(() => detail.rows[0]);
  const target = row.language_2_content.trim();
  const words = shuffle(target.split(/\s+/).map((w, i) => ({ id: i, w })));

  let chosen = $state<number[]>([]);
  let submitted = $state(false);
  let correct = $state(false);

  const bank = $derived(words.filter(x => !chosen.includes(x.id)));
  const built = $derived(chosen.map(id => words.find(x => x.id === id)!.w).join(' '));

  function submit() {
    submitted = true;
    correct = normalise(built) === normalise(target);
    speak(target, session.settings.language);
    onanswer(correct);
  }
</script>

<p class="muted prompt">Translate into {session.settings.language}:</p>
<p class="source">{row.language_1_content}</p>

<div class="answer" class:answer--right={submitted && correct} class:answer--wrong={submitted && !correct} aria-live="polite">
  {#each chosen as id (id)}
    <button class="tile word word--placed" disabled={submitted} onclick={() => (chosen = chosen.filter(c => c !== id))}>
      {words.find(x => x.id === id)!.w}
    </button>
  {:else}
    <span class="muted">Tap the words below in order</span>
  {/each}
</div>

{#if submitted && !correct}
  <p class="reveal"><strong>Answer:</strong> {target}</p>
{/if}

{#if !submitted}
  <div class="bank">
    {#each bank as x (x.id)}
      <button class="tile word" onclick={() => (chosen = [...chosen, x.id])}>{x.w}</button>
    {/each}
  </div>
  <div class="actions">
    <button class="button" disabled={!chosen.length} onclick={() => (chosen = [])}>Clear</button>
    <button class="button button--primary" disabled={bank.length > 0} onclick={submit}>Check</button>
  </div>
{/if}

{#if typeof row.grammar_note === 'string' && submitted}
  <p class="note"><Icon name="tip" size={22} /><span>{row.grammar_note}</span></p>
{/if}

<style>
  .prompt { margin: 0; }
  .source { font-size: 1.35rem; font-weight: 800; margin: .3rem 0 1.2rem; }
  .answer {
    min-height: 4rem; padding: .6rem; border-radius: 14px; background: color-mix(in srgb, var(--ink) 4%, transparent);
    display: flex; flex-wrap: wrap; gap: .4rem; align-items: center;
  }
  .answer > .muted { padding-left: .4rem; }
  .answer--right { background: color-mix(in srgb, var(--go) 18%, var(--surface)); }
  .answer--wrong { background: color-mix(in srgb, var(--stop) 16%, var(--surface)); }
  .bank { display: flex; flex-wrap: wrap; gap: .5rem; margin: 1.2rem 0; justify-content: center; }
  .word { width: auto; padding: .5rem .9rem; text-align: center; }
  .word--placed { background: var(--surface); }
  .actions { display: flex; gap: .6rem; justify-content: flex-end; }
  .reveal { margin: .8rem 0 0; }
</style>
