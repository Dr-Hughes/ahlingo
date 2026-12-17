// Browser build: every Tauri `invoke` becomes `POST /api/<command>` to the
// ahlingo-web server (src-tauri/src/bin/ahlingo-web.rs), so screens and
// lib/api.ts stay the same as in the app.
import { mockIPC } from '@tauri-apps/api/mocks';

async function call(cmd: string, args: unknown): Promise<Response> {
  const res = await fetch(`/api/${encodeURIComponent(cmd)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(args ?? {}),
  });
  if (!res.ok) {
    const text = await res.text();
    let message = text;
    try { message = JSON.parse(text); } catch { /* plain text */ }
    throw message || `${res.status} ${res.statusText}`;
  }
  return res;
}

export function startWeb() {
  mockIPC(async (cmd, args) => {
    const res = await call(cmd, args);
    if (cmd === 'audio_clip') return await res.arrayBuffer();
    // The server reopens its databases; reload so the page picks up new content.
    if (cmd === 'restart_app') { location.reload(); return null; }
    const text = await res.text();
    return text ? JSON.parse(text) : null;
  });
}
