// Browser preview (dev server only, outside Tauri): answers the Rust commands
// from fixtures exported from content.db, and opens a screen named in the URL:
//   /?preview=home&lang=Ukrainian&type=fill_in_blank&theme=dark
// Used for screenshots and UI work without building the native app.
import { mockIPC } from '@tauri-apps/api/mocks';
import fixtures from './fixtures.json';
import { router, type Route } from '../lib/router.svelte';
import { session, applyTheme } from '../lib/session.svelte';
import type { ExerciseType } from '../lib/api';

const params = new URLSearchParams(location.search);
const lang = params.get('lang') ?? 'French';
const type = (params.get('type') || 'translation') as ExerciseType;
const ex = (t: string) => (fixtures.exercises as Record<string, any>)[`${lang}:${t}`];

export async function startPreview() {
  mockIPC((cmd, args: any) => {
    switch (cmd) {
      case 'languages': return fixtures.languages;
      case 'difficulties': return fixtures.difficulties;
      case 'recent_user': return params.get('preview') === 'welcome' ? null : { id: 1, name: 'Aoife' };
      case 'login': return { id: 1, name: args.name };
      case 'settings_get': return { language: lang, difficulty: 'Beginner', theme: params.get('theme') ?? 'system', ...(params.get('tutor') ? { apiUrl: 'https://example.com/v1', model: 'demo' } : {}) };
      case 'settings_set': return null;
      case 'topics_with_progress': return fixtures.topics;
      case 'progress_summary': return { total: 640, attempted: 212, correct: 168 };
      case 'next_exercise': return ex(args.exerciseType).info;
      case 'study_set': return ['pairs', 'translation', 'fill_in_blank', 'conversation'].map(t => ex(t).info);
      case 'exercise_detail':
        return Object.values(fixtures.exercises).find((d: any) => d.info.id === args.exerciseId);
      case 'failed_exercises': return [ex('translation').info, ex('pairs').info];
      case 'app_info': return { contentVersion: '160', hasVocabulary: false };
      case 'chat_list': return params.get('tutor') ? [{ id: 1, chat_name: 'Ordering at a café', language: lang }, { id: 2, chat_name: 'Weekend plans', language: lang }] : [];
      case 'content_update_check':
      case 'content_update_download':
        return { current: 160, staged: params.get('update') === 'ready' ? 161 : null, available: 161, updateAvailable: false, appTooOld: false };
      case 'restart_app': return null;
      case 'home_summary': return homeSummary();
      case 'audio_languages': return [];
      case 'audio_clip': return new ArrayBuffer(0);
      case 'audio_status': return { online: true, languages: [
        { lang: 'fr', installedPacks: 48, installedBytes: 38_500_000, availablePacks: 48, availableBytes: 38_500_000, missingBytes: 0 },
        { lang: 'uk', installedPacks: 0, installedBytes: 0, availablePacks: 48, availableBytes: 27_300_000, missingBytes: 27_300_000 },
      ] };
      default: return null;
    }
  });

  const name = params.get('preview');
  if (name === 'welcome') return;
  await session.signIn('Aoife');
  applyTheme(session.settings.theme);
  const routes: Record<string, Route> = {
    home: { name: 'home' },
    topics: { name: 'topics', exerciseType: (params.get('type') || null) as ExerciseType | null },
    practice: { name: 'practice', exerciseType: type, topicId: 1, topicName: ex(type).info.topic_name },
    session: { name: 'session', title: 'Mixed practice', icon: 'shuffle', queue: ['pairs', 'translation', 'fill_in_blank', 'conversation'].map(t => ex(t).info) },
    stats: { name: 'stats' },
    mistakes: { name: 'mistakes' },
    settings: { name: 'settings' },
    chat: { name: 'chat' },
    about: { name: 'about' },
  };
  // Top-level places open on their own, like choosing them in the rail; the rest sit on top of Home.
  const places = ['home', 'topics', 'stats', 'mistakes', 'settings', 'chat', 'about'];
  const start = name && routes[name] ? name : 'home';
  if (places.includes(start)) router.reset(routes[start]);
  else { router.reset({ name: 'home' }); router.push(routes[start]); }
}

// Plausible practice history for the home screen: most days in the last few
// months, a current streak, and per-type progress.
function homeSummary() {
  const pad = (n: number) => String(n).padStart(2, '0');
  const iso = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const today = new Date();
  const activity = [];
  for (let i = 0; i < 140; i++) {
    const d = new Date(today);
    d.setDate(d.getDate() - i);
    const seed = (i * 37 + 11) % 10;
    if (i < 6 || seed < 6) {
      const answered = 2 + ((i * 13) % 34);
      activity.push({ day: iso(d), answered, correct: Math.round(answered * 0.8) });
    }
  }
  return {
    today: iso(today),
    activity: activity.reverse(),
    perType: [
      { type: 'pairs', total: 64, attempted: 40, correct: 34, mistakes: 3 },
      { type: 'translation', total: 63, attempted: 28, correct: 21, mistakes: 4 },
      { type: 'fill_in_blank', total: 62, attempted: 30, correct: 25, mistakes: 2 },
      { type: 'conversation', total: 59, attempted: 12, correct: 9, mistakes: 1 },
    ],
  };
}

