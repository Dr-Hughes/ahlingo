// Day-by-day practice numbers shared by Home and Progress. Days are local
// dates as 'YYYY-MM-DD' (see home_summary in src-tauri/src/queries.rs).
import type { DayActivity } from './api';

export function shiftDay(day: string, by: number): string {
  const d = new Date(`${day}T12:00:00`);
  d.setDate(d.getDate() + by);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function byDay(activity: DayActivity[]): Map<string, DayActivity> {
  return new Map(activity.map(d => [d.day, d]));
}

/** Consecutive practice days ending today, or yesterday if today hasn't started yet. */
export function streak(days: Map<string, DayActivity>, today: string): number {
  let day = days.has(today) ? today : shiftDay(today, -1);
  let n = 0;
  while (days.has(day)) { n++; day = shiftDay(day, -1); }
  return n;
}

/** Totals over the `span` days ending today. */
export function totals(days: Map<string, DayActivity>, today: string, span: number) {
  let answered = 0, correct = 0, active = 0;
  for (let i = 0; i < span; i++) {
    const d = days.get(shiftDay(today, -i));
    if (d) { answered += d.answered; correct += d.correct; active++; }
  }
  return { answered, correct, active };
}

export type CalendarCell = { day: string; n: number; level: number; future: boolean };

/** `weeks` Monday-first columns ending with the current week. */
export function calendar(days: Map<string, DayActivity>, today: string, weeks: number): CalendarCell[] {
  const mondayOffset = (new Date(`${today}T12:00:00`).getDay() + 6) % 7;
  const start = shiftDay(today, -mondayOffset - (weeks - 1) * 7);
  const cells: CalendarCell[] = [];
  for (let i = 0; i < weeks * 7; i++) {
    const day = shiftDay(start, i);
    const n = days.get(day)?.answered ?? 0;
    cells.push({ day, n, future: day > today, level: n === 0 ? 0 : n < 5 ? 1 : n < 15 ? 2 : n < 30 ? 3 : 4 });
  }
  return cells;
}
