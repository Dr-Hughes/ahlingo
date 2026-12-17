import React, { useState, useEffect, useRef } from 'react';
import {
  View,
  StyleSheet,
  Text,
  ScrollView,
  ActivityIndicator,
  Alert,
  TouchableOpacity,
} from 'react-native';
import Icon from 'react-native-vector-icons/MaterialIcons';
import { RouteProp } from '@react-navigation/native';
import { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useSelector } from 'react-redux';
import { RootStackParamList, PairExercise, ExerciseInfo } from '../types';
import { RootState } from '../store';
import PairButton from '../components/PairButton';
import ShuffleProgressBar from '../components/ShuffleProgressBar';
import {
  getRandomExerciseForTopic,
  getPairExercises,
  recordExerciseAttemptForCurrentUser,
} from '../services/ExerciseFacadeService';
import { getUserContext } from '../services/UserService';
import { useTheme } from '../contexts/ThemeContext';
import TTSService from '../services/TTSService';
import { shuffleArray } from '../utils/arrayUtils';
import {
  useShuffleExitGuard,
  useExerciseParamsGuard,
} from '../hooks/useShuffleExitGuard';

type PairsGameScreenRouteProp = RouteProp<RootStackParamList, 'PairsGame'>;
type PairsGameScreenNavigationProp = NativeStackNavigationProp<
  RootStackParamList,
  'PairsGame'
>;

interface Props {
  route: PairsGameScreenRouteProp;
  navigation: PairsGameScreenNavigationProp;
}

interface PairItem {
  text: string;
  pairId: number;
  originalIndex: number;
}

interface GameState {
  selectedLeft: number | null;
  selectedRight: number | null;
  matchedPairs: number[];
  correctCount: number;
  incorrectCount: number;
  showCompletionMessage: boolean;
}

