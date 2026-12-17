/**
 * Shared error-reporting helper for database service failures.
 *
 * Database queries throughout the app are wrapped in try/catch and fall back
 * to an empty array/default object so screens never crash on a DB error.
 * That fallback makes "no data yet" indistinguishable from "the query or
 * database is actually broken" (corruption, disk full, a bad query after a
 * schema change) -- the original failure was only visible via
 * console.log/console.error, which nobody sees in production.
 *
 * `reportDbError` restores some visibility without pulling in a crash
 * reporting SDK: it always logs to the console with structured context, and
 * also keeps a small capped in-memory ring buffer of the most recent
 * failures that a future diagnostics/Settings screen could read and surface.
 */

export interface DbErrorRecord {
  context: string;
  message: string;
  timestamp: number;
}

const MAX_RECENT_DB_ERRORS = 20;

/**
 * Ring buffer of the most recent database errors, newest first.
 * Exported read-only state for a future diagnostics screen; only
 * `reportDbError` should push onto it.
 */
export const recentDbErrors: DbErrorRecord[] = [];

const toMessage = (error: unknown): string => {
  if (error instanceof Error) {
    return error.message;
  }
  try {
    return String(error);
  } catch {
    return 'Unknown error';
  }
};

/**
 * Record a database error that is otherwise being swallowed by a
 * try/catch that returns a fallback value. Logs with structured context
 * and appends to `recentDbErrors`, trimming it to the most recent
 * MAX_RECENT_DB_ERRORS entries.
 */
export const reportDbError = (context: string, error: unknown): void => {
  console.error(`[DB:${context}]`, error);

  recentDbErrors.unshift({
    context,
    message: toMessage(error),
    timestamp: Date.now(),
  });

  if (recentDbErrors.length > MAX_RECENT_DB_ERRORS) {
    recentDbErrors.length = MAX_RECENT_DB_ERRORS;
  }
};
