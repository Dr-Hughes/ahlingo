// Chat tutor against any OpenAI-compatible /v1 endpoint. Requests go through
// the Tauri HTTP plugin (Rust side), so webview CORS rules do not apply. In the
// browser build they go through the ahlingo-web server's /llm proxy instead.
import { fetch as tauriFetch } from '@tauri-apps/plugin-http';
import type { ChatMessage } from './api';
import { isWeb } from './platform';

function fetch(url: string, init?: RequestInit): Promise<Response> {
  if (isWeb) return window.fetch(`/llm?target=${encodeURIComponent(url)}`, init);
  return tauriFetch(url, init);
}

export interface Endpoint { apiUrl: string; apiKey: string; model: string }

function base(url: string): string {
  return url.trim().replace(/\/+$/, '');
}

function headers(ep: Endpoint): Record<string, string> {
  const h: Record<string, string> = { 'Content-Type': 'application/json' };
  if (ep.apiKey) h.Authorization = `Bearer ${ep.apiKey}`;
  return h;
}

export async function listModels(ep: Endpoint): Promise<string[]> {
  const res = await fetch(`${base(ep.apiUrl)}/models`, { headers: headers(ep) });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  const body = (await res.json()) as { data?: { id: string }[] };
  return (body.data ?? []).map(m => m.id);
}

export function tutorPrompt(language: string, difficulty: string): string {
  return [
    `You are a friendly ${language} conversation partner for a ${difficulty.toLowerCase()} learner whose first language is English.`,
    `Reply mostly in ${language}, using vocabulary and grammar suited to that level; keep replies short (1–3 sentences) and end with a question to keep the conversation going.`,
    `If the learner makes a mistake, add one brief correction in English on a new line starting with "✏️".`,
  ].join(' ');
}

/** Stream a chat completion, calling `onDelta` with each text fragment. Returns the full reply. */
export async function streamChat(
  ep: Endpoint,
  messages: ChatMessage[],
  onDelta: (text: string) => void,
  signal?: AbortSignal,
): Promise<string> {
  const res = await fetch(`${base(ep.apiUrl)}/chat/completions`, {
    method: 'POST',
    headers: headers(ep),
    body: JSON.stringify({
      model: ep.model,
      messages: messages.map(({ role, content }) => ({ role, content })),
      stream: true,
      // Qwen-style servers: a tutor reply needs no reasoning trace.
      chat_template_kwargs: { enable_thinking: false },
    }),
    signal,
  });
  if (!res.ok || !res.body) throw new Error(`${res.status} ${await res.text().catch(() => res.statusText)}`);

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let full = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop() ?? '';
    for (const line of lines) {
      const data = line.replace(/^data:\s*/, '').trim();
      if (!data || data === '[DONE]' || !line.startsWith('data:')) continue;
      try {
        const delta = JSON.parse(data).choices?.[0]?.delta?.content;
        if (delta) {
          full += delta;
          onDelta(delta);
        }
      } catch {
        // Ignore keep-alive or partial frames.
      }
    }
  }
  return full;
}
