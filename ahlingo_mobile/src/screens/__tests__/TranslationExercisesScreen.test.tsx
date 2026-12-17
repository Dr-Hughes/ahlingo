import React from 'react';
import { Alert } from 'react-native';
import { fireEvent, waitFor } from '@testing-library/react-native';
import { useSelector } from 'react-redux';
import {
  renderWithProviders,
  createMockNavigationProp,
  createMockRouteProp,
} from '../../test-utils';
import { mockTheme } from '../../test-utils/mocks';
import {
  createExercise,
  createTranslationExercise,
} from '../../test-utils/factories';
import TranslationExercisesScreen from '../TranslationExercisesScreen';

jest.mock('../../services/ExerciseFacadeService', () => ({
  __esModule: true,
  getRandomTranslationExerciseForTopic: jest.fn(),
  getTranslationExerciseData: jest.fn(),
  recordExerciseAttemptForCurrentUser: jest.fn(),
}));

jest.mock('../../services/UserService', () => ({
  __esModule: true,
  getUserContext: jest.fn(),
}));

jest.mock('../../services/TTSService', () => ({
  __esModule: true,
  default: {
    speakWithLanguageDetection: jest.fn(),
  },
}));

jest.mock('../../contexts/ThemeContext', () => ({
  ThemeProvider: ({ children }: any) => children,
  useTheme: () => ({
    theme: mockTheme,
    themeVariant: 'frost',
    setTheme: jest.fn(),
  }),
}));

const {
  getRandomTranslationExerciseForTopic,
  getTranslationExerciseData,
  recordExerciseAttemptForCurrentUser,
} = jest.requireMock('../../services/ExerciseFacadeService');
const { getUserContext } = jest.requireMock('../../services/UserService');

describe('TranslationExercisesScreen', () => {
  const navigation = createMockNavigationProp();

  beforeEach(() => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {});

    (useSelector as unknown as jest.Mock).mockImplementation((selector: any) =>
      selector({
        settings: {
          settings: { language: 'French', difficulty: 'Beginner', userId: 1 },
          isLoading: false,
          error: null,
        },
      })
    );

    getUserContext.mockReset();
    getUserContext.mockResolvedValue({
      username: 'testuser',
      userId: 1,
      settings: { language: 'French', difficulty: 'Beginner' },
    });

    getRandomTranslationExerciseForTopic.mockReset();
    getRandomTranslationExerciseForTopic.mockResolvedValue(
      createExercise({ exercise_type: 'translation' })
    );

    getTranslationExerciseData.mockReset();
    getTranslationExerciseData.mockResolvedValue([
      createTranslationExercise({
        language_1_content: 'Good morning',
        language_2_content: 'Bonjour le monde',
      }),
    ]);

    recordExerciseAttemptForCurrentUser.mockReset();
    recordExerciseAttemptForCurrentUser.mockResolvedValue(undefined);
  });

  it('shows a loading state then renders the source sentence and word bank', async () => {
    const route = createMockRouteProp({ topicId: 1 });
    const { getByText, findByText } = renderWithProviders(
      <TranslationExercisesScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    expect(getByText('Loading translation exercise...')).toBeTruthy();

    await findByText('Good morning');
    expect(getByText('Bonjour')).toBeTruthy();
    expect(getByText('monde')).toBeTruthy();
  });

  it('records a correct attempt and shows success feedback when words are chosen in order', async () => {
    const route = createMockRouteProp({ topicId: 1 });
    const { findByText, getByText } = renderWithProviders(
      <TranslationExercisesScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    await findByText('Good morning');
    fireEvent.press(getByText('Bonjour'));
    fireEvent.press(getByText('le'));
    fireEvent.press(getByText('monde'));
    fireEvent.press(getByText('Submit Translation'));

    await waitFor(() =>
      expect(recordExerciseAttemptForCurrentUser).toHaveBeenCalledWith(1, true)
    );
    expect(getByText(' Correct!')).toBeTruthy();
  });

  it('records an incorrect attempt and shows failure feedback without crashing', async () => {
    const route = createMockRouteProp({ topicId: 1 });
    const { findByText, getByText } = renderWithProviders(
      <TranslationExercisesScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    await findByText('Good morning');
    // Select the same words but out of order -> wrong translation
    fireEvent.press(getByText('monde'));
    fireEvent.press(getByText('le'));
    fireEvent.press(getByText('Bonjour'));
    fireEvent.press(getByText('Submit Translation'));

    await waitFor(() =>
      expect(recordExerciseAttemptForCurrentUser).toHaveBeenCalledWith(
        1,
        false
      )
    );
    expect(getByText(' Incorrect. Try again!')).toBeTruthy();
    expect(getByText('Correct answer: Bonjour le monde')).toBeTruthy();
  });

  it('skipping in shuffle mode bypasses attempt recording and reports "skipped"', async () => {
    const onComplete = jest.fn();
    const route = createMockRouteProp({
      topicId: 1,
      shuffleContext: {
        isShuffleMode: true,
        currentChallenge: 1,
        totalChallenges: 3,
        onComplete,
      },
    });

    const { findByText } = renderWithProviders(
      <TranslationExercisesScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    const skipButton = await findByText('Skip');
    fireEvent.press(skipButton);

    expect(onComplete).toHaveBeenCalledWith('skipped');
    expect(recordExerciseAttemptForCurrentUser).not.toHaveBeenCalled();
  });

  it('hides shuffle-only UI when not in shuffle mode', async () => {
    const route = createMockRouteProp({ topicId: 1 });
    const { findByText, getByText, queryByText } = renderWithProviders(
      <TranslationExercisesScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    await findByText('Good morning');
    expect(queryByText('Skip')).toBeNull();
    expect(getByText(' New Exercise')).toBeTruthy();
  });

  it('redirects away when neither topicId nor exerciseInfo is provided', async () => {
    const route = createMockRouteProp({});
    renderWithProviders(
      <TranslationExercisesScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    await waitFor(() => expect(navigation.goBack).toHaveBeenCalled());
  });
});
