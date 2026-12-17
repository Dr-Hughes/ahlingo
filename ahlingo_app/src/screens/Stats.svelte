<script lang="ts">
  // Progress at the current language and level: overall, per skill, per
  // topic, and a year of practice days.
  import { api, EXERCISE_TYPES, type HomeSummary, type TopicProgress } from '../lib/api';
  import { session } from '../lib/session.svelte';
  import { percent } from '../lib/util';
  import { byDay, calendar, streak, totals } from '../lib/activity';
  import Icon, { topicIcon } from '../components/Icon.svelte';
  import Ring from '../components/Ring.svelte';
  import Calendar from '../components/Calendar.svelte';

  const s = session.settings;
  let summary = $state<HomeSummary | null>(null);
  let topics = $state<TopicProgress[]>([]);
  api.homeSummary(session.userId, s.language, s.difficulty).then(h => (summary = h));
  api.topicsWithProgress(session.userId, s.language, s.difficulty, null).then(t => (topics = t));

  // A year on wide screens, 20 weeks on a phone so the squares stay tappable-size.
  const phone = window.matchMedia('(max-width: 720px)');
  let weeks = $state(phone.matches ? 20 : 52);
  phone.addEventListener('change', e => (weeks = e.matches ? 20 : 52));

  const types = $derived(EXERCISE_TYPES.map(t => {
    const p = summary?.perType.find(x => x.type === t.type);
    return { ...t, total: p?.total ?? 0, correct: p?.correct ?? 0, attempted: p?.attempted ?? 0 };
  }));
  const total = $derived(types.reduce((n, t) => n + t.total, 0));
  const mastered = $derived(types.reduce((n, t) => n + t.correct, 0));
  const attempted = $derived(types.reduce((n, t) => n + t.attempted, 0));
  const days = $derived(byDay(summary?.activity ?? []));
  const year = $derived(summary ? totals(days, summary.today, 365) : { answered: 0, correct: 0, active: 0 });
  const cells = $derived(summary ? calendar(days, summary.today, weeks) : []);
  const active = $derived(cells.filter(c => c.n > 0).length);
</script>

<header class="page-head">
  <span class="page-head__icon"><Icon name="progress" size={34} /></span>
  <div class="page-head__text">
    <h1>Progress</h1>
    <p>{s.language}, {s.difficulty.toLowerCase()}</p>
  </div>
</header>

<div class="grid">
  <section class="panel overview" aria-labelledby="h-over">
    <h2 id="h-over">This level</h2>
    <div class="overview__top">
      <Ring value={mastered} {total} label="mastered" />
      <div class="stats">
        <div class="stat"><b>{summary ? streak(days, summary.today) : 0} <Icon name="streak" size={20} /></b><span>day streak</span></div>
        <div class="stat"><b>{attempted} <Icon name="level" size={20} /></b><span>exercises tried</span></div>
        <div class="stat"><b>{year.answered ? `${percent(year.correct, year.answered)}%` : '–'} <Icon name="accuracy" size={20} /></b><span>answers right this year</span></div>
        <div class="stat"><b>{year.active} <Icon name="calendar" size={20} /></b><span>days practised this year</span></div>
      </div>
    </div>
  </section>

  <section class="skills" aria-labelledby="h-skills">
    <h2 id="h-skills">By skill</h2>
    <ul class="list">
      {#each types as t (t.type)}
        <li><div>
          <span class="icon-sq" style="--c: {t.color}"><Icon name={t.icon} size={22} /></span>
          <span class="row__text"><b>{t.label}</b><span class="meter" style="--c: {t.color}"><i style="width: {percent(t.correct, t.total)}%"></i></span></span>
          <span class="num">{t.correct}<small>/{t.total}</small></span>
        </div></li>
      {/each}
    </ul>
  </section>
</div>

<section class="days" aria-labelledby="h-days">
  <div class="sec__head"><h2 id="h-days">Practice days</h2><span class="muted">{active} in the last {weeks === 52 ? 'year' : `${weeks} weeks`}</span></div>
  <Calendar {cells} label="Practice calendar: {active} active days" />
</section>

<section aria-labelledby="h-topics">
  <h2 id="h-topics">By topic</h2>
  <ul class="list">
    {#each topics as t, i (t.id)}
      <li><div>
        <span class="icon-sq" style="--c: var(--c{i % 4})"><Icon name={topicIcon(t.topic)} size={22} /></span>
        <span class="row__text"><b>{t.topic}</b><span class="meter" style="--c: var(--c{i % 4})"><i style="width: {percent(t.correct, t.total)}%"></i></span></span>
        <span class="num">{t.correct}<small>/{t.total}</small></span>
      </div></li>
    {/each}
  </ul>
</section>

<style>
  .grid { display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr); gap: 1.6rem; align-items: start; margin-bottom: 1.8rem; }
  h2 { margin: 0 0 .8rem; }
  .overview__top { display: flex; align-items: center; gap: 1.2rem; }
  .overview__top .stats { flex: 1; }
  .days { margin-bottom: 1.8rem; }
  .row__text { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: .35rem; }
  .num { font-weight: 800; font-variant-numeric: tabular-nums; min-width: 3.5rem; text-align: right; }
  .num small { color: var(--ink-soft); font-size: .75rem; }
  @media (max-width: 1100px) { .grid { grid-template-columns: minmax(0, 1fr); } }
  @media (max-width: 720px) {
    .overview__top { flex-direction: column; align-items: stretch; }
    .overview__top :global(.ring) { align-self: center; }
  }
</style>
