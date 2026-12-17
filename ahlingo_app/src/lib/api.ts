// Typed wrappers over the Rust commands in src-tauri/src/commands.rs.
import { invoke } from '@tauri-apps/api/core';

export type ExerciseType = 'pairs' | 'conversation' | 'translation' | 'fill_in_blank';

/** `icon` names a bundled icon (components/Icon.svelte). */
/** Each type keeps one accent everywhere (docs/STYLE.md): `color` is a CSS value. */
export const EXERCISE_TYPES: { type: ExerciseType; label: string; icon: string; blurb: string; color: string }[] = [
  { type: 'pairs', label: 'Word pairs', icon: 'pairs', blurb: 'Match words to their meanings', color: 'var(--c0)' },
  { type: 'translation', label: 'Translation', icon: 'translation', blurb: 'Build the sentence from words', color: 'var(--c1)' },
  { type: 'fill_in_blank', label: 'Fill the gap', icon: 'fill_in_blank', blurb: 'Choose the missing word', color: 'var(--c2)' },
  { type: 'conversation', label: 'Conversations', icon: 'conversation', blurb: 'Read a dialogue, pick the summary', color: 'var(--c3)' },
];

export function typeMeta(type: string) {
  return EXERCISE_TYPES.find(t => t.type === type);
}

export interface TypeProgress { type: ExerciseType; total: number; attempted: number; correct: number; mistakes: number }
export interface DayActivity { day: string; answered: number; correct: number }
export interface HomeSummary { perType: TypeProgress[]; activity: DayActivity[]; today: string }

export interface UpdateStatus {
  current: number | null;
  staged: number | null;
  available: number;
  updateAvailable: boolean;
  appTooOld: boolean;
}

export interface User { id: number; name: string; last_login?: string }
export interface Language { id: number; language: string; code?: string | null }
export interface Difficulty { id: number; difficulty_level: string }

export interface ExerciseInfo {
  id: number;
  exercise_name: string;
  topic_id: number;
  topic_name?: string;
  language_id: number;
  difficulty_id: number;
  exercise_type: ExerciseType;
  lesson_id?: string | null;
  [extra: string]: unknown;
}

export interface TopicProgress {
  id: number;
  topic: string;
  total: number;
  attempted: number;
  correct: number;
  types: string | null;
}

/** Detail rows carry every content column, so new nullable fields (grammar notes,
 * explanations, stress marks…) arrive here without Rust changes. */
export interface PairRow { language_1_content: string; language_2_content: string; [k: string]: unknown }
export interface TranslationRow { language_1_content: string; language_2_content: string; [k: string]: unknown }
export interface FillBlankRow {
  sentence: string; correct_answer: string; incorrect_1: string; incorrect_2: string;
  translation?: string | null; explanation?: string | null; why_wrong_1?: string | null; why_wrong_2?: string | null;
  [k: string]: unknown;
}
export interface ConversationRow { speaker: string; message: string; translation?: string | null; [k: string]: unknown }

export interface ExerciseDetail<R = Record<string, unknown>> {
  info: ExerciseInfo;
  rows: R[];
  summary?: string | null;
  distractors?: string[];
}

export interface AudioLangStatus {
  lang: string; installedPacks: number; installedBytes: number;
  availablePacks: number; availableBytes: number; missingBytes: number;
}
export interface AudioStatus { online: boolean; languages: AudioLangStatus[] }

export interface Progress { total: number; attempted: number; correct: number }

export interface ChatDetail {
  id: number; user_id: number; language: string; difficulty: string; model: string;
  chat_name: string | null; created_at: string; last_updated: string;
}
export interface ChatMessage { id?: number; role: 'user' | 'assistant' | 'system'; content: string }

export const api = {
  appInfo: () => invoke<{ contentVersion: string | null; hasVocabulary: boolean }>('app_info'),
  languages: () => invoke<Language[]>('languages'),
  difficulties: () => invoke<Difficulty[]>('difficulties'),
  recentUser: () => invoke<User | null>('recent_user'),
  login: (name: string) => invoke<User>('login', { name }),
  settingsGet: (userId: number) => invoke<Record<string, string>>('settings_get', { userId }),
  settingsSet: (userId: number, name: string, value: string) => invoke<void>('settings_set', { userId, name, value }),
  topicsWithProgress: (userId: number, language: string, difficulty: string, exerciseType: ExerciseType | null) =>
    invoke<TopicProgress[]>('topics_with_progress', { userId, language, difficulty, exerciseType }),
  progressSummary: (userId: number, language: string, difficulty: string) =>
    invoke<Progress>('progress_summary', { userId, language, difficulty }),
  nextExercise: (userId: number, topicId: number, language: string, difficulty: string, exerciseType: ExerciseType, exclude: number[]) =>
    invoke<ExerciseInfo | null>('next_exercise', { userId, topicId, language, difficulty, exerciseType, exclude }),
  studySet: (userId: number, topicId: number | null, language: string, difficulty: string, count: number) =>
    invoke<ExerciseInfo[]>('study_set', { userId, topicId, language, difficulty, count }),
  exerciseDetail: <R>(exerciseId: number) => invoke<ExerciseDetail<R>>('exercise_detail', { exerciseId }),
  recordAttempt: (userId: number, exerciseId: number, correct: boolean) =>
    invoke<void>('record_attempt', { userId, exerciseId, correct }),
  failedExercises: (userId: number, language: string, difficulty: string) =>
    invoke<ExerciseInfo[]>('failed_exercises', { userId, language, difficulty }),
  resetProgress: (userId: number) => invoke<void>('reset_progress', { userId }),
  chatList: (userId: number) => invoke<ChatDetail[]>('chat_list', { userId }),
  chatCreate: (userId: number, language: string, difficulty: string, model: string, name: string | null) =>
    invoke<number>('chat_create', { userId, language, difficulty, model, name }),
  chatMessages: (chatId: number) => invoke<ChatMessage[]>('chat_messages', { chatId }),
  chatAddMessage: (chatId: number, role: string, content: string) => invoke<void>('chat_add_message', { chatId, role, content }),
  chatRename: (chatId: number, name: string) => invoke<void>('chat_rename', { chatId, name }),
  homeSummary: (userId: number, language: string, difficulty: string) =>
    invoke<HomeSummary>('home_summary', { userId, language, difficulty }),
  contentUpdateCheck: () => invoke<UpdateStatus>('content_update_check'),
  contentUpdateDownload: () => invoke<UpdateStatus>('content_update_download'),
  restartApp: () => invoke<void>('restart_app'),
  chatDelete: (userId: number, chatId: number) => invoke<void>('chat_delete', { userId, chatId }),
  audioStatus: () => invoke<AudioStatus>('audio_status'),
  audioDownload: (lang: string) => invoke<AudioLangStatus>('audio_download', { lang }),
  audioRemove: (lang: string) => invoke<void>('audio_remove', { lang }),
  audioLanguages: () => invoke<string[]>('audio_languages'),
  /** Raw clip bytes; empty when no installed pack has this text. */
  audioClip: (lang: string, text: string) => invoke<ArrayBuffer>('audio_clip', { lang, text }),
};
