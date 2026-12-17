<script lang="ts">
  import { untrack } from 'svelte';
  import type { ConversationRow, ExerciseDetail } from '../lib/api';
  import { shuffle } from '../lib/util';
  import { canSpeak, speak } from '../lib/speech';
  import { session } from '../lib/session.svelte';
  import Icon from '../components/Icon.svelte';

  let { detail, onanswer }: { detail: ExerciseDetail<ConversationRow>; onanswer: (correct: boolean) => void } = $props();

  const d = untrack(() => detail);
  const speakers = [...new Set(d.rows.map(r => r.speaker))];
  const options = shuffle([
    { text: d.summary ?? '', right: true },
    ...(d.distractors ?? []).map(text => ({ text, right: false })),
  ]).filter(o => o.text);

  let picked = $state<number | null>(null);
  let showTranslations = $state(false);
  const hasTranslations = d.rows.some(r => typeof r.translation === 'string' && r.translation);
  const voice = canSpeak(session.settings.language);

  function choose(i: number) {
    if (picked !== null) return;
    picked = i;
    onanswer(options[i].right);
  }
</script>

<div class="dialogue">
  {#each d.rows as turn}
    {@const side = speakers.indexOf(turn.speaker) % 2 === 0 ? 'left' : 'right'}
    <div class="turn turn--{side}">
      <span class="speaker">{turn.speaker}</span>
      <div class="bubble">
        {turn.message}
        {#if voice}
          <button class="say" aria-label="Listen" onclick={() => speak(turn.message, session.settings.language)}><Icon name="speak" size={18} /></button>
        {/if}
        {#if showTranslations && turn.translation}
          <div class="muted gloss">{turn.translation}</div>
        {/if}
      </div>
    </div>
  {/each}
</div>
{#if hasTranslations}
  <button class="button small" onclick={() => (showTranslations = !showTranslations)}>
    {showTranslations ? 'Hide' : 'Show'} translations
  </button>
{/if}

<h3>What is this conversation about?</h3>
<div class="options">
  {#each options as opt, i}
    <button
      class="tile"
      class:tile--right={picked !== null && opt.right}
      class:tile--wrong={picked === i && !opt.right}
      disabled={picked !== null}
      onclick={() => choose(i)}
    >
      {opt.text}
    </button>
  {/each}
</div>

<style>
  .dialogue { display: flex; flex-direction: column; gap: .7rem; margin-bottom: 1rem; }
  .turn { display: flex; flex-direction: column; max-width: 85%; }
  .turn--left { align-self: flex-start; }
  .turn--right { align-self: flex-end; align-items: flex-end; }
  .speaker { font-size: .8rem; font-weight: 800; color: var(--ink-soft); margin: 0 .5rem .15rem; }
  .bubble { padding: .6rem .9rem; border-radius: 16px; background: var(--surface); }
  .turn--left .bubble { border-top-left-radius: 4px; }
  .turn--right .bubble { border-top-right-radius: 4px; background: color-mix(in srgb, var(--accent, var(--frost)) 26%, var(--surface)); }
  .say { border: 0; background: none; cursor: pointer; padding: 0 0 0 .35rem; vertical-align: -3px; opacity: .8; }
  .say:hover { opacity: 1; }
  .gloss { font-size: .88rem; margin-top: .3rem; }
  .small { margin-bottom: .5rem; padding: .35rem .8rem; font-size: .85rem; }
  h3 { margin-top: 1.2rem; }
  .options { display: grid; gap: .6rem; }
</style>
