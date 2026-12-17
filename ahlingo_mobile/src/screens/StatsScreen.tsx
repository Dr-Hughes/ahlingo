import React, { useState, useRef, useCallback } from 'react';
import { View, StyleSheet, Text, ScrollView, Alert } from 'react-native';
import { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useFocusEffect } from '@react-navigation/native';
import { RootStackParamList } from '../types';
import { getUserStatsAndSummary } from '../services/StatsService';
import {
  getMostRecentUser,
  getUserSettings,
  getUserId,
} from '../services/UserService';
import { useTheme } from '../contexts/ThemeContext';
import SkeletonLoader from '../components/SkeletonLoader';
import { logger } from '../utils/logger';

type StatsScreenNavigationProp = NativeStackNavigationProp<
  RootStackParamList,
  'Stats'
>;

interface Props {
  navigation: StatsScreenNavigationProp;
}

interface TopicStats {
  topic: string;
  topic_id: number;
  attempted_exercises: number;
  correct_exercises: number;
  total_exercises: number;
  completion_percentage: number;
}

interface ProgressSummary {
  total_attempted: number;
  total_correct: number;
  total_available: number;
  overall_completion_percentage: number;
  success_rate: number;
}

const StatsScreen: React.FC<Props> = () => {
  const { theme } = useTheme();
  const [loading, setLoading] = useState(true);
  const [topicStats, setTopicStats] = useState<TopicStats[]>([]);
  const [progressSummary, setProgressSummary] =
    useState<ProgressSummary | null>(null);
  const [userLanguage, setUserLanguage] = useState<string>('');
  const [userDifficulty, setUserDifficulty] = useState<string>('');
  // Guards against setState after the screen has lost focus/unmounted and
  // against overlapping loads. Each underlying DB call already enforces its
  // own timeout (see `withTimeout`/`executeQuery` in databaseUtils.ts), so
  // this screen no longer needs its own AbortController/Promise.race layer
  // on top of that -- it just needs to not update state once it's gone.
  const isActiveRef = useRef(true);
  const isLoadingRef = useRef(false);

  const loadUserStats = useCallback(async () => {
    // Prevent multiple concurrent requests
    if (isLoadingRef.current) {
      logger.log(
        'Stats loading already in progress, skipping duplicate request'
      );
      return;
    }

    isLoadingRef.current = true;

    try {
      setLoading(true);

      // Get user settings (this creates user if doesn't exist)
      const username = await getMostRecentUser();
      const userSettings = await getUserSettings(username);

      // Now get the user ID
      const userId = await getUserId(username);

      if (!userId) {
        if (isActiveRef.current) {
          setLoading(false);
          Alert.alert('Error', 'Failed to initialize user. Please try again.');
        }
        return;
      }

      // Get user's language and difficulty from settings
      const language = userSettings.language || 'French';
      const difficulty = userSettings.difficulty || 'Beginner';

      if (!isActiveRef.current) return;

      // Store for display in UI
      setUserLanguage(language);
      setUserDifficulty(difficulty);

      // Load topic stats and progress summary using batched function
      const { stats: topicData, summary: summaryData } =
        await getUserStatsAndSummary(userId, language, difficulty);

      if (!isActiveRef.current) return;

      setTopicStats(topicData);
      setProgressSummary(summaryData);
    } catch (error) {
      if (!isActiveRef.current) return;

      console.error('Failed to load user stats:', error);
      const isTimeout =
        error instanceof Error && error.message.includes('timed out');
      Alert.alert(
        isTimeout ? 'Timeout' : 'Error',
        isTimeout
          ? 'Loading statistics is taking too long. Please try again.'
          : 'Failed to load statistics. Please try again.'
      );
    } finally {
      // Always clear the loading guard
      isLoadingRef.current = false;

      if (isActiveRef.current) {
        setLoading(false);
      }
    }
  }, []);

  useFocusEffect(
    useCallback(() => {
      isActiveRef.current = true;
      loadUserStats();

      // Cleanup function - runs when screen loses focus or unmounts
      return () => {
        isActiveRef.current = false;
        // Clear loading guard
        isLoadingRef.current = false;
        // Reset loading state when leaving screen
        setLoading(true);
      };
    }, [loadUserStats])
  );

  const renderProgressBar = (percentage: number) => {
    return (
      <View style={styles.progressBarContainer}>
        <View style={styles.progressBarBackground}>
          <View
            style={[
              styles.progressBarFill,
              { width: `${Math.min(percentage || 0, 100)}%` },
            ]}
          />
        </View>
        <Text style={styles.progressText}>{percentage || 0}%</Text>
      </View>
    );
  };

  const styles = createStyles(theme);

  if (loading) {
    return (
      <View style={styles.container} testID="stats-loading">
        <ScrollView
          style={styles.scrollView}
          showsVerticalScrollIndicator={false}
        >
          {/* Overall Progress Summary skeleton */}
          <View style={styles.summaryCard}>
            <SkeletonLoader
              width="55%"
              height={22}
              style={styles.skeletonCentered}
            />
            <SkeletonLoader
              width="40%"
              height={14}
              style={[styles.skeletonCentered, styles.skeletonSpacingLg]}
            />
            <View style={[styles.summaryStats, styles.skeletonSpacingXl]}>
              <SkeletonLoader width={48} height={32} />
              <SkeletonLoader width={48} height={32} />
              <SkeletonLoader width={48} height={32} />
            </View>
            <SkeletonLoader
              width="100%"
              height={12}
              style={styles.skeletonSpacingLg}
            />
            <SkeletonLoader width="100%" height={12} />
          </View>

          {/* Topic Breakdown skeleton */}
          <View style={styles.topicsSection}>
            <SkeletonLoader
              width="45%"
              height={20}
              style={styles.skeletonSpacingMd}
            />
            {[1, 2, 3].map(key => (
              <View key={key} style={styles.topicCard}>
                <SkeletonLoader
                  width="60%"
                  height={16}
                  style={styles.skeletonSpacingMd}
                />
                <SkeletonLoader
                  width="35%"
                  height={12}
                  style={styles.skeletonSpacingLg}
                />
                <SkeletonLoader width="100%" height={10} />
              </View>
            ))}
          </View>
        </ScrollView>
      </View>
    );
  }

  return (
    <View style={styles.container}>
      <ScrollView
        style={styles.scrollView}
        showsVerticalScrollIndicator={false}
      >
        {/* Overall Progress Summary */}
        {progressSummary && (
          <View style={styles.summaryCard}>
            <Text style={styles.summaryTitle}>Overall Progress</Text>
            {userLanguage && userDifficulty && (
              <Text style={styles.summarySubtitle}>
                {userLanguage} • {userDifficulty} Level
              </Text>
            )}
            <View style={styles.summaryStats}>
              <View style={styles.statItem}>
                <Text style={styles.statNumber}>
                  {progressSummary.total_correct}
                </Text>
                <Text style={styles.statLabel}>Completed</Text>
              </View>
              <View style={styles.statItem}>
                <Text style={styles.statNumber}>
                  {progressSummary.total_attempted}
                </Text>
                <Text style={styles.statLabel}>Attempted</Text>
              </View>
              <View style={styles.statItem}>
                <Text style={styles.statNumber}>
                  {progressSummary.total_available}
                </Text>
                <Text style={styles.statLabel}>Available</Text>
              </View>
            </View>
            <View style={styles.overallProgress}>
              <Text style={styles.overallProgressLabel}>
                Overall Completion:{' '}
                {progressSummary.overall_completion_percentage || 0}%
              </Text>
              {renderProgressBar(
                progressSummary.overall_completion_percentage || 0
              )}
            </View>
            <View style={styles.overallProgress}>
              <Text style={styles.overallProgressLabel}>
                Success Rate: {progressSummary.success_rate || 0}%
              </Text>
              {renderProgressBar(progressSummary.success_rate || 0)}
            </View>
          </View>
        )}

        {/* Topic Breakdown */}
        <View style={styles.topicsSection}>
          <Text style={styles.sectionTitle}>Progress by Topic</Text>
          {userLanguage && userDifficulty && (
            <Text style={styles.sectionSubtitle}>
              Showing {userLanguage} • {userDifficulty} Level
            </Text>
          )}
          {topicStats.length > 0 ? (
            topicStats.map(topic => (
              <View key={topic.topic_id} style={styles.topicCard}>
                <View style={styles.topicHeader}>
                  <Text style={styles.topicName}>{topic.topic}</Text>
                  <Text style={styles.topicStats}>
                    {topic.correct_exercises}/{topic.total_exercises}
                  </Text>
                </View>
                <Text style={styles.topicAttempted}>
                  Attempted: {topic.attempted_exercises} exercises
                </Text>
                {renderProgressBar(topic.completion_percentage || 0)}
              </View>
            ))
          ) : (
            <View style={styles.noDataCard}>
              <Text style={styles.noDataText}>No exercise data yet.</Text>
              <Text style={styles.noDataSubtext}>
                Start completing exercises to see your progress!
              </Text>
            </View>
          )}
        </View>
      </ScrollView>
    </View>
  );
};

