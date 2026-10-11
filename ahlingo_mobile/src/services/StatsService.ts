import { executeSqlSingle, rowsToArray } from '../utils/databaseUtils';
import { SQL_QUERIES, TIMEOUTS } from '../utils/constants';
import { reportDbError } from './dbErrorReporter';
import { SQLiteParam } from 'react-native-sqlite-storage';

/**
 * Builds the positional params array for `SQL_QUERIES.GET_USER_STATS_BY_TOPIC`.
 *
 * react-native-sqlite-storage only binds `?` placeholders positionally (no
 * `:name`/`@name` object binding - confirmed by its own addStatement()
 * implementation, which only reads `values` when `values.constructor ===
 * Array`; anything else is bound as zero params, silently). That means the
 * query's 11 placeholders and this array must stay in the exact same order.
 * Each entry below is commented with the `?` position (matching the
 * placeholder-order comment above the query in constants.ts) it fills, so a
 * future edit to either side has an obvious, co-located checklist to update.
 */
const buildStatsByTopicParams = (
  userId: number,
  language: string,
  difficulty: string
): SQLiteParam[] => [
  language, // 1: non-pairs count language
  difficulty, // 2: non-pairs count difficulty
  language, // 3: pairs count language
  difficulty, // 4: pairs count difficulty
  userId, // 5: attempts LEFT JOIN user_id
  language, // 6: WHERE language
  difficulty, // 7: WHERE difficulty
  language, // 8: HAVING non-pairs count language
  difficulty, // 9: HAVING non-pairs count difficulty
  language, // 10: HAVING pairs count language
  difficulty, // 11: HAVING pairs count difficulty
];

/**
 * Builds the positional params array for `SQL_QUERIES.GET_USER_PROGRESS_SUMMARY`.
 * See `buildStatsByTopicParams` above for why this has to stay positional and
 * in sync with the query's placeholder order (also commented in constants.ts).
 */
const buildProgressSummaryParams = (
  userId: number,
  language: string,
  difficulty: string
): SQLiteParam[] => [
  language, // 1: non-pairs count language
  difficulty, // 2: non-pairs count difficulty
  language, // 3: pairs count language
  difficulty, // 4: pairs count difficulty
  userId, // 5: attempts LEFT JOIN user_id
  language, // 6: WHERE language
  difficulty, // 7: WHERE difficulty
];

/**
 * User statistics and progress tracking service
 */

export interface TopicStats {
  topic: string;
  topic_id: number;
  attempted_exercises: number;
  correct_exercises: number;
  total_exercises: number;
  completion_percentage: number;
}

export interface ProgressSummary {
  total_attempted: number;
  total_correct: number;
  total_available: number;
  overall_completion_percentage: number;
  success_rate: number;
}

export interface FailedExercise {
  exercise_id: number;
  exercise_name: string;
  exercise_type: string;
  topic: string;
  topic_id: number;
  difficulty_id: number;
  difficulty_level: string;
  language_id: number;
  language: string;
  last_failed_date: string;
}

/**
 * Get user stats by topic
 */
export const getUserStatsByTopic = async (
  userId: number,
  language: string,
  difficulty: string
): Promise<TopicStats[]> => {
  try {
    // Validate input. This is a caller bug (not a DB failure) being
    // swallowed to an empty array -- e.g. a screen reading stats before the
    // user record has loaded -- so it is not routed through reportDbError,
    // but it can mask the same symptom as a real query failure downstream.
    if (!userId || userId <= 0) {
      console.error('Invalid userId provided to getUserStatsByTopic:', userId);
      return [];
    }

    const results = await executeSqlSingle(
      SQL_QUERIES.GET_USER_STATS_BY_TOPIC,
      buildStatsByTopicParams(userId, language, difficulty),
      TIMEOUTS.QUERY_LONG
    );

    if (!results || !results.rows) {
      return [];
    }

    const stats = rowsToArray<Omit<TopicStats, 'completion_percentage'>>(
      results.rows
    );
    return stats.map(stat => ({
      ...stat,
      completion_percentage:
        stat.total_exercises > 0
          ? Math.round((stat.correct_exercises * 100) / stat.total_exercises)
          : 0,
    }));
  } catch (error) {
    console.error('Failed to get user stats by topic:', error);
    reportDbError('getUserStatsByTopic', error);
    return [];
  }
};

/**
 * Get user progress summary
 */