const PairsGameScreen: React.FC<Props> = ({ route, navigation }) => {
  const { topicId, shuffleContext, exerciseInfo } = route.params || {};
  const { settings } = useSelector((state: RootState) => state.settings);
  const { theme } = useTheme();

  useExerciseParamsGuard(topicId, exerciseInfo, navigation);

  const [loading, setLoading] = useState(true);
  const [currentExercise, setCurrentExercise] = useState<ExerciseInfo | null>(
    null
  );
  const [pairs, setPairs] = useState<PairExercise[]>([]);
  const [leftColumn, setLeftColumn] = useState<PairItem[]>([]);
  const [rightColumn, setRightColumn] = useState<PairItem[]>([]);
  const [gameState, setGameState] = useState<GameState>({
    selectedLeft: null,
    selectedRight: null,
    matchedPairs: [],
    correctCount: 0,
    incorrectCount: 0,
    showCompletionMessage: false,
  });
  const [userLanguage, setUserLanguage] = useState<string>('French');
  const [isProcessingMatch, setIsProcessingMatch] = useState(false);
  const mismatchResetTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(
    null
  );
  // Tracks whether any mismatch has occurred in the current exercise,
  // updated synchronously (unlike gameState.incorrectCount) so the
  // success/failure decision never reads a stale closure value.
  const hasIncorrectAttemptRef = useRef(false);

  useEffect(() => {
    if (topicId || exerciseInfo) {
      loadGameData();
    }
  }, [topicId, exerciseInfo]);

  // Clear any pending mismatch-reset timeout on unmount so it doesn't call
  // setState after this screen has been navigated away from.
  useEffect(() => {
    return () => {
      if (mismatchResetTimeoutRef.current) {
        clearTimeout(mismatchResetTimeoutRef.current);
      }
    };
  }, []);

  useShuffleExitGuard(shuffleContext, navigation);

  const loadGameData = async () => {
    try {
      setLoading(true);

      // Get complete user context in single call
      const userContext = await getUserContext();

      if (!userContext) {
        Alert.alert('Error', 'Failed to initialize user. Please try again.');
        return;
      }

      const language =
        userContext.settings.language || settings.language || 'French';
      const difficulty =
        userContext.settings.difficulty || settings.difficulty || 'Beginner';

      setUserLanguage(language);

      let exercise: ExerciseInfo | null = null;

      // Use the specific exercise if one was provided (e.g. shuffle mode or
      // retrying a specific failed exercise) instead of a random one.
      if (exerciseInfo) {
        exercise = exerciseInfo;
      } else if (topicId) {
        // Get random exercise for this topic (prioritizing untried exercises)
        exercise = await getRandomExerciseForTopic(
          topicId,
          language,
          difficulty,
          userContext.userId
        );
      }

      if (!exercise) {
        setLoading(false);
        Alert.alert('Error', 'No exercises found for this topic.');
        navigation.goBack();
        return;
      }

      setCurrentExercise(exercise);

      // Get pairs for this exercise
      const exercisePairs = await getPairExercises(exercise.id);

      if (exercisePairs.length === 0) {
        setLoading(false);
        Alert.alert('Error', 'No pairs found for this exercise.');
        navigation.goBack();
        return;
      }

      setupGame(exercisePairs);
    } catch (error) {
      console.error('Failed to load game data:', error);
      Alert.alert('Error', 'Failed to load game. Please try again.');
      navigation.goBack();
    } finally {
      setLoading(false);
    }
  };

  const setupGame = (exercisePairs: PairExercise[]) => {
    setPairs(exercisePairs);

    // Create left and right column items
    const leftItems: PairItem[] = exercisePairs.map((pair, index) => ({
      text: pair.language_1_content,
      pairId: index,
      originalIndex: index,
    }));

    const rightItems: PairItem[] = exercisePairs.map((pair, index) => ({
      text: pair.language_2_content,
      pairId: index,
      originalIndex: index,
    }));

    // Shuffle both columns independently
    setLeftColumn(shuffleArray(leftItems));
    setRightColumn(shuffleArray(rightItems));

    // Reset game state
    setGameState({
      selectedLeft: null,
      selectedRight: null,
      matchedPairs: [],
      correctCount: 0,
      incorrectCount: 0,
      showCompletionMessage: false,
    });
    hasIncorrectAttemptRef.current = false;
  };

  const handleButtonPress = async (pairId: number, column: number) => {
    if (isProcessingMatch) return;

    setGameState(prevState => {
      const newState = { ...prevState };

      if (column === 0) {
        // Left column
        if (newState.selectedLeft === pairId) {
          // Deselect if already selected
          newState.selectedLeft = null;
        } else {
          // Select this button
          newState.selectedLeft = pairId;
        }
      } else {
        // Right column
        if (newState.selectedRight === pairId) {
          // Deselect if already selected
          newState.selectedRight = null;
        } else {
          // Select this button
          newState.selectedRight = pairId;
        }
      }

      return newState;
    });
  };

  // Check for matches whenever selections change
  useEffect(() => {
    if (
      gameState.selectedLeft !== null &&
      gameState.selectedRight !== null &&
      !isProcessingMatch
    ) {
      checkMatch();
    }
  }, [gameState.selectedLeft, gameState.selectedRight]);

  const checkMatch = async () => {
    if (gameState.selectedLeft === null || gameState.selectedRight === null)
      return;

    setIsProcessingMatch(true);

    if (gameState.selectedLeft === gameState.selectedRight) {
      // Correct match!
      const newMatchedPairs = [
        ...gameState.matchedPairs,
        gameState.selectedLeft!,
      ];

      setGameState(prevState => ({
        ...prevState,
        matchedPairs: newMatchedPairs,
        correctCount: prevState.correctCount + 1,
        selectedLeft: null,
        selectedRight: null,
      }));

      // Check if all pairs are matched (exercise completed)
      if (newMatchedPairs.length === pairs.length) {
        // Show completion message
        setGameState(prevState => ({
          ...prevState,
          showCompletionMessage: true,
        }));

        // Record exercise completion
        if (currentExercise) {
          // Exercise is considered successful only if user had no incorrect attempts
          const isSuccessful = !hasIncorrectAttemptRef.current;
          await recordExerciseAttemptForCurrentUser(
            currentExercise.id,
            isSuccessful
          );
        }

        // Handle shuffle mode completion
        if (shuffleContext) {
          // Don't auto-transition in shuffle mode - let user manually proceed
          // The transition will happen when they press the next button in the UI
        }
      }
    } else {
      // Incorrect match
      hasIncorrectAttemptRef.current = true;
      setGameState(prevState => ({
        ...prevState,
        incorrectCount: prevState.incorrectCount + 1,
      }));

      // Reset selection after 1 second delay. Clear any previous pending
      // reset first so two mismatches within the delay window don't both
      // fire and one doesn't clobber a newer, still-in-progress selection.
      if (mismatchResetTimeoutRef.current) {
        clearTimeout(mismatchResetTimeoutRef.current);
      }
      mismatchResetTimeoutRef.current = setTimeout(() => {
        setGameState(prevState => ({
          ...prevState,
          selectedLeft: null,
          selectedRight: null,
        }));
      }, 1000);
    }

    setIsProcessingMatch(false);
  };

  const handleRefresh = () => {
    loadGameData();
  };

  const handleContinue = () => {
    if (shuffleContext) {
      const isSuccessful = !hasIncorrectAttemptRef.current;
      shuffleContext.onComplete(isSuccessful ? 'correct' : 'incorrect');
    } else {
      // Load new exercise
      loadGameData();
    }
  };

  const handleSkip = () => {
    // Bypasses checkMatch/recordExerciseAttemptForCurrentUser entirely, so no
    // attempt is ever recorded for this exercise.
    shuffleContext?.onComplete('skipped');
  };

  const handleSpeak = async (text: string, column: number) => {
    try {
      // Determine if this is column 0 (left - typically native language) or column 1 (right - typically target language)
      if (column === 0) {
        // Left column - usually English, use English TTS
        await TTSService.speakEnglish(text, { rate: 0.5 });
      } else {
        // Right column - target language (e.g., French), use target language TTS
        await TTSService.speakWithLanguageDetection(text, userLanguage, {
          rate: 0.5,
        });
      }
    } catch (error) {
      console.error('Failed to speak text:', error);
      // Don't show user error for TTS failures, just log it
    }
  };

  const styles = createStyles(theme);

  if (loading) {
    return (
      <View style={styles.loadingContainer}>
        <ActivityIndicator size="large" color={theme.colors.primary} />
        <Text style={styles.loadingText}>Loading game...</Text>
      </View>
    );
  }

  return (
    <View style={styles.container}>
      {/* Header with refresh button - hidden in shuffle mode */}
      {!shuffleContext && (
        <View style={styles.header}>
          <TouchableOpacity
            style={styles.refreshButton}
            onPress={handleRefresh}
            accessibilityRole="button"
          >
            <View style={styles.buttonContent}>
              <Icon
                name="refresh"
                size={theme.typography.fontSizes.base}
                color={theme.colors.background}
              />
              <Text style={styles.refreshButtonText}> New Exercise</Text>
            </View>
          </TouchableOpacity>
        </View>
      )}

      {/* Shuffle progress + skip - only shown during a shuffle session */}
      {shuffleContext && (
        <View style={styles.shuffleHeader}>
          <View style={styles.shuffleProgressWrapper}>
            <ShuffleProgressBar
              current={shuffleContext.currentChallenge}
              total={shuffleContext.totalChallenges}
            />
          </View>
          <TouchableOpacity
            style={styles.skipButton}
            onPress={handleSkip}
            activeOpacity={0.7}
            accessibilityRole="button"
          >
            <Text style={styles.skipButtonText}>Skip</Text>
          </TouchableOpacity>
        </View>
      )}

      {/* Score display */}
      <View style={styles.scoreContainer}>
        <Text style={styles.scoreText}>Correct: {gameState.correctCount}</Text>
        <Text style={styles.scoreText}>
          Incorrect: {gameState.incorrectCount}
        </Text>
      </View>

      {/* Game area */}
      <View style={styles.gameContainer}>
        {/* Left column */}
        <View style={styles.column}>
          <ScrollView
            style={styles.scrollView}
            contentContainerStyle={styles.scrollContent}
            showsVerticalScrollIndicator={false}
          >
            {leftColumn.map((item, index) => (
              <PairButton
                key={`left-${index}`}
                text={item.text}
                pairId={item.pairId}
                column={0}
                selected={gameState.selectedLeft === item.pairId}
                matched={gameState.matchedPairs.includes(item.pairId)}
                onPress={handleButtonPress}
                onSpeak={handleSpeak}
              />
            ))}
          </ScrollView>
        </View>

        {/* Right column */}
        <View style={styles.column}>
          <ScrollView
            style={styles.scrollView}
            contentContainerStyle={styles.scrollContent}
            showsVerticalScrollIndicator={false}
          >
            {rightColumn.map((item, index) => (
              <PairButton
                key={`right-${index}`}
                text={item.text}
                pairId={item.pairId}
                column={1}
                selected={gameState.selectedRight === item.pairId}
                matched={gameState.matchedPairs.includes(item.pairId)}
                onPress={handleButtonPress}
                onSpeak={handleSpeak}
              />
            ))}
          </ScrollView>
        </View>
      </View>

      {/* Completion Message Overlay */}
      {gameState.showCompletionMessage && (
        <View style={styles.completionOverlay}>
          <View style={styles.completionMessage}>
            {gameState.incorrectCount === 0 ? (
              <Text style={styles.completionTitle}>🎉 Perfect!</Text>
            ) : (
              <View style={styles.completionTitleRow}>
                <Icon
                  name="check-circle"
                  size={theme.typography.fontSizes['2xl']}
                  color={theme.colors.text}
                />
                <Text
                  style={[styles.completionTitle, styles.completionTitleInRow]}
                >
                  {' '}
                  Exercise Complete!
                </Text>
              </View>
            )}
            <Text style={styles.completionText}>
              {gameState.incorrectCount === 0
                ? 'All pairs matched with no mistakes!'
                : `All pairs matched! ${gameState.correctCount} correct, ${gameState.incorrectCount} incorrect.`}
            </Text>
            <TouchableOpacity
              style={[
                styles.continueButton,
                {
                  backgroundColor:
                    gameState.incorrectCount === 0
                      ? theme.colors.success
                      : theme.colors.primary,
                },
              ]}
              onPress={handleContinue}
              accessibilityRole="button"
            >
              <View style={styles.buttonContent}>
                {shuffleContext && (
                  <Icon
                    name={
                      gameState.incorrectCount === 0
                        ? 'check-circle'
                        : 'arrow-forward'
                    }
                    size={theme.typography.fontSizes.lg}
                    color={theme.colors.surface}
                  />
                )}
                <Text style={styles.continueButtonText}>
                  {shuffleContext
                    ? gameState.incorrectCount === 0
                      ? ' Perfect! Next Exercise'
                      : ' Next Exercise'
                    : 'Next Exercise'}
                </Text>
              </View>
            </TouchableOpacity>
          </View>
        </View>
      )}
    </View>
  );
};

