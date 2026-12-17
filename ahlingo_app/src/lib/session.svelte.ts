import { refreshAudio } from './speech';
// The signed-in user and their settings, persisted in userdata.db.
import { api, type Language, type User } from './api';

export type ThemeMode = 'system' | 'light' | 'dark';

export interface Settings {
  language: string;
  difficulty: string;
  theme: ThemeMode;
  /** OpenAI-compatible endpoint for the chat tutor, e.g. https://host/v1 */
  apiUrl: string;
  apiKey: string;
  model: string;
  /** 'on' to fetch new exercises in the background (at most daily). */
  autoUpdate: 'on' | 'off';
  /** ISO time of the last automatic update check. */
  lastUpdateCheck: string;
}

const DEFAULTS: Settings = {
  language: '',
  difficulty: '',
  theme: 'system',
  apiUrl: '',
  apiKey: '',
  model: '',
  autoUpdate: 'on',
  lastUpdateCheck: '',
};

class Session {
  user = $state<User | null>(null);
  settings = $state<Settings>({ ...DEFAULTS });
  /** Languages in the bundled content, loaded at sign-in. */
  languages = $state<Language[]>([]);

  async signIn(name: string, initial: Partial<Settings> = {}) {
    this.user = await api.login(name);
    const [stored, languages, difficulties] = await Promise.all([
      api.settingsGet(this.user.id), api.languages(), api.difficulties(),
    ]);
    this.languages = languages;
    this.settings = { ...DEFAULTS, ...(stored as Partial<Settings>) };
    for (const [k, v] of Object.entries(initial)) await this.set(k as keyof Settings, v as never);
    // Fall back to whatever the content has if the saved choice is missing
    // (first run, or a content update dropped that language or level).
    if (!languages.some(l => l.language === this.settings.language) && languages.length)
      await this.set('language', languages[0].language);
    if (!difficulties.some(d => d.difficulty_level === this.settings.difficulty) && difficulties.length)
      await this.set('difficulty', difficulties[0].difficulty_level);
    applyTheme(this.settings.theme);
    await refreshAudio();
  }

  async set<K extends keyof Settings>(key: K, value: Settings[K]) {
    this.settings[key] = value;
    if (key === 'theme') applyTheme(value as ThemeMode);
    if (this.user) await api.settingsSet(this.user.id, key, String(value));
  }

  get userId(): number {
    if (!this.user) throw new Error('not signed in');
    return this.user.id;
  }
}

export function applyTheme(mode: ThemeMode) {
  const root = document.documentElement;
  if (mode === 'system') root.removeAttribute('data-theme');
  else root.setAttribute('data-theme', mode);
}

export const session = new Session();

/**
 * BCP 47 tag for a language name, for speech and `lang` attributes. Uses the
 * content DB's `languages.code` when present; the table below is only a
 * fallback for content built before that column existed.
 */
export function languageTag(name: string): string | undefined {
  const code = session.languages.find(l => l.language === name)?.code;
  return code || FALLBACK_TAGS[name];
}

const FALLBACK_TAGS: Record<string, string> = {
  English: 'en', French: 'fr', Ukrainian: 'uk', Spanish: 'es', German: 'de',
  Italian: 'it', Portuguese: 'pt', Dutch: 'nl', Polish: 'pl', Russian: 'ru',
  Czech: 'cs', Swedish: 'sv', Norwegian: 'nb', Danish: 'da', Finnish: 'fi',
  Greek: 'el', Turkish: 'tr', Irish: 'ga', Welsh: 'cy', Japanese: 'ja',
  Korean: 'ko', Chinese: 'zh', Mandarin: 'zh', Arabic: 'ar', Hindi: 'hi',
};
