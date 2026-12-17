<script lang="ts">
  // The summary home screen. Desktop: main column + side column. Phone: one
  // column in a deliberate order (grid-template-areas at the bottom).
  import { api, EXERCISE_TYPES, type HomeSummary, type TopicProgress, type ExerciseType } from '../lib/api';
  import { router } from '../lib/router.svelte';
  import { session } from '../lib/session.svelte';
  import { updates } from '../lib/updates.svelte';
  import { percent } from '../lib/util';
  import Icon, { topicIcon } from '../components/Icon.svelte';
  import Ring from '../components/Ring.svelte';
  import Calendar from '../components/Calendar.svelte';
  import { byDay, calendar as calendarCells, streak as streakOf, totals } from '../lib/activity';

  const s = session.settings;
  let topics = $state<TopicProgress[]>([]);
  let summary = $state<HomeSummary | null>(null);

  $effect(() => {
    const [uid, lang, level] = [session.userId, s.language, s.difficulty];
    api.topicsWithProgress(uid, lang, level, null).then(t => (topics = t));
    api.homeSummary(uid, lang, level).then(h => (summary = h));
  });

  updates.auto();

  // ---- derived numbers
  const types = $derived(EXERCISE_TYPES.map(t => {
    const p = summary?.perType.find(x => x.type === t.type);
    return { ...t, total: p?.total ?? 0, correct: p?.correct ?? 0 };
  }));
  const total = $derived(types.reduce((n, t) => n + t.total, 0));
  const mastered = $derived(types.reduce((n, t) => n + t.correct, 0));
  const mistakes = $derived(summary?.perType.reduce((n, t) => n + t.mistakes, 0) ?? 0);

  const days = $derived(byDay(summary?.activity ?? []));
  const todayCount = $derived(summary ? days.get(summary.today)?.answered ?? 0 : 0);
  const streak = $derived(summary ? streakOf(days, summary.today) : 0);
  const week = $derived(summary ? totals(days, summary.today, 7) : { answered: 0, correct: 0, active: 0 });

  // Topics to suggest: ones in progress first (most attempted), then unstarted, in order.
  const suggested = $derived([
    ...topics.filter(t => t.attempted > 0 && t.correct < t.total).sort((a, b) => b.attempted - a.attempted),
    ...topics.filter(t => t.attempted === 0),
  ].slice(0, 3));

  const WEEKS = 20;
  const calendar = $derived(summary ? calendarCells(days, summary.today, WEEKS) : []);
  const activeDays = $derived(calendar.filter(c => c.n > 0).length);

  const hour = new Date().getHours();
  const greeting = hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening';
  const dateLabel = new Date().toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' });

  async function studyTopic(t: TopicProgress) {
    const queue = await api.studySet(session.userId, t.id, s.language, s.difficulty, 12);
    if (queue.length) router.push({ name: 'session', title: t.topic, queue });
  }

  async function quickShuffle() {
    const queue = await api.studySet(session.userId, null, s.language, s.difficulty, 10);
    if (queue.length) router.push({ name: 'session', title: 'Mixed practice', queue, icon: 'shuffle' });
  }

  function skill(type: ExerciseType) {
    router.push({ name: 'topics', exerciseType: type });
  }

</script>

