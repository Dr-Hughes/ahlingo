<script lang="ts">
  // Renders one exercise of any type, records the attempt, and shows the
  // result with a Next button. Practice and Session screens both use it.
  import { api, typeMeta, type ExerciseDetail, type ExerciseInfo } from '../lib/api';
  import Icon from './Icon.svelte';
  import { session } from '../lib/session.svelte';
  import { reportExercise } from '../lib/report';
  import Pairs from '../exercises/Pairs.svelte';
  import Translation from '../exercises/Translation.svelte';
  import FillBlank from '../exercises/FillBlank.svelte';
  import Conversation from '../exercises/Conversation.svelte';

  export type Result = 'correct' | 'incorrect' | 'skipped';

  let { exercise, onnext, nextLabel = 'Next' }: {
    exercise: ExerciseInfo;
    onnext: (result: Result) => void;
    nextLabel?: string;
  } = $props();

  let result = $state<Result | null>(null);
  let error = $state<string | null>(null);

  // Callers wrap this component in {#key exercise.id}, so it remounts per exercise.
  // svelte-ignore state_referenced_locally
  const detail: Promise<ExerciseDetail<any> | null> = api.exerciseDetail<any>(exercise.id).catch(e => {
    error = String(e);
    return null;
  });

  async function answered(correct: boolean) {
    result = correct ? 'correct' : 'incorrect';
    try {
      await api.recordAttempt(session.userId, exercise.id, correct);
    } catch (e) {
      console.error('could not record attempt', e);
    }
  }
</script>

<article class="card exercise" style="--accent: {typeMeta(exercise.exercise_type)?.color ?? 'var(--frost)'}">
  {#await detail}
    <p class="muted">Loading…</p>
  {:then d}
    {#if !d || error}
      <p>Could not load this exercise. {error}</p>
    {:else}
      {#if d.info.exercise_type === 'pairs'}
            <Pairs detail={d} onanswer={answered} />
      {:else if d.info.exercise_type === 'translation'}
            <Translation detail={d} onanswer={answered} />
      {:else if d.info.exercise_type === 'fill_in_blank'}
            <FillBlank detail={d} onanswer={answered} />
      {:else if d.info.exercise_type === 'conversation'}
            <Conversation detail={d} onanswer={answered} />
      {/if}
    {/if}
  {/await}
</article>

<div class="bar" class:bar--right={result === 'correct'} class:bar--wrong={result === 'incorrect'} aria-live="polite">
  {#if result === 'correct'}
    <strong><Icon name="right" size={26} /> That's right</strong>
  {:else if result === 'incorrect'}
    <strong><Icon name="wrong" size={26} /> Not quite</strong>
  {:else}
    <button class="button" onclick={() => onnext('skipped')}>Skip</button>
  {/if}
  {#if result}
    <button class="button button--primary" onclick={() => onnext(result!)}>{nextLabel}</button>
  {/if}
</div>

<p class="report">
  <button class="link" onclick={() => reportExercise(exercise)}>Something wrong with this exercise?</button>
</p>

<style>
  .exercise { padding: 1.3rem 1.4rem; }
  .bar {
    display: flex; align-items: center; justify-content: space-between; gap: 1rem;
    margin-top: 1rem; padding: .75rem .9rem .75rem 1.1rem; border-radius: var(--r-card);
  }
  .bar:not(.bar--right):not(.bar--wrong) { justify-content: flex-end; padding: 0; }
  .bar--right { background: color-mix(in srgb, var(--go) 16%, var(--surface)); }
  .bar--wrong { background: color-mix(in srgb, var(--stop) 14%, var(--surface)); }
  .bar strong { display: flex; align-items: center; gap: .55rem; font-size: 1.1rem; }
  .bar .button--primary { min-width: 7rem; }
  .report { margin: .8rem 0 0; text-align: right; font-size: .82rem; }
  .report .link { color: var(--ink-soft); }
  @media (max-width: 720px) { .exercise { padding: 1.1rem 1rem; } }
</style>
