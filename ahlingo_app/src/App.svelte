<script lang="ts">
  import { router } from './lib/router.svelte';
  import { session } from './lib/session.svelte';
  import Welcome from './screens/Welcome.svelte';
  import Home from './screens/Home.svelte';
  import Topics from './screens/Topics.svelte';
  import Practice from './screens/Practice.svelte';
  import Session from './screens/Session.svelte';
  import Stats from './screens/Stats.svelte';
  import Mistakes from './screens/Mistakes.svelte';
  import Chat from './screens/Chat.svelte';
  import Settings from './screens/Settings.svelte';
  import About from './screens/About.svelte';
  import { openExternal } from './lib/links';
  import Icon from './components/Icon.svelte';
  import type { Route } from './lib/router.svelte';

  const route = $derived(router.current);

  // Top-level places. Choosing one starts a fresh stack, so Back only ever
  // walks inside a place (topic -> practice -> ...).
  type Place = { key: string; label: string; icon: string; route: Route };
  const PLACES: Place[] = [
    { key: 'home', label: 'Home', icon: 'home', route: { name: 'home' } },
    { key: 'topics', label: 'Topics', icon: 'books', route: { name: 'topics', exerciseType: null } },
    { key: 'mistakes', label: 'Review', icon: 'review', route: { name: 'mistakes' } },
    { key: 'chat', label: 'Tutor', icon: 'tutor', route: { name: 'chat' } },
    { key: 'stats', label: 'Progress', icon: 'progress', route: { name: 'stats' } },
    { key: 'settings', label: 'Settings', icon: 'settings', route: { name: 'settings' } },
  ];
  const TABS = PLACES.slice(0, 4);
  const MORE: Place[] = [...PLACES.slice(4), { key: 'about', label: 'About', icon: 'about', route: { name: 'about' } }];

  const place = $derived(router.stack[0]?.name ?? 'home');
  const inMore = $derived(MORE.some(p => p.key === place));
  let moreOpen = $state(false);

  function go(p: Place) {
    moreOpen = false;
    router.reset(p.route);
  }

  function onkey(e: KeyboardEvent) {
    const typing = e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement;
    if (e.key === 'Escape' && !typing) router.back();
  }

  // Web links open in the system browser; the webview itself never navigates away.
  function onclick(e: MouseEvent) {
    const a = (e.target as Element | null)?.closest?.('a[href]') as HTMLAnchorElement | null;
    if (!a || !/^(https?|mailto):/i.test(a.href)) return;
    e.preventDefault();
    openExternal(a.href);
  }
</script>

<svelte:window onkeydown={onkey} />
<svelte:document {onclick} />