const createStyles = (currentTheme: ReturnType<typeof useTheme>['theme']) =>
  StyleSheet.create({
    container: {
      flex: 1,
      backgroundColor: currentTheme.colors.background,
    },
    loadingContainer: {
      flex: 1,
      justifyContent: 'center',
      alignItems: 'center',
      backgroundColor: currentTheme.colors.background,
    },
    loadingText: {
      marginTop: currentTheme.spacing.lg,
      fontSize: currentTheme.typography.fontSizes.lg,
      color: currentTheme.colors.textSecondary,
    },
    header: {
      backgroundColor: currentTheme.colors.surface,
      paddingVertical: currentTheme.spacing.md,
      paddingHorizontal: currentTheme.spacing.lg,
      borderBottomWidth: 1,
      borderBottomColor: currentTheme.colors.border,
      alignItems: 'center',
    },
    refreshButton: {
      backgroundColor: currentTheme.colors.primary,
      paddingVertical: currentTheme.spacing.base,
      paddingHorizontal: currentTheme.spacing.lg,
      borderRadius: currentTheme.spacing.xl,
      ...currentTheme.shadows.base,
    },
    refreshButtonText: {
      color: currentTheme.colors.background,
      fontSize: currentTheme.typography.fontSizes.base,
      fontWeight: currentTheme.typography.fontWeights.semibold,
    },
    buttonContent: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'center',
    },
    shuffleHeader: {
      flexDirection: 'row',
      alignItems: 'center',
      backgroundColor: currentTheme.colors.surface,
      paddingVertical: currentTheme.spacing.md,
      paddingHorizontal: currentTheme.spacing.lg,
      borderBottomWidth: 1,
      borderBottomColor: currentTheme.colors.border,
    },
    shuffleProgressWrapper: {
      flex: 1,
    },
    skipButton: {
      marginLeft: currentTheme.spacing.base,
      paddingVertical: currentTheme.spacing.xs,
      paddingHorizontal: currentTheme.spacing.base,
      borderRadius: currentTheme.borderRadius.base,
      borderWidth: 1,
      borderColor: currentTheme.colors.border,
      backgroundColor: currentTheme.colors.background,
    },
    skipButtonText: {
      color: currentTheme.colors.textSecondary,
      fontSize: currentTheme.typography.fontSizes.sm,
      fontWeight: currentTheme.typography.fontWeights.semibold,
    },
    scoreContainer: {
      flexDirection: 'row',
      justifyContent: 'space-around',
      backgroundColor: currentTheme.colors.surface,
      paddingVertical: currentTheme.spacing.md,
      marginBottom: 1,
    },
    scoreText: {
      fontSize: currentTheme.typography.fontSizes.lg,
      fontWeight: currentTheme.typography.fontWeights.semibold,
      color: currentTheme.colors.text,
    },
    gameContainer: {
      flex: 1,
      flexDirection: 'row',
    },
    column: {
      flex: 1,
      paddingHorizontal: currentTheme.spacing.base,
    },
    scrollView: {
      flex: 1,
    },
    scrollContent: {
      paddingVertical: currentTheme.spacing.lg,
    },
    completionOverlay: {
      position: 'absolute',
      top: 0,
      left: 0,
      right: 0,
      bottom: 0,
      backgroundColor: 'rgba(0, 0, 0, 0.7)',
      justifyContent: 'center',
      alignItems: 'center',
      zIndex: 1000,
    },
    completionMessage: {
      backgroundColor: currentTheme.colors.surface,
      padding: currentTheme.spacing['2xl'],
      borderRadius: currentTheme.borderRadius.lg,
      alignItems: 'center',
      maxWidth: '80%',
      ...currentTheme.shadows.lg,
    },
    completionTitleRow: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'center',
      marginBottom: currentTheme.spacing.lg,
    },
    completionTitle: {
      fontSize: currentTheme.typography.fontSizes['2xl'],
      fontWeight: currentTheme.typography.fontWeights.bold,
      color: currentTheme.colors.text,
      marginBottom: currentTheme.spacing.lg,
      textAlign: 'center',
    },
    completionTitleInRow: {
      marginBottom: 0,
    },
    completionText: {
      fontSize: currentTheme.typography.fontSizes.lg,
      color: currentTheme.colors.textSecondary,
      marginBottom: currentTheme.spacing['2xl'],
      textAlign: 'center',
      lineHeight: 24,
    },
    continueButton: {
      paddingVertical: currentTheme.spacing.lg,
      paddingHorizontal: currentTheme.spacing['2xl'],
      borderRadius: currentTheme.borderRadius.base,
      minWidth: 200,
      alignItems: 'center',
      ...currentTheme.shadows.base,
    },
    continueButtonText: {
      color: currentTheme.colors.surface,
      fontSize: currentTheme.typography.fontSizes.lg,
      fontWeight: currentTheme.typography.fontWeights.bold,
    },
  });

export default PairsGameScreen;
