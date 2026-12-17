<script lang="ts">
  import { api } from '../lib/api';
  import { router } from '../lib/router.svelte';
  import { session, languageTag, type ThemeMode } from '../lib/session.svelte';
  import { listModels } from '../lib/chat';
  import { updates } from '../lib/updates.svelte';
  import Icon from '../components/Icon.svelte';
  import { refreshAudio } from '../lib/speech';
  import type { AudioStatus } from '../lib/api';

  const s = session.settings;
  const options = Promise.all([api.languages(), api.difficulties()]);

  let models = $state<string[]>([]);
  let modelStatus = $state('');

  async function testEndpoint() {
    modelStatus = 'Connecting…';
    try {
      models = await listModels(s);
      modelStatus = models.length ? `Connected, ${models.length} models available` : 'Connected, but no models listed';
    } catch (e) {
      modelStatus = `Could not connect: ${e}`;
    }
  }

  const info = api.appInfo();

  const updateMessage = $derived.by(() => {
    if (updates.busy) return 'Checking…';
    if (updates.error) return `Couldn't check for updates: ${updates.error}`;
    const st = updates.status;
    if (!st) return '';
    if (updates.ready) return `Version ${st.staged} is downloaded and will be used next time you open the app.`;
    if (st.appTooOld) return `Version ${st.available} is out, but it needs a newer version of the app.`;
    return "You've got the latest exercises.";
  });

  // ---- pronunciation audio packs
  let audio = $state<AudioStatus | null>(null);
  let audioBusy = $state<string | null>(null);
  let audioError = $state<string | null>(null);
  const loadAudio = () => api.audioStatus().then(a => (audio = a)).catch(e => (audioError = String(e)));
  loadAudio();

  const mb = (n: number) => (n >= 10e6 ? `${Math.round(n / 1e6)} MB` : `${(n / 1e6).toFixed(1)} MB`);
  function nameOf(code: string, languages: { language: string; code?: string | null }[]) {
    return languages.find(l => (l.code || languageTag(l.language)) === code)?.language ?? code;
  }
  async function audioAction(lang: string, action: 'download' | 'remove') {
    audioBusy = lang;
    audioError = null;
    try {
      if (action === 'download') await api.audioDownload(lang);
      else await api.audioRemove(lang);
      await refreshAudio();
      await loadAudio();
    } catch (e) {
      audioError = String(e);
    } finally {
      audioBusy = null;
    }
  }

  let confirmReset = $state(false);
  async function reset() {
    await api.resetProgress(session.userId);
    confirmReset = false;
  }
</script>

<header class="page-head">
  <span class="page-head__icon"><Icon name="settings" size={34} /></span>
  <div class="page-head__text">
    <h1>Settings</h1>
    <p>Changes are saved as you make them.</p>
  </div>
</header>

