// Pronunciation. Downloaded audio packs come first (see src-tauri/src/audio.rs);
// anything without a clip (tutor text, items not in a pack yet) falls back to
// the platform's Web Speech voice, where the webview has one for the language.
import { api } from './api';
import { languageTag } from './session.svelte';

/** Language codes with an audio pack installed. */
let installed = new Set<string>();

export async function refreshAudio() {
  try {
    installed = new Set(await api.audioLanguages());
  } catch {
    installed = new Set();
  }
}

function code(language: string): string | undefined {
  return languageTag(language)?.split('-')[0].toLowerCase();
}

export function hasAudio(language: string): boolean {
  const c = code(language);
  return !!c && installed.has(c);
}

function voiceFor(tag: string): SpeechSynthesisVoice | undefined {
  if (!('speechSynthesis' in window)) return undefined;
  const voices = speechSynthesis.getVoices();
  const lang = tag.split('-')[0].toLowerCase();
  return voices.find(v => v.lang === tag) ?? voices.find(v => v.lang.toLowerCase().split(/[-_]/)[0] === lang);
}

export function canSpeak(language: string): boolean {
  const tag = languageTag(language);
  return hasAudio(language) || (!!tag && !!voiceFor(tag));
}

let playing: HTMLAudioElement | null = null;

function stop() {
  if (playing) {
    playing.pause();
    URL.revokeObjectURL(playing.src);
    playing = null;
  }
  if ('speechSynthesis' in window) speechSynthesis.cancel();
}

async function playClip(language: string, text: string): Promise<boolean> {
  const c = code(language);
  if (!c || !installed.has(c)) return false;
  try {
    const buf = await api.audioClip(c, text);
    if (!buf || !buf.byteLength) return false;
    stop();
    const el = new Audio(URL.createObjectURL(new Blob([buf], { type: 'audio/webm' })));
    playing = el;
    el.onended = () => { if (playing === el) stop(); };
    await el.play();
    return true;
  } catch (e) {
    console.warn('audio clip failed, using the system voice', e);
    return false;
  }
}

function speakSystem(text: string, language: string) {
  const tag = languageTag(language);
  const voice = tag ? voiceFor(tag) : undefined;
  if (!voice) return;
  stop();
  const u = new SpeechSynthesisUtterance(text.replace(/\u0301/g, ''));
  u.voice = voice;
  u.lang = voice.lang;
  u.rate = 0.9;
  speechSynthesis.speak(u);
}

export async function speak(text: string, language: string) {
  if (!(await playClip(language, text))) speakSystem(text, language);
}

// Voices load asynchronously in some webviews.
if ('speechSynthesis' in window) speechSynthesis.getVoices();
