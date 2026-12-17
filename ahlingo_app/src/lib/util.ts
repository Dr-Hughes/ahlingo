export function shuffle<T>(items: readonly T[]): T[] {
  const a = [...items];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

/** Compare answers ignoring case, surrounding punctuation, stress marks and spacing. */
export function normalise(s: string): string {
  return s
    .normalize('NFC')
    .replace(/́/g, '')
    .toLocaleLowerCase()
    .replace(/[’‘`]/g, "'")
    .replace(/[.,!?¿¡;:«»"“”…]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

export function percent(part: number, whole: number): number {
  return whole > 0 ? Math.round((100 * part) / whole) : 0;
}
