import React from 'react';
import { fireEvent } from '@testing-library/react-native';
import {
  renderSimple,
  createMockFunction,
} from '../../test-utils/simple-render';
import { ShuffleResult } from '../../types';

// Mock the theme hook
jest.mock('../../contexts/ThemeContext', () => ({
  useTheme: () => ({
    theme: {
      colors: {
        background: '#FFFFFF',
        surface: '#F5F5F5',
        text: '#000000',
        textSecondary: '#666666',
        primary: '#007AFF',
        success: '#34C759',
        error: '#FF3B30',
        warning: '#FF9500',
      },
      spacing: {
        xs: 4,
        sm: 8,
        base: 12,
        md: 16,
        lg: 24,
        xl: 32,
        '2xl': 48,
        '3xl': 64,
      },
      borderRadius: {
        base: 8,
        lg: 12,
      },
      typography: {
        fontSizes: {
          sm: 12,
          base: 16,
          lg: 20,
          xl: 24,
          '2xl': 28,
          '3xl': 32,
        },
        fontWeights: {
          medium: '500',
          semibold: '600',
          bold: '700',
        },
      },
      shadows: { base: {} },
    },
  }),
}));

// Navigation and BackHandler are mocked globally in setup.ts

import ExerciseShuffleSummaryScreen from '../ExerciseShuffleSummaryScreen';

