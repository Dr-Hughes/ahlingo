<script lang="ts">
  import { api } from '../lib/api';
  import Icon from '../components/Icon.svelte';
  const info = api.appInfo();
</script>

<header class="page-head">
  <span class="page-head__icon"><Icon name="owl" size={36} /></span>
  <div class="page-head__text">
    <h1>About AhLingo</h1>
    {#await info then i}<p>Content version {i.contentVersion ?? 'unknown'}</p>{/await}
  </div>
</header>

<section class="panel stack">
  <p>AhLingo is a free language-learning app, and apart from the chat tutor it works entirely offline. The exercises were written by an AI model and then checked automatically. As such, the odd one might be wrong, and if you spot one it would be really helpful to hear about it. There's a link under every exercise for that.</p>
</section>

<section class="credits">
  <h2>Credits</h2>
  <ul class="list">
    <li><div><span class="icon-sq"><Icon name="books" size={22} /></span><p>Word stress, gender and plural forms are checked against <a href="https://en.wiktionary.org/" target="_blank" rel="noreferrer">Wiktionary</a>, using the machine-readable extracts from <a href="https://kaikki.org/" target="_blank" rel="noreferrer">kaikki.org</a>. That data is available under the <a href="https://creativecommons.org/licenses/by-sa/4.0/" target="_blank" rel="noreferrer">CC BY-SA 4.0</a> licence.</p></div></li>
    <li><div><span class="icon-sq" style="--c: var(--c1)"><Icon name="speak" size={22} /></span><p>The French voice is <a href="https://huggingface.co/hexgrad/Kokoro-82M" target="_blank" rel="noreferrer">Kokoro-82M</a> (Apache 2.0), voice ff_siwis, trained on the <a href="https://doi.org/10.7488/ds/1705" target="_blank" rel="noreferrer">SIWIS French Speech Synthesis Database</a> by Yamagishi, Honnet, Garner and Lazaridis, University of Edinburgh CSTR, under the <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0</a> licence. The Ukrainian voice is <a href="https://github.com/rhasspy/piper" target="_blank" rel="noreferrer">Piper</a> uk_UA-ukrainian_tts (MIT, CC0 voice data).</p></div></li>
    <li><div><span class="icon-sq" style="--c: var(--c2)"><Icon name="sparkles" size={22} /></span><p>Icons are <a href="https://github.com/microsoft/fluentui-emoji" target="_blank" rel="noreferrer">Fluent Emoji</a> by Microsoft, under the MIT licence.</p></div></li>
    <li><div><span class="icon-sq" style="--c: var(--c3)"><Icon name="fix" size={22} /></span><p>Fonts are Nunito and JetBrains Mono, under the SIL Open Font License.</p></div></li>
  </ul>
</section>

<style>
  .panel p { margin: 0; line-height: 1.55; }
  .credits { margin-top: 1.6rem; }
  .credits h2 { margin: 0 0 .6rem; }
  .credits p { margin: 0; color: var(--ink-soft); font-size: .92rem; }
</style>
