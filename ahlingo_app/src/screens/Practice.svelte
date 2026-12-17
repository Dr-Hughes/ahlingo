<script lang="ts">
  // Endless practice of one exercise type within one topic.
  import { api, typeMeta, type ExerciseInfo, type ExerciseType } from '../lib/api';
  import Icon from '../components/Icon.svelte';
  import { session } from '../lib/session.svelte';
  import ExerciseRunner, { type Result } from '../components/ExerciseRunner.svelte';

  let { exerciseType, topicId, topicName }: { exerciseType: ExerciseType; topicId: number; topicName: string } = $props();

  const s = session.settings;
  // svelte-ignore state_referenced_locally
  const meta = typeMeta(exerciseType);
  let exercise = $state<ExerciseInfo | null>(null);
  let done = $state(false);
  let streak = $state({ correct: 0, total: 0 });
  const recent: number[] = [];

  async function next() {
    // svelte-ignore state_referenced_locally
    const e = await api.nextExercise(session.userId, topicId, s.language, s.difficulty, exerciseType, recent.slice(-8));
    if (!e) done = true;
    else {
      recent.push(e.id);
      exercise = e;
    }
  }

  function onnext(result: Result) {
    if (result !== 'skipped') streak = { correct: streak.correct + (result === 'correct' ? 1 : 0), total: streak.total + 1 };
    next();
  }

  next();
</script>

<header class="page-head" style="--c: {meta?.color}">
  <span class="page-head__icon"><Icon name={meta?.icon ?? 'books'} size={34} /></span>
  <div class="page-head__text">
    <p class="kicker">{meta?.label}</p>
    <h1>{topicName}</h1>
  </div>
  {#if streak.total}<span class="score"><b>{streak.correct}</b> of {streak.total} right so far</span>{/if}
</header>

{#if done}
  <p class="empty">No exercises here yet.</p>
{:else if exercise}
  {#key exercise.id}
    <ExerciseRunner {exercise} {onnext} />
  {/key}
{/if}

<style>
  .score { padding: .4rem .9rem; border-radius: 999px; background: var(--soft); color: var(--ink-soft); font-size: .88rem; font-weight: 700; }
  .score b { color: var(--ink); }
</style>
