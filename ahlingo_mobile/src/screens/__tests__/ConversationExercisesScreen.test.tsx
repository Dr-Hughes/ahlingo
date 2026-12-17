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
import { createExercise } from '../../test-utils/factories';
import ConversationExercisesScreen from '../ConversationExercisesScreen';

jest.mock('../../services/ExerciseFacadeService', () => ({
  __esModule: true,
  getRandomConversationExerciseForTopic: jest.fn(),
  getConversationExerciseData: jest.fn(),
  recordExerciseAttemptForCurrentUser: jest.fn(),
}));

jest.mock('../../services/ConversationExerciseService', () => ({
  __esModule: true,
  getConversationSummary: jest.fn(),
  getRandomConversationSummaries: jest.fn(),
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
  getRandomConversationExerciseForTopic,
  getConversationExerciseData,
  recordExerciseAttemptForCurrentUser,
} = jest.requireMock('../../services/ExerciseFacadeService');
const {
  getConversationSummary,
  getRandomConversationSummaries,
} = jest.requireMock('../../services/ConversationExerciseService');
const { getUserContext } = jest.requireMock('../../services/UserService');

describe('ConversationExercisesScreen', () => {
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

    getRandomConversationExerciseForTopic.mockReset();
    getRandomConversationExerciseForTopic.mockResolvedValue(
      createExercise({ exercise_type: 'conversation' })
    );

    getConversationExerciseData.mockReset();
    getConversationExerciseData.mockResolvedValue([
      { speaker: 'Alice', message: 'Bonjour', conversation_order: 1 },
      { speaker: 'Bob', message: 'Salut', conversation_order: 2 },
    ]);

    getConversationSummary.mockReset();
    getConversationSummary.mockResolvedValue('This is a greeting');

    getRandomConversationSummaries.mockReset();
    getRandomConversationSummaries.mockResolvedValue([
      'Wrong summary A',
      'Wrong summary B',
    ]);

    recordExerciseAttemptForCurrentUser.mockReset();
    recordExerciseAttemptForCurrentUser.mockResolvedValue(undefined);
  });

  it('shows a loading state then renders the conversation and quiz options', async () => {
    const route = createMockRouteProp({ topicId: 1 });
    const { getByText, findByText } = renderWithProviders(
      <ConversationExercisesScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    expect(getByText('Loading conversation exercise...')).toBeTruthy();

    await findByText('What is this conversation about?');
    expect(getByText('This is a greeting')).toBeTruthy();
    expect(getByText('Wrong summary A')).toBeTruthy();
  });

  it('records a correct attempt and shows success feedback', async () => {
    const route = createMockRouteProp({ topicId: 1 });
    const { findByText, getByText } = renderWithProviders(
      <ConversationExercisesScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    const correctOption = await findByText('This is a greeting');
    fireEvent.press(correctOption);

    await waitFor(() =>
      expect(recordExerciseAttemptForCurrentUser).toHaveBeenCalledWith(1, true)
    );
    expect(getByText(' Correct!')).toBeTruthy();
  });

  it('records an incorrect attempt and shows failure feedback without crashing', async () => {
    const route = createMockRouteProp({ topicId: 1 });
    const { findByText, getByText } = renderWithProviders(
      <ConversationExercisesScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    const wrongOption = await findByText('Wrong summary A');
    fireEvent.press(wrongOption);

    await waitFor(() =>
      expect(recordExerciseAttemptForCurrentUser).toHaveBeenCalledWith(
        1,
        false
      )
    );
    expect(getByText(' Incorrect. Try again!')).toBeTruthy();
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
      <ConversationExercisesScreen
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
      <ConversationExercisesScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    await findByText('What is this conversation about?');
    expect(queryByText('Skip')).toBeNull();
    expect(getByText(' New Exercise')).toBeTruthy();
  });

  it('redirects away when neither topicId nor exerciseInfo is provided', async () => {
    const route = createMockRouteProp({});
    renderWithProviders(
      <ConversationExercisesScreen
        navigation={navigation as any}
        route={route as any}
      />
    );

    await waitFor(() => expect(navigation.goBack).toHaveBeenCalled());
  });
});
