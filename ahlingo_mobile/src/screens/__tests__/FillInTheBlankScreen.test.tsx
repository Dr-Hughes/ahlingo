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
  createFillInBlankExercise,
} from '../../test-utils/factories';
import FillInTheBlankScreen from '../FillInTheBlankScreen';

jest.mock('../../services/ExerciseFacadeService', () => ({
  __esModule: true,
  getRandomFillInBlankExerciseForTopic: jest.fn(),
  getFillInBlankExerciseData: jest.fn(),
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
  getRandomFillInBlankExerciseForTopic,
  getFillInBlankExerciseData,
  recordExerciseAttemptForCurrentUser,
} = jest.requireMock('../../services/ExerciseFacadeService');
const { getUserContext } = jest.requireMock('../../services/UserService');

describe('FillInTheBlankScreen', () => {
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

    getRandomFillInBlankExerciseForTopic.mockReset();
    getRandomFillInBlankExerciseForTopic.mockResolvedValue(
      createExercise({ exercise_type: 'fill_in_blank' })
    );

    getFillInBlankExerciseData.mockReset();
    getFillInBlankExerciseData.mockResolvedValue([
      createFillInBlankExercise({
        sentence: "Bonjour, je _ Jacques.",
        correct_answer: "m'appelle",
        incorrect_1: 'suis',
        incorrect_2: 'ai',
        translation: 'Hello, my name is Jacques.',
      }),
    ]);

    recordExerciseAttemptForCurrentUser.mockReset();
    recordExerciseAttemptForCurrentUser.mockResolvedValue(undefined);
  });

  it('shows a loading state then renders the sentence and word choices', async () => {
    const route = createMockRouteProp({ topicId: 1 });
    const { getByText, findByText } = renderWithProviders(
      <FillInTheBlankScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    expect(getByText('Loading fill-in-the-blank exercise...')).toBeTruthy();

    await findByText('Bonjour, je _ Jacques.');
    expect(getByText("m'appelle")).toBeTruthy();
    expect(getByText('suis')).toBeTruthy();
  });

  it('records a correct attempt and shows success feedback with translation', async () => {
    const route = createMockRouteProp({ topicId: 1 });
    const { findByText, getByText } = renderWithProviders(
      <FillInTheBlankScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    const correctWord = await findByText("m'appelle");
    fireEvent.press(correctWord);
    fireEvent.press(getByText('Submit Answer'));

    await waitFor(() =>
      expect(recordExerciseAttemptForCurrentUser).toHaveBeenCalledWith(1, true)
    );
    expect(getByText(' Correct!')).toBeTruthy();
    expect(getByText('Hello, my name is Jacques.')).toBeTruthy();
  });

  it('records an incorrect attempt and shows failure feedback without crashing', async () => {
    const route = createMockRouteProp({ topicId: 1 });
    const { findByText, getByText } = renderWithProviders(
      <FillInTheBlankScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    const wrongWord = await findByText('suis');
    fireEvent.press(wrongWord);
    fireEvent.press(getByText('Submit Answer'));

    await waitFor(() =>
      expect(recordExerciseAttemptForCurrentUser).toHaveBeenCalledWith(
        1,
        false
      )
    );
    expect(getByText(' Incorrect. Try again!')).toBeTruthy();
    expect(getByText("Correct answer: m'appelle")).toBeTruthy();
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
      <FillInTheBlankScreen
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
      <FillInTheBlankScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    await findByText('Bonjour, je _ Jacques.');
    expect(queryByText('Skip')).toBeNull();
    expect(getByText(' New Exercise')).toBeTruthy();
  });

  it('redirects away when neither topicId nor exerciseInfo is provided', async () => {
    const route = createMockRouteProp({});
    renderWithProviders(
      <FillInTheBlankScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    await waitFor(() => expect(navigation.goBack).toHaveBeenCalled());
  });
});