const createStyles = (currentTheme: ReturnType<typeof useTheme>['theme']) =>
  StyleSheet.create({
    container: {
      flex: 1,
      backgroundColor: currentTheme.colors.background,
    },
    scrollView: {
      flex: 1,
    },
    summaryCard: {
      backgroundColor: currentTheme.colors.surface,
      margin: currentTheme.spacing.lg,
      padding: currentTheme.spacing.xl,
      borderRadius: currentTheme.borderRadius.md,
      ...currentTheme.shadows.lg,
    },
    summaryTitle: {
      fontSize: currentTheme.typography.fontSizes.xl,
      fontWeight: currentTheme.typography.fontWeights.bold,
      color: currentTheme.colors.text,
      marginBottom: currentTheme.spacing.base,
      textAlign: 'center',
    },
    summarySubtitle: {
      fontSize: currentTheme.typography.fontSizes.base,
      color: currentTheme.colors.textSecondary,
      marginBottom: currentTheme.spacing.lg,
      textAlign: 'center',
      fontStyle: 'italic',
    },
    summaryStats: {
      flexDirection: 'row',
      justifyContent: 'space-around',
      marginBottom: currentTheme.spacing.xl,
    },
    statItem: {
      alignItems: 'center',
    },
    statNumber: {
      fontSize: currentTheme.typography.fontSizes['3xl'],
      fontWeight: currentTheme.typography.fontWeights.bold,
      color: currentTheme.colors.primary,
    },
    statLabel: {
      fontSize: currentTheme.typography.fontSizes.sm,
      color: currentTheme.colors.textSecondary,
      marginTop: currentTheme.spacing.xs,
    },
    overallProgress: {
      marginBottom: currentTheme.spacing.lg,
    },
    overallProgressLabel: {
      fontSize: currentTheme.typography.fontSizes.lg,
      fontWeight: currentTheme.typography.fontWeights.semibold,
      color: currentTheme.colors.text,
      marginBottom: currentTheme.spacing.base,
    },
    progressBarContainer: {
      flexDirection: 'row',
      alignItems: 'center',
    },
    progressBarBackground: {
      flex: 1,
      height: currentTheme.spacing.base,
      backgroundColor: currentTheme.colors.border,
      borderRadius: currentTheme.borderRadius.sm,
      marginRight: currentTheme.spacing.md,
    },
    progressBarFill: {
      height: '100%',
      backgroundColor: currentTheme.colors.success,
      borderRadius: currentTheme.borderRadius.sm,
    },
    progressText: {
      fontSize: currentTheme.typography.fontSizes.base,
      fontWeight: currentTheme.typography.fontWeights.semibold,
      color: currentTheme.colors.text,
      minWidth: 40,
    },
    topicsSection: {
      margin: currentTheme.spacing.lg,
    },
    sectionTitle: {
      fontSize: currentTheme.typography.fontSizes.xl,
      fontWeight: currentTheme.typography.fontWeights.bold,
      color: currentTheme.colors.text,
      marginBottom: currentTheme.spacing.xs,
    },
    sectionSubtitle: {
      fontSize: currentTheme.typography.fontSizes.base,
      color: currentTheme.colors.textSecondary,
      marginBottom: currentTheme.spacing.md,
      fontStyle: 'italic',
    },
    topicCard: {
      backgroundColor: currentTheme.colors.surface,
      padding: currentTheme.spacing.lg,
      borderRadius: currentTheme.borderRadius.base,
      marginBottom: currentTheme.spacing.md,
      ...currentTheme.shadows.base,
    },
    topicHeader: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      marginBottom: currentTheme.spacing.xs,
    },
    topicName: {
      fontSize: currentTheme.typography.fontSizes.lg,
      fontWeight: currentTheme.typography.fontWeights.semibold,
      color: currentTheme.colors.text,
    },
    topicStats: {
      fontSize: currentTheme.typography.fontSizes.lg,
      fontWeight: currentTheme.typography.fontWeights.bold,
      color: currentTheme.colors.primary,
    },
    topicAttempted: {
      fontSize: currentTheme.typography.fontSizes.base,
      color: currentTheme.colors.textSecondary,
      marginBottom: currentTheme.spacing.base,
    },
    noDataCard: {
      backgroundColor: currentTheme.colors.surface,
      padding: currentTheme.spacing['4xl'],
      borderRadius: currentTheme.borderRadius.base,
      alignItems: 'center',
      ...currentTheme.shadows.base,
    },
    noDataText: {
      fontSize: currentTheme.typography.fontSizes.lg,
      fontWeight: currentTheme.typography.fontWeights.semibold,
      color: currentTheme.colors.textSecondary,
      marginBottom: currentTheme.spacing.base,
      textAlign: 'center',
    },
    noDataSubtext: {
      fontSize: currentTheme.typography.fontSizes.base,
      color: currentTheme.colors.textLight,
      textAlign: 'center',
    },
    skeletonCentered: {
      alignSelf: 'center',
    },
    skeletonSpacingMd: {
      marginTop: currentTheme.spacing.base,
    },
    skeletonSpacingLg: {
      marginTop: currentTheme.spacing.lg,
    },
    skeletonSpacingXl: {
      marginTop: currentTheme.spacing.xl,
    },
  });

export default StatsScreen;
