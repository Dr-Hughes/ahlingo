import { useCallback, useEffect } from 'react';
import { Alert, BackHandler } from 'react-native';
import { useFocusEffect, usePreventRemove } from '@react-navigation/native';
import { ExerciseShuffleContext, ExerciseInfo } from '../types';

/**
 * Navigation shape required by the hooks below. A minimal structural type is
 * used instead of a single shared navigation prop type since each exercise
 * screen has its own `NativeStackNavigationProp<RootStackParamList, '...'>`
 * generic instantiation - all of them are structurally compatible with this.
 */
interface ShuffleExitNavigation {
  navigate: (screen: 'MainMenu') => void;
  goBack: () => void;
}

/**
 * Sets up the "Exit Shuffle?" confirmation shown when the user tries to
 * leave an exercise screen while a shuffle session is in progress - both via
 * the hardware back button (Android) and via React Navigation's own removal
 * prevention (e.g. swipe-back, header back button).
 *
 * Extracted from the identical logic previously duplicated across
 * ConversationExercisesScreen, PairsGameScreen, FillInTheBlankScreen and
 * TranslationExercisesScreen.
 */
export const useShuffleExitGuard = (
  shuffleContext: ExerciseShuffleContext | undefined,
  navigation: ShuffleExitNavigation
): void => {
  // Handle back button press when in shuffle mode
  const handleBackPress = useCallback(() => {
    if (shuffleContext) {
      Alert.alert(
        'Exit Shuffle?',
        'Your progress will be lost if you exit now.',
        [
          { text: 'Cancel', style: 'cancel' },
          {
            text: 'Exit',
            style: 'destructive',
            onPress: () => navigation.navigate('MainMenu'),
          },
        ]
      );
      return true; // Prevent default back action
    }
    return false; // Allow default back action for normal mode
  }, [shuffleContext, navigation]);

  useFocusEffect(
    useCallback(() => {
      if (shuffleContext) {
        const onBackPress = () => handleBackPress();
        const subscription = BackHandler.addEventListener(
          'hardwareBackPress',
          onBackPress
        );
        return () => subscription.remove();
      }
    }, [shuffleContext, handleBackPress])
  );

  // Prevent removal when in shuffle mode and show warning
  usePreventRemove(!!shuffleContext, () => {
    Alert.alert(
      'Exit Shuffle?',
      'Your progress will be lost if you exit now.',
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Exit',
          style: 'destructive',
          onPress: () => navigation.navigate('MainMenu'),
        },
      ]
    );
  });
};

/**
 * Safety check: if neither a topicId nor a specific exerciseInfo was
 * supplied via navigation params, there's nothing to load - alert and go
 * back. Extracted from the identical check previously duplicated across
 * ConversationExercisesScreen, PairsGameScreen, FillInTheBlankScreen and
 * TranslationExercisesScreen.
 */
export const useExerciseParamsGuard = (
  topicId: number | undefined,
  exerciseInfo: ExerciseInfo | undefined,
  navigation: { goBack: () => void }
): void => {
  useEffect(() => {
    if (!topicId && !exerciseInfo) {
      Alert.alert('Error', 'No topic selected. Please select a topic first.');
      navigation.goBack();
      return;
    }
  }, [topicId, exerciseInfo, navigation]);
};
