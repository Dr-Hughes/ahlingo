/**
 * Array utilities shared across exercise screens
 */

/**
 * Returns a new array with its elements shuffled using the Fisher-Yates
 * algorithm. Unlike `array.sort(() => Math.random() - 0.5)`, this produces
 * a uniformly distributed shuffle.
 */
export const shuffleArray = <T>(array: T[]): T[] => {
  const shuffled = [...array];
  for (let i = shuffled.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [shuffled[i], shuffled[j]] = [shuffled[j], shuffled[i]];
  }
  return shuffled;
};
