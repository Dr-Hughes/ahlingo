import React, { useEffect, useRef } from 'react';
import { View, Animated, StyleSheet, Text } from 'react-native';
import { useTheme } from '../contexts/ThemeContext';

interface ShuffleProgressBarProps {
  current: number;
  total: number;
  testID?: string;
}

/**
 * Slim horizontal progress bar showing shuffle progress (e.g. "Challenge
 * 2/5"). Follows the same visual language as ProgressRing - theme colors,
 * an animated fill, and a test-environment animation bypass so snapshot/
 * render tests don't hang waiting on the animation.
 */
const ShuffleProgressBar: React.FC<ShuffleProgressBarProps> = ({
  current,
  total,
  testID,
}) => {
  const { theme } = useTheme();
  const animatedValue = useRef(new Animated.Value(0)).current;
  const skipAnimation =
    typeof process !== 'undefined' &&
    typeof process.env !== 'undefined' &&
    process.env.JEST_WORKER_ID !== undefined;

  const percentage = total > 0 ? Math.min(100, (current / total) * 100) : 0;

  useEffect(() => {
    if (skipAnimation) {
      animatedValue.setValue(percentage);
      return;
    }

    const animation = Animated.timing(animatedValue, {
      toValue: percentage,
      duration: 400,
      useNativeDriver: false,
    });

    animation.start();
    return () => animation.stop();
  }, [percentage, animatedValue, skipAnimation]);

  const widthInterpolated = animatedValue.interpolate({
    inputRange: [0, 100],
    outputRange: ['0%', '100%'],
    extrapolate: 'clamp',
  });

  const styles = createStyles(theme);

  return (
    <View style={styles.container} testID={testID}>
      <View style={styles.track}>
        <Animated.View style={[styles.fill, { width: widthInterpolated }]} />
      </View>
      <Text style={styles.label}>
        Challenge {current}/{total}
      </Text>
    </View>
  );
};

const createStyles = (currentTheme: ReturnType<typeof useTheme>['theme']) =>
  StyleSheet.create({
    container: {
      width: '100%',
    },
    track: {
      width: '100%',
      height: 8,
      borderRadius: currentTheme.borderRadius.full,
      backgroundColor: currentTheme.colors.border,
      overflow: 'hidden',
    },
    fill: {
      height: '100%',
      borderRadius: currentTheme.borderRadius.full,
      backgroundColor: currentTheme.colors.primary,
    },
    label: {
      marginTop: currentTheme.spacing.xs,
      fontSize: currentTheme.typography.fontSizes.sm,
      fontWeight: currentTheme.typography.fontWeights.semibold,
      color: currentTheme.colors.textSecondary,
      textAlign: 'center',
    },
  });

export default ShuffleProgressBar;