<div class="frame">
  {#if route.name === 'welcome'}
    <main class="page"><Welcome /></main>
  {:else}
    <div class="app">
      <aside class="rail" aria-label="Main">
        <button class="rail__logo" onclick={() => router.reset({ name: 'home' })}>
          <Icon name="owl" size={30} /><b>AhLingo</b>
        </button>
        <nav class="rail__nav">
          {#each PLACES as p (p.key)}
            <button class:on={place === p.key} aria-current={place === p.key ? 'page' : undefined} onclick={() => go(p)}>
              <Icon name={p.icon} size={22} dim={place !== p.key} /><span>{p.label}</span>
            </button>
          {/each}
        </nav>
        {#if place !== 'chat'}<button class="rail__promo" onclick={() => router.reset({ name: 'chat' })}>
          <span class="rail__art"><Icon name="tutor" size={56} /></span>
          <b>Practise talking</b>
          <small>Chat with the tutor in {session.settings.language || 'your language'}, at your level.</small>
          <em>Open the tutor</em>
        </button>{/if}
      </aside>

      <div class="body">
        {#if router.canGoBack}
          <div class="crumbs">
            <button class="nav-pill" onclick={() => router.back()}>← Back</button>
          </div>
        {/if}
        <main class="page" class:page--wide={route.name === 'home'}>
          {#key router.stack.length + route.name}
            {#if route.name === 'home'}<Home />
            {:else if route.name === 'topics'}<Topics exerciseType={route.exerciseType} />
            {:else if route.name === 'practice'}<Practice exerciseType={route.exerciseType} topicId={route.topicId} topicName={route.topicName} />
            {:else if route.name === 'session'}<Session title={route.title} queue={route.queue} icon={route.icon} />
            {:else if route.name === 'stats'}<Stats />
            {:else if route.name === 'mistakes'}<Mistakes />
            {:else if route.name === 'chat'}<Chat />
            {:else if route.name === 'settings'}<Settings />
            {:else if route.name === 'about'}<About />
            {/if}
          {/key}
        </main>
      </div>
    </div>

    <nav class="tabbar" aria-label="Main">
      {#each TABS as p (p.key)}
        <button class:on={place === p.key} aria-current={place === p.key ? 'page' : undefined} onclick={() => go(p)}>
          <Icon name={p.icon} size={24} dim={place !== p.key} /><span>{p.label}</span>
        </button>
      {/each}
      <div class="tabbar__more">
        <button class:on={inMore} aria-expanded={moreOpen} onclick={() => (moreOpen = !moreOpen)}>
          <span class="dots" aria-hidden="true">⋯</span><span>More</span>
        </button>
        {#if moreOpen}
          <div class="tabbar__menu">
            {#each MORE as p (p.key)}
              <button onclick={() => go(p)}><Icon name={p.icon} size={22} /> {p.label}</button>
            {/each}
          </div>
        {/if}
      </div>
    </nav>
  {/if}
</div>

<style>
  .app { display: grid; grid-template-columns: 15.5rem minmax(0, 1fr); flex: 1; }
  .rail { display: flex; flex-direction: column; gap: 1.6rem; padding: 1.6rem 1.1rem 1.3rem; position: sticky; top: 0; align-self: start; min-height: calc(100vh - 2.4rem); }
  .rail button { border: 0; background: none; font: inherit; cursor: pointer; text-align: left; }
  .rail__logo { display: flex; align-items: center; gap: .55rem; color: var(--ink); font-size: 1.3rem; padding: 0 .6rem; }
  .rail__nav { display: flex; flex-direction: column; gap: .15rem; }
  .rail__nav button { display: flex; align-items: center; gap: .8rem; padding: .62rem .8rem; border-radius: 14px; color: var(--ink-soft); font-weight: 800; }
  .rail__nav button:hover { background: var(--soft); color: var(--ink); }
  .rail__nav button.on { background: var(--soft-2); color: var(--frost-deep); }
  .rail__promo { margin-top: auto; position: relative; display: flex; flex-direction: column; gap: .2rem; padding: 3.2rem 1.1rem 1.1rem !important; border-radius: 20px; background: var(--soft-2) !important; color: var(--ink); }
  .rail__art { position: absolute; top: -1.6rem; left: 50%; transform: translateX(-50%); display: grid; place-items: center; width: 4.4rem; height: 4.4rem; border-radius: 22px; background: var(--surface); }
  .rail__promo small { color: var(--ink-soft); line-height: 1.35; }
  .rail__promo em { margin-top: .6rem; font-style: normal; font-weight: 800; text-align: center; padding: .45rem; border-radius: 12px; background: var(--frost-deep); color: var(--on-accent); }
  .rail__promo:hover em { background: var(--frost); }

  .body { min-width: 0; padding: 1.6rem 1.8rem 2rem 1rem; display: flex; flex-direction: column; }
  .crumbs { margin-bottom: .6rem; }
  .page { max-width: 52rem; margin: 0; padding: 0; }
  .page--wide { max-width: none; }
  .frame > .page { max-width: 34rem; margin: 0 auto; padding: 1rem; }

  .tabbar { display: none; }

  /* tablet: icon-only rail */
  @media (max-width: 1100px) {
    .app { grid-template-columns: 5.2rem minmax(0, 1fr); }
    .rail { padding-inline: .7rem; align-items: center; }
    .rail__logo b, .rail__nav button span, .rail__promo { display: none; }
    .rail__logo { padding: 0; }
    .rail__nav button { justify-content: center; padding: .7rem; }
  }

  /* phone: no rail, a tab bar at the bottom */
  @media (max-width: 720px) {
    .app { display: block; }
    .rail { display: none; }
    .body { padding: calc(.9rem + env(safe-area-inset-top)) 1rem calc(5.4rem + env(safe-area-inset-bottom)); }
    .tabbar { display: grid; grid-template-columns: repeat(5, 1fr); position: fixed; inset: auto 0 0 0; z-index: 30; background: var(--surface); padding: .35rem .4rem calc(.35rem + env(safe-area-inset-bottom)); box-shadow: 0 -8px 24px rgb(46 52 64 / .1); }
    .tabbar button { width: 100%; display: flex; flex-direction: column; align-items: center; gap: .1rem; padding: .35rem 0; min-height: 3.1rem; border: 0; border-radius: 14px; background: none; color: var(--ink-soft); font: inherit; font-size: .7rem; font-weight: 800; cursor: pointer; }
    .tabbar button.on { background: var(--soft-2); color: var(--frost-deep); }
    .dots { font-size: 1.3rem; line-height: 1.1; height: 24px; }
    .tabbar__more { position: relative; }
    .tabbar__menu { position: absolute; right: 0; bottom: calc(100% + .6rem); min-width: 11rem; display: flex; flex-direction: column; padding: .4rem; border-radius: 18px; background: var(--surface); box-shadow: 0 10px 30px rgb(46 52 64 / .18); }
    .tabbar__menu button { flex-direction: row; justify-content: flex-start; gap: .6rem; font-size: .95rem; padding: .7rem .9rem; min-height: 0; color: var(--ink); }
    .tabbar__menu button:hover { background: var(--soft); }
  }
</style>
