/**
 * Dev-only logging. `console.error`/`console.warn` calls are left alone
 * since those surface real error paths; `logger.log`/`logger.debug` replace
 * `console.log`/`console.debug` so debug output doesn't ship to production.
 */
export const logger = {
  log: (...args: unknown[]): void => {
    if (__DEV__) {
      console.log(...args);
    }
  },
  debug: (...args: unknown[]): void => {
    if (__DEV__) {
      console.debug(...args);
    }
  },
};
