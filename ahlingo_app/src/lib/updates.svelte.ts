// Content updates: check a manifest, download a newer content.db in the
// background, and install it at the next start (see src-tauri/src/updates.rs).
import { api, type UpdateStatus } from './api';
import { session } from './session.svelte';

const DAY = 24 * 60 * 60 * 1000;

class Updates {
  status = $state<UpdateStatus | null>(null);
  busy = $state(false);
  error = $state<string | null>(null);

  /** A newer version has been downloaded and is waiting for a restart. */
  get ready(): boolean {
    const s = this.status;
    return !!s && s.staged != null && s.staged > (s.current ?? 0);
  }

  /** Check and download now (Settings button). */
  async run(): Promise<void> {
    this.busy = true;
    this.error = null;
    try {
      this.status = await api.contentUpdateDownload();
    } catch (e) {
      this.error = String(e);
    } finally {
      this.busy = false;
    }
  }

  /** Quiet background check after sign-in, at most once a day. Errors stay quiet. */
  async auto(): Promise<void> {
    const s = session.settings;
    if (s.autoUpdate === 'off') return;
    const last = Date.parse(s.lastUpdateCheck);
    if (!Number.isNaN(last) && Date.now() - last < DAY) return;
    await this.run();
    if (!this.error) await session.set('lastUpdateCheck', new Date().toISOString());
  }
}

export const updates = new Updates();
