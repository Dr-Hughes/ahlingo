// "Report a problem" for an exercise: opens a pre-filled GitHub issue. Nothing
// is sent unless the learner submits it themselves. exercise_name is stable
// across content updates, so a report can be traced back to the generated item.
import { api, EXERCISE_TYPES, type ExerciseInfo } from './api';
import { session } from './session.svelte';
import { openExternal } from './links';

const ISSUES_URL = 'https://github.com/Dr-Hughes/ahlingo/issues/new';
let contentVersion: Promise<string | null> | null = null;

export async function reportExercise(ex: ExerciseInfo) {
  contentVersion ??= api.appInfo().then(i => i.contentVersion).catch(() => null);
  const s = session.settings;
  const type = EXERCISE_TYPES.find(t => t.type === ex.exercise_type)?.label ?? ex.exercise_type;
  const body = [
    "**What's wrong?**",
    '',
    '<!-- e.g. a wrong translation, a misspelling, a gap that two answers could fill -->',
    '',
    '---',
    `- Exercise: \`${ex.exercise_name}\``,
    `- ${s.language} · ${s.difficulty} · ${type}${ex.topic_name ? ` · ${ex.topic_name}` : ''}`,
    `- Content version: ${(await contentVersion) ?? 'unknown'}`,
  ].join('\n');
  const params = new URLSearchParams({
    title: `Exercise problem: ${s.language} ${type}${ex.topic_name ? `, ${ex.topic_name}` : ''}`,
    body,
    labels: 'content',
  });
  openExternal(`${ISSUES_URL}?${params}`);
}
