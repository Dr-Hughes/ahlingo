<script lang="ts">
  import { api, type Difficulty, type Language } from '../lib/api';
  import { router } from '../lib/router.svelte';
  import { session } from '../lib/session.svelte';
  import Icon from '../components/Icon.svelte';

  let name = $state('');
  let language = $state('');
  let difficulty = $state('');
  let languages = $state<Language[]>([]);
  let difficulties = $state<Difficulty[]>([]);
  let busy = $state(true);
  let error = $state<string | null>(null);

  // Returning users go straight in; new ones get the setup form.
  (async () => {
    try {
      const user = await api.recentUser();
      if (user) {
        await session.signIn(user.name);
        router.reset({ name: 'home' });
        return;
      }
      [languages, difficulties] = await Promise.all([api.languages(), api.difficulties()]);
      difficulty = difficulties[0]?.difficulty_level ?? '';
      busy = false;
    } catch (e) {
      error = String(e);
      busy = false;
    }
  })();

  const ready = $derived(!!name.trim() && !!language && !!difficulty);

  async function start(e: SubmitEvent) {
    e.preventDefault();
    if (!ready) return;
    busy = true;
    try {
      await session.signIn(name, { language, difficulty });
      router.reset({ name: 'home' });
    } catch (err) {
      error = String(err);
      busy = false;
    }
  }
</script>

<div class="welcome">
  <p class="brand"><Icon name="owl" size={64} /><b>AhLingo</b></p>
  {#if !busy}
    <form class="panel stack" onsubmit={start}>
      <h1>Welcome</h1>
      <p class="muted">A few quick choices before we start. You can change any of them later in Settings.</p>
      <label class="field">
        Your name
        <input bind:value={name} autocomplete="nickname" maxlength="40" required />
      </label>
      <div class="field">
        Which language would you like to practise?
        <div class="chips">
          {#each languages as l (l.id)}
            <button type="button" class="chip" class:chip--on={language === l.language} onclick={() => (language = l.language)}>{l.language}</button>
          {/each}
        </div>
      </div>
      <div class="field">
        Level
        <div class="chips">
          {#each difficulties as d (d.id)}
            <button type="button" class="chip" class:chip--on={difficulty === d.difficulty_level} onclick={() => (difficulty = d.difficulty_level)}>{d.difficulty_level}</button>
          {/each}
        </div>
      </div>
      <button class="button button--primary start" type="submit" disabled={!ready}>Start</button>
    </form>
  {/if}
  {#if error}<p class="error">{error}</p>{/if}
</div>

<style>
  .welcome { max-width: 30rem; margin: 7vh auto 2rem; }
  .brand { display: flex; flex-direction: column; align-items: center; gap: .4rem; margin: 0 0 1.6rem; font-size: 1.6rem; letter-spacing: -.02em; }
  h1 { margin: 0; }
  .panel { padding: 1.6rem; }
  .panel p { margin: 0; }
  .panel input { background: var(--surface); }
  .panel .chip:not(.chip--on) { background: var(--surface); }
  .start { width: 100%; padding: .75rem; margin-top: .4rem; }
  .error { color: var(--stop); text-align: center; }
</style>