<div class="groups">
  <section class="panel stack">
    <h2 class="with-icon"><Icon name="language" size={24} />Learning</h2>
    {#await options then [languages, difficulties]}
      <div class="field">
        Language
        <div class="chips">
          {#each languages as l (l.id)}
            <button class="chip" class:chip--on={s.language === l.language} onclick={() => session.set('language', l.language)}>{l.language}</button>
          {/each}
        </div>
      </div>
      <div class="field">
        Level
        <div class="chips">
          {#each difficulties as d (d.id)}
            <button class="chip" class:chip--on={s.difficulty === d.difficulty_level} onclick={() => session.set('difficulty', d.difficulty_level)}>{d.difficulty_level}</button>
          {/each}
        </div>
      </div>
    {/await}
    <div class="field">
      Appearance
      <div class="chips">
        {#each ['system', 'light', 'dark'] as const as mode}
          <button class="chip" class:chip--on={s.theme === mode} onclick={() => session.set('theme', mode as ThemeMode)}>
            {mode === 'system' ? 'Match system' : mode === 'light' ? 'Light' : 'Dark'}
          </button>
        {/each}
      </div>
    </div>
  </section>

  <section class="panel stack">
    <h2 class="with-icon"><Icon name="books" size={24} />Exercises</h2>
    {#await info then i}
      <p class="muted">Content version {i.contentVersion ?? 'unknown'}.</p>
    {/await}
    <label class="toggle">
      <input type="checkbox" checked={s.autoUpdate !== 'off'} onchange={e => session.set('autoUpdate', e.currentTarget.checked ? 'on' : 'off')} />
      Download new exercises automatically
    </label>
    <div class="row">
      <button class="button" disabled={updates.busy} onclick={() => updates.run()}>Check for updates</button>
      {#if updates.ready}<button class="button button--primary" onclick={() => api.restartApp()}>Restart now</button>{/if}
    </div>
    {#if updateMessage}<p class="muted">{updateMessage}</p>{/if}
  </section>

  <section class="panel stack wide">
    <h2 class="with-icon"><Icon name="speak" size={24} />Pronunciation</h2>
    <p class="muted">Recorded audio for every word, sentence and conversation, one download per language. Without it, AhLingo uses your device's own voice where it has one.</p>
    {#if audio}
      {#await options then [languages]}
        <ul class="list audio">
          {#each audio.languages as a (a.lang)}
            <li><div>
              <span class="row__text">
                <b>{nameOf(a.lang, languages)}</b>
                <small class="muted">
                  {#if a.installedPacks && !a.missingBytes}Downloaded, {mb(a.installedBytes)}
                  {:else if a.installedPacks && a.missingBytes}Update available, {mb(a.missingBytes)}
                  {:else if a.availablePacks}{mb(a.availableBytes)} to download
                  {:else if !audio.online}Can't check right now
                  {:else}Not available yet{/if}
                </small>
              </span>
              {#if audioBusy === a.lang}
                <span class="muted">Working…</span>
              {:else}
                {#if a.missingBytes}
                  <button class="button button--primary" disabled={!!audioBusy} onclick={() => audioAction(a.lang, 'download')}>{a.installedPacks ? 'Update' : 'Download'}</button>
                {/if}
                {#if a.installedPacks}
                  <button class="button" disabled={!!audioBusy} onclick={() => audioAction(a.lang, 'remove')}>Remove</button>
                {/if}
              {/if}
            </div></li>
          {/each}
        </ul>
      {/await}
    {/if}
    {#if audioError}<p class="error">{audioError}</p>{/if}
  </section>

  <section class="panel stack wide">
    <h2 class="with-icon"><Icon name="tutor" size={24} />Tutor</h2>
    <p class="muted">Point this at any OpenAI-compatible server, using its <code>/v1</code> URL. Nothing gets sent until you actually use the chat.</p>
    <div class="fields">
      <label class="field">Server URL
        <input value={s.apiUrl} placeholder="https://example.com/v1" onchange={e => session.set('apiUrl', e.currentTarget.value.trim())} />
      </label>
      <label class="field">API key (optional)
        <input type="password" value={s.apiKey} autocomplete="off" onchange={e => session.set('apiKey', e.currentTarget.value.trim())} />
      </label>
      <label class="field">Model
        {#if models.length}
          <select value={s.model} onchange={e => session.set('model', e.currentTarget.value)}>
            <option value="" disabled>Choose a model</option>
            {#each models as m}<option value={m}>{m}</option>{/each}
          </select>
        {:else}
          <input value={s.model} placeholder="model id" onchange={e => session.set('model', e.currentTarget.value.trim())} />
        {/if}
      </label>
    </div>
    <div class="row"><button class="button" disabled={!s.apiUrl} onclick={testEndpoint}>Test connection</button> <span class="muted">{modelStatus}</span></div>
  </section>

  <section class="panel stack wide">
    <h2 class="with-icon"><Icon name="progress" size={24} />Your progress</h2>
    {#if confirmReset}
      <p>Delete all your progress for every language? This can't be undone.</p>
      <div class="row"><button class="button button--danger" onclick={reset}>Yes, reset</button> <button class="button" onclick={() => (confirmReset = false)}>Cancel</button></div>
    {:else}
      <div class="row"><button class="button button--danger" onclick={() => (confirmReset = true)}>Reset progress…</button></div>
    {/if}
    <p class="muted">Signed in as {session.user?.name}. <button class="link" onclick={() => router.push({ name: 'about' })}>About AhLingo</button></p>
  </section>
</div>

<style>
  .groups { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 1.2rem; align-items: start; }
  .groups > section { max-width: none; margin: 0; }
  .wide { grid-column: 1 / -1; }
  h2 { margin: 0; }
  .panel p { margin: 0; }
  .panel .chips { margin: .4rem 0 0; }
  .panel input, .panel select { background: var(--surface); }
  .panel .chip:not(.chip--on) { background: var(--surface); }
  .fields { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: .8rem; }
  .audio > li > div { padding: .5rem .2rem; }
  .row__text { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .error { color: var(--stop); }
  .row { display: flex; align-items: center; gap: .6rem; flex-wrap: wrap; }
  @media (max-width: 900px) { .groups, .fields { grid-template-columns: minmax(0, 1fr); } }
</style>
