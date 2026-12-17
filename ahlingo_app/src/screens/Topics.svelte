<script lang="ts">
  // Every topic at the current level. The chips narrow it to one skill: with
  // a skill picked, a topic opens endless practice of that type; with "All",
  // it opens a mixed set.
  import Icon, { topicIcon } from '../components/Icon.svelte';
  import { api, EXERCISE_TYPES, typeMeta, type ExerciseType, type TopicProgress } from '../lib/api';
  import { router } from '../lib/router.svelte';
  import { session } from '../lib/session.svelte';
  import { percent } from '../lib/util';

  let { exerciseType }: { exerciseType: ExerciseType | null } = $props();

  const s = session.settings;
  const meta = $derived(exerciseType ? typeMeta(exerciseType) : undefined);
  const topics = $derived(api.topicsWithProgress(session.userId, s.language, s.difficulty, exerciseType));

  function filter(type: ExerciseType | null) {
    router.replace({ name: 'topics', exerciseType: type });
  }

  async function open(t: TopicProgress) {
    if (exerciseType) {
      router.push({ name: 'practice', exerciseType, topicId: t.id, topicName: t.topic });
    } else {
      const queue = await api.studySet(session.userId, t.id, s.language, s.difficulty, 12);
      router.push({ name: 'session', title: t.topic, queue });
    }
  }
</script>

<header class="page-head" style="--c: {meta?.color ?? 'var(--frost)'}">
  <span class="page-head__icon"><Icon name={meta?.icon ?? 'books'} size={34} /></span>
  <div class="page-head__text">
    <h1>{meta ? meta.label : 'Topics'}</h1>
    <p>{s.language}, {s.difficulty.toLowerCase()}. {meta ? meta.blurb + '.' : 'Each topic gives you a mixed set of exercises.'}</p>
  </div>
</header>

<div class="chips filters" role="group" aria-label="Skill">
  <button class="chip" class:chip--on={!exerciseType} onclick={() => filter(null)}>All skills</button>
  {#each EXERCISE_TYPES as t (t.type)}
    <button class="chip" class:chip--on={exerciseType === t.type} style="--chip: {t.color}" onclick={() => filter(t.type)}>
      <Icon name={t.icon} size={18} />{t.label}
    </button>
  {/each}
</div>

{#await topics}
  <p class="muted">Loading topics…</p>
{:then list}
  {#if !list.length}
    <p class="empty">No exercises for {s.language} at {s.difficulty} yet.</p>
  {/if}
  <div class="tgrid">
    {#each list as t, i (t.id)}
      <button class="tcard" style="--c: var(--c{i % 4})" onclick={() => open(t)}>
        <span class="tcard__art"><Icon name={topicIcon(t.topic)} size={40} /></span>
        <span class="tcard__body">
          <b>{t.topic}</b>
          <small>{#if t.attempted}{t.correct} of {t.total} mastered{:else}Not started yet{/if}</small>
          <span class="meter"><i style="width: {percent(t.correct, t.total)}%"></i></span>
        </span>
        <span class="go" aria-hidden="true">›</span>
      </button>
    {/each}
  </div>
{:catch e}
  <p class="error">{e}</p>
{/await}

<style>
  .filters { margin-bottom: 1.2rem; }
  .filters .chip { display: inline-flex; align-items: center; gap: .35rem; padding: .35rem .85rem; }
  .tgrid { display: grid; grid-template-columns: repeat(auto-fill, minmax(17rem, 1fr)); gap: .9rem; }
  .tcard { display: flex; align-items: center; gap: .9rem; padding: .8rem .9rem .8rem .8rem; border: 0; border-radius: var(--r-card); background: color-mix(in srgb, var(--c) 10%, var(--surface)); color: var(--ink); font: inherit; text-align: left; cursor: pointer; transition: background .15s; }
  .tcard:hover { background: color-mix(in srgb, var(--c) 18%, var(--surface)); }
  .tcard__art { display: grid; place-items: center; width: 3.6rem; height: 3.6rem; border-radius: 16px; background: var(--surface); flex: none; }
  .tcard__body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: .2rem; }
  .tcard__body b { line-height: 1.25; }
  .tcard__body small { color: var(--ink-soft); font-size: .8rem; }
  .tcard__body .meter { margin-top: .3rem; }
  .error { color: var(--stop); }
  @media (max-width: 720px) {
    .filters { flex-wrap: nowrap; overflow-x: auto; margin-inline: -1rem; padding: 0 1rem .2rem; scrollbar-width: none; }
    .filters .chip { flex: none; }
    .tgrid { grid-template-columns: minmax(0, 1fr); gap: .6rem; }
  }
</style>