<div class="home" class:home--notice={updates.ready}>
  <header class="top">
    <div>
      <h1>{greeting}{session.user ? `, ${session.user.name}` : ''}</h1>
      <p class="muted">{dateLabel}</p>
    </div>
    <button class="top__lang" onclick={() => router.push({ name: 'settings' })} title="Change language or level">
      <Icon name="language" size={22} />
      <span><b>{s.language}</b> · {s.difficulty}</span>
    </button>
  </header>

  {#if updates.ready}
    <section class="notice">
      <Icon name="sparkles" size={28} />
      <p>New exercises have been downloaded. They'll be ready next time you open AhLingo, or you can restart now.</p>
      <button class="button button--primary" onclick={() => api.restartApp()}>Restart now</button>
    </section>
  {/if}

  <section class="panel level" aria-labelledby="h-level">
    <div class="sec__head"><h2 id="h-level">{s.language}, {s.difficulty.toLowerCase()}</h2><button onclick={() => router.reset({ name: 'stats' })}>All progress</button></div>
    <div class="level__top">
      <Ring value={mastered} {total} label="mastered" />
      <p class="level__pct"><b>{percent(mastered, total)}%</b> of this level done. Each exercise counts once you've got it right.</p>
    </div>
    <div class="stats">
      <div class="stat"><b>{streak} <Icon name="streak" size={20} /></b><span>day streak</span></div>
      <div class="stat"><b>{todayCount} <Icon name="today" size={20} /></b><span>answered today</span></div>
      <div class="stat"><b>{week.answered ? `${percent(week.correct, week.answered)}%` : '–'} <Icon name="accuracy" size={20} /></b><span>right this week</span></div>
      <div class="stat"><b>{week.answered} <Icon name="calendar" size={20} /></b><span>answered this week</span></div>
    </div>
    <button class="button button--primary quick" onclick={quickShuffle}><Icon name="shuffle" size={22} /> Quick mixed practice</button>
  </section>

  <section class="continue" aria-labelledby="h-continue">
    <div class="sec__head"><h2 id="h-continue">Pick up a topic</h2><button onclick={() => router.reset({ name: 'topics', exerciseType: null })}>All topics</button></div>
    <div class="hcards">
      {#each suggested as t, i (t.id)}
        <button class="hcard hcard--{i}" onclick={() => studyTopic(t)}>
          <span class="hcard__art"><Icon name={topicIcon(t.topic)} size={72} /></span>
          <b class="hcard__title">{t.topic}</b>
          <span class="hcard__foot">
            <span class="hcard__meta">
              {#if t.attempted}{t.correct} of {t.total} mastered{:else}Not started yet{/if}
              <span class="meter"><i style="width: {percent(t.correct, t.total)}%"></i></span>
            </span>
            <span class="go" aria-hidden="true">›</span>
          </span>
        </button>
      {/each}
    </div>
  </section>

  <section class="skills" aria-labelledby="h-skills">
    <div class="sec__head"><h2 id="h-skills">Practise one skill</h2></div>
    <div class="skills__grid">
      {#each types as t, i (t.type)}
        <button class="skill" style="--c: {t.color}" onclick={() => skill(t.type)}>
          <span class="skill__icon"><Icon name={t.icon} size={34} /></span>
          <span class="skill__text">
            <b>{t.label}</b>
            <small>{t.blurb}</small>
            <span class="meter"><i style="width: {percent(t.correct, t.total)}%"></i></span>
          </span>
          <span class="skill__n">{t.correct}<small>/{t.total}</small></span>
        </button>
      {/each}
    </div>
  </section>

  <section class="panel review" aria-labelledby="h-review">
    <div class="review__row">
      <Icon name="review" size={40} />
      <div>
        <h2 id="h-review">Review mistakes</h2>
        <p class="muted">{mistakes ? `${mistakes} exercise${mistakes === 1 ? '' : 's'} you haven't got right yet.` : 'Nothing waiting for you at the moment.'}</p>
      </div>
    </div>
    {#if mistakes}<button class="button" onclick={() => router.reset({ name: 'mistakes' })}>Go over them</button>{/if}
  </section>

  <section class="year" aria-labelledby="h-year">
    <div class="sec__head"><h2 id="h-year">Practice days</h2><span class="muted">{activeDays} in the last {WEEKS} weeks</span></div>
    <div class="cal"><Calendar cells={calendar} label="Practice calendar: {activeDays} active days in the last {WEEKS} weeks" /></div>
  </section>
</div>

<style>
  .home {
    display: grid; gap: 1.8rem 1.6rem; align-items: start;
    grid-template-columns: minmax(0, 1fr) 21.5rem;
    grid-template-areas: 'top top' 'continue level' 'skills level' 'skills review' 'year review';
  }
  .home--notice { grid-template-areas: 'top top' 'notice notice' 'continue level' 'skills level' 'skills review' 'year review'; }
  .top { grid-area: top; display: flex; align-items: center; gap: .6rem 1rem; flex-wrap: wrap; }
  .top h1 { margin: 0; } .top p { margin: 0; font-size: .85rem; }
  .top__lang { margin-left: auto; display: flex; align-items: center; gap: .55rem; padding: .55rem 1rem; border: 0; border-radius: 999px; background: var(--soft); color: var(--ink); font: inherit; cursor: pointer; }
  .top__lang:hover { background: var(--soft-2); }
  .notice { grid-area: notice; display: flex; align-items: center; gap: 1rem; flex-wrap: wrap; padding: .9rem 1.2rem; border-radius: var(--r-card); background: color-mix(in srgb, var(--sun-dark) 16%, var(--surface)); }
  .notice p { flex: 1; margin: 0; min-width: 14rem; }
  .level { grid-area: level; } .continue { grid-area: continue; } .skills { grid-area: skills; }
  .review { grid-area: review; } .year { grid-area: year; }
  section h2 { margin: 0; }

  /* level panel */
  .level__top { display: flex; align-items: center; gap: 1rem; margin-bottom: 1rem; }
  .level__pct { margin: 0; color: var(--ink-soft); font-size: .9rem; line-height: 1.4; }
  .level__pct b { display: block; color: var(--ink); font-size: 1.6rem; }
  .quick { display: flex; align-items: center; justify-content: center; gap: .5rem; width: 100%; margin-top: 1rem; padding: .75rem 1rem; }

  /* suggested topics */
  .hcards { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1.1rem; }
  .hcard { --c: var(--c0); display: flex; flex-direction: column; gap: .15rem; padding: .7rem .7rem 1rem; border: 0; border-radius: 20px; background: var(--soft); color: var(--ink); font: inherit; text-align: left; cursor: pointer; transition: background .15s; }
  .hcard--1 { --c: var(--c1); } .hcard--2 { --c: var(--c2); }
  .hcard:hover { background: var(--soft-2); }
  .hcard__art { display: grid; place-items: center; height: 8.5rem; border-radius: 14px; background: color-mix(in srgb, var(--c) 22%, var(--surface)); margin-bottom: .6rem; }
  .hcard__title { padding: 0 .4rem; font-size: 1rem; line-height: 1.25; min-height: 2.5em; }
  .hcard__foot { display: flex; align-items: flex-end; gap: .6rem; padding: .6rem .4rem 0; margin-top: auto; }
  .hcard__meta { flex: 1; display: flex; flex-direction: column; gap: .35rem; font-size: .8rem; color: var(--ink-soft); }
  .hcard .meter i { background: var(--c); }

  /* skills */
  .skills__grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .8rem; }
  .skill { display: flex; align-items: center; gap: .9rem; padding: .9rem 1rem; border: 0; border-radius: 18px; background: color-mix(in srgb, var(--c) 11%, var(--surface)); color: var(--ink); font: inherit; text-align: left; cursor: pointer; }
  .skill:hover { background: color-mix(in srgb, var(--c) 19%, var(--surface)); }
  .skill__icon { display: grid; place-items: center; width: 3.2rem; height: 3.2rem; border-radius: 14px; background: var(--surface); flex: none; }
  .skill__text { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: .15rem; }
  .skill__text small { color: var(--ink-soft); font-size: .8rem; }
  .skill__text .meter { margin-top: .35rem; }
  .skill__n { font-weight: 800; font-size: 1.1rem; } .skill__n small { color: var(--ink-soft); font-size: .75rem; }

  /* review */
  .review__row { display: flex; align-items: center; gap: .9rem; }
  .review__row p { margin: .15rem 0 0; font-size: .9rem; }
  .review .button { margin-top: .9rem; }

  .cal { max-width: 32rem; }

  /* narrower desktop: the side column moves under the main one */
  @media (max-width: 1250px) {
    .home { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); grid-template-areas: 'top top' 'level review' 'level year' 'continue continue' 'skills skills'; }
    .home--notice { grid-template-areas: 'top top' 'notice notice' 'level review' 'level year' 'continue continue' 'skills skills'; }
  }

  /* phone */
  @media (max-width: 720px) {
    .home { grid-template-columns: minmax(0, 1fr); gap: 1.4rem; grid-template-areas: 'top' 'level' 'continue' 'skills' 'review' 'year'; }
    .home--notice { grid-template-areas: 'top' 'notice' 'level' 'continue' 'skills' 'review' 'year'; }
    .top__lang { margin-left: 0; }
    .cal { max-width: none; }
    .hcards { display: flex; overflow-x: auto; scroll-snap-type: x mandatory; gap: .9rem; margin-inline: -1rem; padding: 0 1rem .4rem; scrollbar-width: none; }
    .hcards::-webkit-scrollbar { display: none; }
    .hcard { flex: 0 0 78%; scroll-snap-align: center; }
    .hcard__art { height: 7.5rem; }
    .skills__grid { grid-template-columns: minmax(0, 1fr); }
  }
</style>
