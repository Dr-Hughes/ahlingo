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
  createPairExercise,
} from '../../test-utils/factories';
import PairsGameScreen from '../PairsGameScreen';

jest.mock('../../services/ExerciseFacadeService', () => ({
  __esModule: true,
  getRandomExerciseForTopic: jest.fn(),
  getPairExercises: jest.fn(),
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
    speakEnglish: jest.fn(),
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
  getRandomExerciseForTopic,
  getPairExercises,
  recordExerciseAttemptForCurrentUser,
} = jest.requireMock('../../services/ExerciseFacadeService');
const { getUserContext } = jest.requireMock('../../services/UserService');

describe('PairsGameScreen', () => {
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

    getRandomExerciseForTopic.mockReset();
    getRandomExerciseForTopic.mockResolvedValue(
      createExercise({ exercise_type: 'pairs' })
    );

    getPairExercises.mockReset();
    getPairExercises.mockResolvedValue([
      createPairExercise({
        language_1_content: 'Hello',
        language_2_content: 'Bonjour',
      }),
    ]);

    recordExerciseAttemptForCurrentUser.mockReset();
    recordExerciseAttemptForCurrentUser.mockResolvedValue(undefined);
  });

  it('shows a loading state then renders the pair buttons', async () => {
    const route = createMockRouteProp({ topicId: 1 });
    const { getByText, findByLabelText } = renderWithProviders(
      <PairsGameScreen navigation={navigation as any} route={route as any} />
    );

    expect(getByText('Loading game...')).toBeTruthy();

    await findByLabelText('Pair button: Hello');
    expect(getByText('Correct: 0')).toBeTruthy();
  });

  it('records a successful attempt and shows a completion message once all pairs match', async () => {
    const route = createMockRouteProp({ topicId: 1 });
    const { findByLabelText, getByText } = renderWithProviders(
      <PairsGameScreen navigation={navigation as any} route={route as any} />
    );

    fireEvent.press(await findByLabelText('Pair button: Hello'));
    fireEvent.press(await findByLabelText('Pair button: Bonjour'));

    await waitFor(() =>
      expect(recordExerciseAttemptForCurrentUser).toHaveBeenCalledWith(1, true)
    );
    expect(getByText('🎉 Perfect!')).toBeTruthy();
  });

  it('tracks an incorrect match without crashing or recording an attempt yet', async () => {
    getPairExercises.mockResolvedValue([
      createPairExercise({
        language_1_content: 'Hello',
        language_2_content: 'Bonjour',
      }),
      createPairExercise({
        language_1_content: 'Thanks',
        language_2_content: 'Merci',
      }),
    ]);

    const route = createMockRouteProp({ topicId: 1 });
    const { findByLabelText, getByText, unmount } = renderWithProviders(
      <PairsGameScreen navigation={navigation as any} route={route as any} />
    );

    fireEvent.press(await findByLabelText('Pair button: Hello'));
    fireEvent.press(await findByLabelText('Pair button: Merci'));

    await waitFor(() => expect(getByText('Incorrect: 1')).toBeTruthy());
    expect(recordExerciseAttemptForCurrentUser).not.toHaveBeenCalled();

    // Unmount before the 1s mismatch-reset timeout fires so it doesn't try
    // to update state after the test (and this component) have finished.
    unmount();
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
      <PairsGameScreen navigation={navigation as any} route={route as any} />
    );

    const skipButton = await findByText('Skip');
    fireEvent.press(skipButton);

    expect(onComplete).toHaveBeenCalledWith('skipped');
    expect(recordExerciseAttemptForCurrentUser).not.toHaveBeenCalled();
  });

  it('hides shuffle-only UI when not in shuffle mode', async () => {
    const route = createMockRouteProp({ topicId: 1 });
    const { findByLabelText, getByText, queryByText } = renderWithProviders(
      <PairsGameScreen navigation={navigation as any} route={route as any} />
    );

    await findByLabelText('Pair button: Hello');
    expect(queryByText('Skip')).toBeNull();
    expect(getByText(' New Exercise')).toBeTruthy();
  });

  it('redirects away when neither topicId nor exerciseInfo is provided', async () => {
    const route = createMockRouteProp({});
    renderWithProviders(
      <PairsGameScreen navigation={navigation as any} route={route as any} />
    );

    await waitFor(() => expect(navigation.goBack).toHaveBeenCalled());
  });
});
