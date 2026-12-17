<script lang="ts">
  // A fixed queue of mixed exercises (study a topic, quick practice, retry
  // mistakes), with a summary at the end.
  import { typeMeta, type ExerciseInfo } from '../lib/api';
  import { router } from '../lib/router.svelte';
  import ExerciseRunner, { type Result } from '../components/ExerciseRunner.svelte';
  import Icon, { topicIcon } from '../components/Icon.svelte';
  import Ring from '../components/Ring.svelte';

  let { title, queue, icon }: { title: string; queue: ExerciseInfo[]; icon?: string } = $props();

  let index = $state(0);
  let results = $state<Result[]>([]);
  const finished = $derived(index >= queue.length);
  const count = (r: Result) => results.filter(x => x === r).length;
  const current = $derived(queue[index]);
  const meta = $derived(current ? typeMeta(current.exercise_type) : undefined);

  function onnext(result: Result) {
    results = [...results, result];
    index++;
  }
</script>

<header class="page-head">
  <span class="page-head__icon"><Icon name={icon ?? topicIcon(title)} size={34} /></span>
  <div class="page-head__text">
    <h1>{title}</h1>
    {#if !finished}<p>Exercise {index + 1} of {queue.length}</p>{:else}<p>All done</p>{/if}
  </div>
</header>

<div class="steps" aria-hidden="true">
  {#each queue as _, i}
    <span class="step step--{results[i] ?? (i === index ? 'now' : 'todo')}"></span>
  {/each}
</div>

{#if !queue.length}
  <p class="empty">Nothing to practise here.</p>
{:else if !finished}
  {#key index}
    <p class="kicker type" style="--c: {meta?.color}">
      <span class="icon-sq"><Icon name={meta?.icon ?? 'books'} size={20} /></span>
      {meta?.label}{#if current.topic_name && current.topic_name !== title} · {current.topic_name}{/if}
    </p>
    <ExerciseRunner exercise={current} {onnext} nextLabel={index + 1 === queue.length ? 'Finish' : 'Next'} />
  {/key}
{:else}
  <section class="panel summary">
    <div class="summary__top">
      <Ring value={count('correct')} total={queue.length} label="right" color="var(--go)" />
      <div>
        <h2 class="with-icon">{#if count('correct') === queue.length}<Icon name="trophy" size={30} />Every one right{:else}Finished{/if}</h2>
        <p class="muted">
          {#if count('incorrect')}The ones you missed are waiting in Review, so you can try them again later.{:else}Nothing new to review from this set.{/if}
        </p>
      </div>
    </div>
    <div class="stats stats--3">
      <div class="stat"><b>{count('correct')} <Icon name="right" size={20} /></b><span>right</span></div>
      <div class="stat"><b>{count('incorrect')} <Icon name="wrong" size={20} /></b><span>to review</span></div>
      <div class="stat"><b>{count('skipped')}</b><span>skipped</span></div>
    </div>
    <div class="actions">
      <button class="button" onclick={() => router.back()}>Done</button>
      {#if count('incorrect')}
        <button class="button button--primary" onclick={() => router.replace({ name: 'mistakes' })}>Review mistakes</button>
      {/if}
    </div>
  </section>
{/if}

<style>
  .steps { display: flex; gap: 4px; margin: -.4rem 0 1.2rem; }
  .step { flex: 1; height: .45rem; border-radius: 999px; background: var(--soft-2); }
  .step--now { background: var(--frost); }
  .step--correct { background: var(--go); }
  .step--incorrect { background: var(--stop); }
  .step--skipped { background: var(--sun); }
  .type { display: flex; align-items: center; gap: .55rem; margin-bottom: .7rem; }
  .type .icon-sq { width: 2rem; height: 2rem; border-radius: 10px; }
  .summary { max-width: 36rem; }
  .summary__top { display: flex; align-items: center; gap: 1.3rem; margin-bottom: 1.1rem; flex-wrap: wrap; }
  .summary__top > div { flex: 1; min-width: 12rem; }
  .summary h2 { margin: 0 0 .3rem; }
  .summary p { margin: 0; }
  .stats--3 { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .actions { display: flex; gap: .6rem; justify-content: flex-end; margin-top: 1.1rem; }
</style>
