<script lang="ts">
  // Exercises the learner has got wrong and not yet right, at this level.
  import { api, typeMeta, type ExerciseInfo } from '../lib/api';
  import { router } from '../lib/router.svelte';
  import { session } from '../lib/session.svelte';
  import Icon from '../components/Icon.svelte';

  const s = session.settings;
  const failed = api.failedExercises(session.userId, s.language, s.difficulty);
  const BATCH = 15;

  function retry(queue: ExerciseInfo[], title = 'Review mistakes') {
    router.push({ name: 'session', title, queue, icon: 'review' });
  }
</script>

<header class="page-head">
  <span class="page-head__icon"><Icon name="review" size={34} /></span>
  <div class="page-head__text">
    <h1>Review</h1>
    <p>Exercises you've got wrong and haven't managed yet, in {s.language} at {s.difficulty.toLowerCase()} level.</p>
  </div>
</header>

{#await failed}
  <p class="muted">Loading…</p>
{:then list}
  {#if !list.length}
    <section class="panel empty-state">
      <Icon name="right" size={48} />
      <div>
        <h2>Nothing to review</h2>
        <p class="muted">Anything you get wrong will turn up here, so you can have another go at it later.</p>
      </div>
    </section>
  {:else}
    <section class="panel go-panel">
      <div>
        <h2>{list.length} to go over</h2>
        <p class="muted">{list.length > BATCH ? `They come in sets of ${BATCH}, oldest first.` : 'Get one right and it leaves this list.'}</p>
      </div>
      <button class="button button--primary" onclick={() => retry(list.slice(0, BATCH))}>
        Go over {Math.min(BATCH, list.length)} now
      </button>
    </section>

    <ul class="list">
      {#each list as e (e.id)}
        {@const m = typeMeta(e.exercise_type)}
        <li>
          <button onclick={() => retry([e], e.topic_name ?? 'Review mistakes')}>
            <span class="icon-sq" style="--c: {m?.color}"><Icon name={m?.icon ?? 'books'} size={22} /></span>
            <span class="row__text"><b>{m?.label}</b><small class="muted">{e.topic_name}</small></span>
            <span class="go" style="--c: {m?.color}" aria-hidden="true">›</span>
          </button>
        </li>
      {/each}
    </ul>
  {/if}
{/await}

<style>
  .go-panel, .empty-state { display: flex; align-items: center; gap: 1rem 1.2rem; flex-wrap: wrap; margin-bottom: 1.2rem; }
  .go-panel > div, .empty-state > div { flex: 1; min-width: 14rem; }
  h2 { margin: 0; }
  .panel p { margin: .2rem 0 0; }
  .row__text { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .row__text small { font-size: .82rem; }
  .list .go { width: 1.9rem; height: 1.9rem; font-size: 1.15rem; opacity: 0; transition: opacity .15s; }
  .list button:hover .go, .list button:focus-visible .go { opacity: 1; }
  @media (hover: none) { .list .go { opacity: 1; background: var(--soft-2); color: var(--ink-soft); } }
</style>
