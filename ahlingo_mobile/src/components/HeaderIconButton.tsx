import React from 'react';
import { TouchableOpacity, StyleSheet } from 'react-native';
import Icon from 'react-native-vector-icons/MaterialIcons';
import { useTheme } from '../contexts/ThemeContext';

interface HeaderIconButtonProps {
  onPress: () => void;
  icon: string;
  accessibilityLabel: string;
  testID?: string;
}

const HeaderIconButton: React.FC<HeaderIconButtonProps> = ({
  onPress,
  icon,
  accessibilityLabel,
  testID,
}) => {
  const { theme } = useTheme();
  const styles = createStyles(theme);
  return (
    <TouchableOpacity
      style={styles.button}
      onPress={onPress}
      testID={testID}
      hitSlop={{ top: 12, right: 12, bottom: 12, left: 12 }}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel}
    >
      <Icon name={icon} size={24} color={theme.colors.background} />
    </TouchableOpacity>
  );
};

const createStyles = (currentTheme: ReturnType<typeof useTheme>['theme']) =>
  StyleSheet.create({
    button: {
      justifyContent: 'center',
      alignItems: 'center',
      borderRadius: currentTheme.spacing.xl,
      backgroundColor: 'rgba(0, 0, 0, 0.1)',
      paddingHorizontal: currentTheme.spacing.lg,
      paddingVertical: currentTheme.spacing.md,
    },
  });

export default HeaderIconButton;