describe('ExerciseShuffleSummaryScreen', () => {
  const mockNavigation = {
    navigate: createMockFunction(),
    goBack: createMockFunction(),
  };

  const createMockRoute = (
    results: ShuffleResult[],
    exercises: any[] = []
  ) => ({
    params: {
      results,
      exercises,
    },
    name: 'ExerciseShuffleSummary',
    key: 'summary',
  });

  beforeEach(() => {
    mockNavigation.navigate.mockClear();
    mockNavigation.goBack.mockClear();
  });

  it('renders with perfect score', () => {
    const route = createMockRoute([
      'correct',
      'correct',
      'correct',
      'correct',
      'correct',
    ]);
    const { getByText } = renderSimple(
      <ExerciseShuffleSummaryScreen
        navigation={mockNavigation as any}
        route={route as any}
      />
    );

    expect(getByText('5')).toBeTruthy(); // Correct count
    expect(getByText('Correct')).toBeTruthy();
    expect(getByText('Incorrect')).toBeTruthy();
    expect(getByText('Skipped')).toBeTruthy();
    expect(getByText('100%')).toBeTruthy();
    expect(getByText('Excellent work! 🌟')).toBeTruthy();
  });

  it('renders with partial score', () => {
    const route = createMockRoute([
      'correct',
      'incorrect',
      'correct',
      'incorrect',
      'correct',
    ]);
    const { getByText } = renderSimple(
      <ExerciseShuffleSummaryScreen
        navigation={mockNavigation as any}
        route={route as any}
      />
    );

    expect(getByText('3')).toBeTruthy(); // Correct count
    expect(getByText('2')).toBeTruthy(); // Incorrect count
    expect(getByText('60%')).toBeTruthy();
    expect(getByText('Great progress! 👏')).toBeTruthy();
  });

  it('renders with low score', () => {
    const route = createMockRoute([
      'correct',
      'incorrect',
      'incorrect',
      'incorrect',
      'incorrect',
    ]);
    const { getByText } = renderSimple(
      <ExerciseShuffleSummaryScreen
        navigation={mockNavigation as any}
        route={route as any}
      />
    );

    expect(getByText('1')).toBeTruthy(); // Correct count
    expect(getByText('20%')).toBeTruthy();
    expect(getByText('Keep practicing! 📚')).toBeTruthy();
  });

  it('renders with zero score', () => {
    const route = createMockRoute([
      'incorrect',
      'incorrect',
      'incorrect',
      'incorrect',
      'incorrect',
    ]);
    const { getByText } = renderSimple(
      <ExerciseShuffleSummaryScreen
        navigation={mockNavigation as any}
        route={route as any}
      />
    );

    expect(getByText('5')).toBeTruthy(); // Incorrect count
    expect(getByText('0%')).toBeTruthy();
    expect(getByText('Keep practicing! 📚')).toBeTruthy();
  });

  it('handles empty results array', () => {
    const route = createMockRoute([]);
    const { getByText, getAllByText } = renderSimple(
      <ExerciseShuffleSummaryScreen
        navigation={mockNavigation as any}
        route={route as any}
      />
    );

    // Correct, incorrect and skipped counts should all be 0
    const zeros = getAllByText('0');
    expect(zeros.length).toBe(3);
    expect(getByText('0%')).toBeTruthy();
  });

  it('distinguishes skipped exercises from wrong answers', () => {
    const route = createMockRoute(['correct', 'skipped', 'incorrect']);
    const { getByText, getAllByText } = renderSimple(
      <ExerciseShuffleSummaryScreen
        navigation={mockNavigation as any}
        route={route as any}
      />
    );

    expect(getByText('Skipped')).toBeTruthy();
    expect(getByText('Correct')).toBeTruthy();
    expect(getByText('Incorrect')).toBeTruthy();
    // One correct, one incorrect, one skipped - each count is 1
    expect(getAllByText('1').length).toBe(3);
  });

  it('shows different encouragement messages based on score', () => {
    // Test 80% score
    const highRoute = createMockRoute([
      'correct',
      'correct',
      'correct',
      'correct',
      'incorrect',
    ]);
    const { getByText: getHighText } = renderSimple(
      <ExerciseShuffleSummaryScreen
        navigation={mockNavigation as any}
        route={highRoute as any}
      />
    );
    expect(getHighText('Excellent work! 🌟')).toBeTruthy();

    // Test 60% score
    const mediumRoute = createMockRoute([
      'correct',
      'correct',
      'correct',
      'incorrect',
      'incorrect',
    ]);
    const { getByText: getMediumText } = renderSimple(
      <ExerciseShuffleSummaryScreen
        navigation={mockNavigation as any}
        route={mediumRoute as any}
      />
    );
    expect(getMediumText('Great progress! 👏')).toBeTruthy();

    // Test 40% score
    const lowMediumRoute = createMockRoute([
      'correct',
      'correct',
      'incorrect',
      'incorrect',
      'incorrect',
    ]);
    const { getByText: getLowMediumText } = renderSimple(
      <ExerciseShuffleSummaryScreen
        navigation={mockNavigation as any}
        route={lowMediumRoute as any}
      />
    );
    expect(getLowMediumText('Good effort! 💪')).toBeTruthy();
  });

  it('handles single exercise result', () => {
    const route = createMockRoute(['correct']);
    const { getByText } = renderSimple(
      <ExerciseShuffleSummaryScreen
        navigation={mockNavigation as any}
        route={route as any}
      />
    );

    expect(getByText('1')).toBeTruthy(); // Correct count
    expect(getByText('100%')).toBeTruthy();
  });

  it('renders back to main menu button', () => {
    const route = createMockRoute(['correct', 'incorrect', 'correct']);
    const { getByText } = renderSimple(
      <ExerciseShuffleSummaryScreen
        navigation={mockNavigation as any}
        route={route as any}
      />
    );

    expect(getByText('Back to Main Menu')).toBeTruthy();
  });

  it('navigates to main menu when back button is pressed', () => {
    const route = createMockRoute(['correct', 'incorrect', 'correct']);
    const { getByText } = renderSimple(
      <ExerciseShuffleSummaryScreen
        navigation={mockNavigation as any}
        route={route as any}
      />
    );

    const backButton = getByText('Back to Main Menu');
    fireEvent.press(backButton);
    expect(mockNavigation.navigate).toHaveBeenCalledWith('MainMenu');
  });
});
