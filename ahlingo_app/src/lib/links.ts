// Open web links in the system browser (Tauri opener), or a new tab in the browser preview.
import { openUrl } from '@tauri-apps/plugin-opener';
import { isWeb } from './platform';

export function openExternal(url: string) {
  if (!isWeb && '__TAURI_INTERNALS__' in window) openUrl(url).catch(err => console.error(err));
  else window.open(url, '_blank', 'noopener');
}