export const getUserProgressSummary = async (
  userId: number,
  language: string,
  difficulty: string
): Promise<ProgressSummary> => {
  try {
    // Validate input
    if (!userId || userId <= 0) {
      console.error(
        'Invalid userId provided to getUserProgressSummary:',
        userId
      );
      return getDefaultProgressSummary();
    }

    const results = await executeSqlSingle(
      SQL_QUERIES.GET_USER_PROGRESS_SUMMARY,
      buildProgressSummaryParams(userId, language, difficulty),
      TIMEOUTS.QUERY_LONG
    );

    if (results && results.rows && results.rows.length > 0) {
      const row = results.rows.item(0);
      return {
        total_attempted: row.total_attempted,
        total_correct: row.total_correct,
        total_available: row.total_available,
        overall_completion_percentage:
          row.total_available > 0
            ? Math.round((row.total_correct * 100) / row.total_available)
            : 0,
        success_rate:
          row.total_attempted > 0
            ? Math.round((row.total_correct * 100) / row.total_attempted)
            : 0,
      };
    }

    return getDefaultProgressSummary();
  } catch (error) {
    console.error('Failed to get user progress summary:', error);
    reportDbError('getUserProgressSummary', error);
    return getDefaultProgressSummary();
  }
};

/**
 * Get both user stats and summary in one efficient operation
 */
export const getUserStatsAndSummary = async (
  userId: number,
  language: string,
  difficulty: string
): Promise<{
  stats: TopicStats[];
  summary: ProgressSummary;
}> => {
  try {
    // Validate input
    if (!userId || userId <= 0) {
      console.error(
        'Invalid userId provided to getUserStatsAndSummary:',
        userId
      );
      return {
        stats: [],
        summary: getDefaultProgressSummary(),
      };
    }

    // Execute both queries in parallel. NOTE: Promise.all means a failure in
    // either query rejects both -- the outer catch below then discards a
    // *successful* result from the other query too, falling back to an
    // empty stats array AND a zeroed summary even though only one of the two
    // actually failed. That's a bigger loss of (valid) data than the
    // single-query functions above suffer, worth knowing about if this
    // function starts getting blamed for "stats reset to zero" reports.
    const [statsResults, summaryResults] = await Promise.all([
      executeSqlSingle(
        SQL_QUERIES.GET_USER_STATS_BY_TOPIC,
        buildStatsByTopicParams(userId, language, difficulty),
        TIMEOUTS.QUERY_LONG
      ),
      executeSqlSingle(
        SQL_QUERIES.GET_USER_PROGRESS_SUMMARY,
        buildProgressSummaryParams(userId, language, difficulty),
        TIMEOUTS.QUERY_LONG
      ),
    ]);

    // Process stats results
    const stats = statsResults
      ? rowsToArray<Omit<TopicStats, 'completion_percentage'>>(
          statsResults.rows
        ).map(stat => ({
          ...stat,
          completion_percentage:
            stat.total_exercises > 0
              ? Math.round(
                  (stat.correct_exercises * 100) / stat.total_exercises
                )
              : 0,
        }))
      : [];

    // Process summary results
    let summary: ProgressSummary;
    if (
      summaryResults &&
      summaryResults.rows &&
      summaryResults.rows.length > 0
    ) {
      const row = summaryResults.rows.item(0);
      summary = {
        total_attempted: row.total_attempted,
        total_correct: row.total_correct,
        total_available: row.total_available,
        overall_completion_percentage:
          row.total_available > 0
            ? Math.round((row.total_correct * 100) / row.total_available)
            : 0,
        success_rate:
          row.total_attempted > 0
            ? Math.round((row.total_correct * 100) / row.total_attempted)
            : 0,
      };
    } else {
      summary = getDefaultProgressSummary();
    }

    return { stats, summary };
  } catch (error) {
    console.error('Failed to get user stats and summary:', error);
    reportDbError('getUserStatsAndSummary', error);
    return {
      stats: [],
      summary: getDefaultProgressSummary(),
    };
  }
};

/**
 * Get user failed exercises
 */
export const getUserFailedExercises = async (
  userId: number
): Promise<FailedExercise[]> => {
  try {
    // Validate input
    if (!userId || userId <= 0) {
      console.error(
        'Invalid userId provided to getUserFailedExercises:',
        userId
      );
      return [];
    }

    const results = await executeSqlSingle(
      SQL_QUERIES.GET_FAILED_EXERCISES,
      [userId, userId],
      TIMEOUTS.QUERY_LONG
    );

    return results ? rowsToArray<FailedExercise>(results.rows) : [];
  } catch (error) {
    console.error('Failed to get user failed exercises:', error);
    reportDbError('getUserFailedExercises', error);
    return [];
  }
};

/**
 * Get default progress summary
 */
const getDefaultProgressSummary = (): ProgressSummary => ({
  total_attempted: 0,
  total_correct: 0,
  total_available: 0,
  overall_completion_percentage: 0,
  success_rate: 0,
});
