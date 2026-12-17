import { mount } from 'svelte';
import './kit/fonts.css';
import './styles/cyrillic.css';
import './kit/tokens.css';
import './kit/base.css';
import './kit/components.css';
import './styles/app.css';
import './styles/soft.css';
import App from './App.svelte';

// Browser build for ahlingo-web: commands go to the server over HTTP.
if (import.meta.env.VITE_WEB === '1') {
  const { startWeb } = await import('./web/bridge');
  startWeb();
}
// Outside Tauri in dev (a plain browser), run on fixtures; see src/dev/preview.ts.
else if (import.meta.env.DEV && !('__TAURI_INTERNALS__' in window)) {
  const { startPreview } = await import('./dev/preview');
  await startPreview();
}

export default mount(App, { target: document.getElementById('app')! });
