import React, { useEffect, useMemo, useState } from 'react';
import {
  View,
  ScrollView,
  StyleSheet,
  Text,
  ActivityIndicator,
  Alert,
  TouchableOpacity,
  Switch,
} from 'react-native';
import Icon from 'react-native-vector-icons/MaterialIcons';
import { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useSelector } from 'react-redux';
import { RootStackParamList } from '../types';
import { RootState } from '../store';
import { useTheme } from '../contexts/ThemeContext';
import { useSettingsForm } from '../hooks/useSettingsForm';
import { useLocalModels } from '../hooks/useLocalModels';
import BasicSettingsForm from '../components/settings/BasicSettingsForm';
import LocalModelsSection from '../components/settings/LocalModelsSection';
import TTSVoiceSettings from '../components/settings/TTSVoiceSettings';
import TTSService from '../services/TTSService';
import { exportUserDataAsJson } from '../services/DataExportService';
import {
  DEFAULT_USERNAME,
  getMostRecentUser,
  getUserSettings,
} from '../services/UserService';
import {
  requestNotificationPermission,
  scheduleDailyReminder,
  cancelDailyReminder,
  isDailyReminderScheduled,
  setReminderEnabledSetting,
  setReminderTimeSetting,
  REMINDER_ENABLED_SETTING,
  REMINDER_TIME_SETTING,
  DEFAULT_REMINDER_TIME,
} from '../services/NotificationService';

type SettingsScreenNavigationProp = NativeStackNavigationProp<
  RootStackParamList,
  'Settings'
>;

interface Props {
  navigation: SettingsScreenNavigationProp;
}

const SettingsScreen: React.FC<Props> = ({ navigation }) => {
  const { isLoading } = useSelector((state: RootState) => state.settings);
  const { theme } = useTheme();

  // Use custom hooks for state management
  const {
    formData,
    languages,
    difficulties,
    themes,
    isResetting,
    serverStatus,
    serverModelOptions,
    refreshServerModels,
    updateFormData,
    handleReset,
  } = useSettingsForm(navigation);

  const localModelsHook = useLocalModels(formData.enableLocalModels);

  const [isExporting, setIsExporting] = useState(false);

  // Daily practice reminder notification state
  const [reminderEnabled, setReminderEnabled] = useState(false);
  const [reminderHour, setReminderHour] = useState(9);
  const [reminderMinute, setReminderMinute] = useState(0);
  const [isTogglingReminder, setIsTogglingReminder] = useState(false);

  const formatReminderTime = (hour: number, minute: number): string =>
    `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`;

  // Load the current reminder state (persisted setting + what's actually
  // scheduled) on mount so the toggle/time reflect reality.
  useEffect(() => {
    const loadReminderState = async () => {
      try {
        const username = await getMostRecentUser();
        const settings = await getUserSettings(username);
        const storedTime =
          settings[REMINDER_TIME_SETTING] || DEFAULT_REMINDER_TIME;
        const [storedHour, storedMinute] = storedTime
          .split(':')
          .map(part => parseInt(part, 10));

        if (Number.isFinite(storedHour)) {
          setReminderHour(storedHour);
        }
        if (Number.isFinite(storedMinute)) {
          setReminderMinute(storedMinute);
        }

        const storedEnabled = settings[REMINDER_ENABLED_SETTING] === 'true';
        const actuallyScheduled = await isDailyReminderScheduled();
        setReminderEnabled(storedEnabled && actuallyScheduled);
      } catch (error) {
        console.error('Failed to load daily reminder settings:', error);
      }
    };

    loadReminderState();
  }, []);

  const handleReminderToggle = async (value: boolean) => {
    setIsTogglingReminder(true);
    try {
      if (value) {
        const granted = await requestNotificationPermission();
        if (!granted) {
          Alert.alert(
            'Permission Required',
            'Please enable notifications for AHLingo in your device settings to receive daily practice reminders.'
          );
          return;
        }
        await scheduleDailyReminder(reminderHour, reminderMinute);
      } else {
        await cancelDailyReminder();
      }

      setReminderEnabled(value);
      await setReminderEnabledSetting(value);
    } catch (error) {
      console.error('Failed to update daily reminder:', error);
      Alert.alert(
        'Something Went Wrong',
        'We could not update your practice reminder. Please try again.'
      );
    } finally {
      setIsTogglingReminder(false);
    }
  };

  const updateReminderTime = async (hour: number, minute: number) => {
    setReminderHour(hour);
    setReminderMinute(minute);

    try {
      await setReminderTimeSetting(formatReminderTime(hour, minute));
      if (reminderEnabled) {
        await scheduleDailyReminder(hour, minute);
      }
    } catch (error) {
      console.error('Failed to update daily reminder time:', error);
    }
  };

  const adjustReminderHour = (delta: number) => {
    updateReminderTime((reminderHour + delta + 24) % 24, reminderMinute);
  };

  const adjustReminderMinute = (delta: number) => {
    updateReminderTime(reminderHour, (reminderMinute + delta + 60) % 60);
  };

  const handleExportData = async () => {
    const username = formData.username || DEFAULT_USERNAME;
    setIsExporting(true);
    try {
      const filePath = await exportUserDataAsJson(username);
      Alert.alert(
        'Export Complete',
        `Your data was exported successfully.\n\n${filePath}`
      );
    } catch (error) {
      console.error('Failed to export user data:', error);
      Alert.alert(
        'Export Failed',
        'Something went wrong while exporting your data. Please try again.'
      );
    } finally {
      setIsExporting(false);
    }
  };

  // Initialize TTSService with user's preferred voices
  useEffect(() => {
    if (formData.preferredVoices) {
      TTSService.setUserPreferredVoices(formData.preferredVoices);
    }
  }, [formData.preferredVoices]);

  const selectedLanguages = useMemo(
    () => languages.map(l => l.value),
    [languages]
  );

  const handleVoiceChange = (languageCode: string, voiceId: string) => {
    const newPreferredVoices = { ...formData.preferredVoices };

    if (voiceId === '') {
      // Empty string means auto-select, remove the preference
      delete newPreferredVoices[languageCode];
    } else {
      newPreferredVoices[languageCode] = voiceId;
    }

    updateFormData('preferredVoices', newPreferredVoices);
  };

  const confirmReset = () => {
    Alert.alert(
      'Reset App Completely',
      'Are you sure you want to reset the entire app? This action cannot be undone.\n\nThis will:\n• Delete all user accounts\n• Clear all exercise progress\n• Delete chat history\n• Reset all settings\n• Return to welcome screen\n\nLessons will remain intact.',
      [
        {
          text: 'Cancel',
          style: 'cancel',
        },
        {
          text: 'Reset App',
          style: 'destructive',
          onPress: handleReset,
        },
      ]
    );
  };

  if (isLoading) {
    const loadingStyles = createStyles(theme);
    return (
      <View style={loadingStyles.loadingContainer}>
        <ActivityIndicator size="large" color={theme.colors.primary} />
        <Text style={loadingStyles.loadingText}>Loading settings...</Text>
      </View>
    );
  }

  const styles = createStyles(theme);

  return (
    <View style={styles.container} testID="settings-screen">
      <ScrollView
        style={styles.scrollView}
        showsVerticalScrollIndicator={false}
        testID="settings-scroll"
      >
        <View style={styles.content}>
          <BasicSettingsForm
            formData={formData}
            languages={languages}
            difficulties={difficulties}
            themes={themes}
            onUpdateFormData={updateFormData}
            theme={theme}
            serverStatus={serverStatus}
            serverModelOptions={serverModelOptions}
            onServerModelChange={value => updateFormData('serverModel', value)}
            refreshServerModels={refreshServerModels}
          />

          <LocalModelsSection
            enableLocalModels={formData.enableLocalModels}
            preferLocalModels={formData.preferLocalModels}
            onUpdateFormData={updateFormData}
            {...localModelsHook}
            theme={theme}
          />

          <TTSVoiceSettings
            selectedLanguages={selectedLanguages}
            preferredVoices={formData.preferredVoices}
            onVoiceChange={handleVoiceChange}
          />

          <View style={styles.reminderZone} testID="reminder-zone">
            <Text style={styles.reminderZoneTitle}>
              Daily Practice Reminder
            </Text>
            <Text style={styles.reminderZoneDescription}>
              Get a friendly nudge to come back and practice at the same time
              every day.
            </Text>
            <View style={styles.switchContainer}>
              <Text style={styles.switchLabel}>Daily Practice Reminder</Text>
              {isTogglingReminder ? (
                <ActivityIndicator
                  size="small"
                  color={theme.colors.primary}
                />
              ) : (
                <Switch
                  testID="reminder-toggle"
                  value={reminderEnabled}
                  onValueChange={handleReminderToggle}
                  trackColor={{ false: '#767577', true: '#81b0ff' }}
                  thumbColor={reminderEnabled ? '#f5dd4b' : '#f4f3f4'}
                  accessibilityLabel="Daily practice reminder"
                />
              )}
            </View>

            {reminderEnabled && (
              <View style={styles.timePickerRow} testID="reminder-time-picker">
                <View style={styles.timeStepper}>
                  <TouchableOpacity
                    style={styles.stepperButton}
                    onPress={() => adjustReminderHour(-1)}
                    testID="reminder-hour-down"
                    accessibilityRole="button"
                    accessibilityLabel="Decrease reminder hour"
                  >
                    <Icon name="remove" size={18} color={theme.colors.surface} />
                  </TouchableOpacity>
                  <Text style={styles.timeValue}>
                    {String(reminderHour).padStart(2, '0')}
                  </Text>
                  <TouchableOpacity
                    style={styles.stepperButton}
                    onPress={() => adjustReminderHour(1)}
                    testID="reminder-hour-up"
                    accessibilityRole="button"
                    accessibilityLabel="Increase reminder hour"
                  >
                    <Icon name="add" size={18} color={theme.colors.surface} />
                  </TouchableOpacity>
                </View>
                <Text style={styles.timeSeparator}>:</Text>
                <View style={styles.timeStepper}>
                  <TouchableOpacity
                    style={styles.stepperButton}
                    onPress={() => adjustReminderMinute(-5)}
                    testID="reminder-minute-down"
                    accessibilityRole="button"
                    accessibilityLabel="Decrease reminder minute"
                  >
                    <Icon name="remove" size={18} color={theme.colors.surface} />
                  </TouchableOpacity>
                  <Text style={styles.timeValue}>
                    {String(reminderMinute).padStart(2, '0')}
                  </Text>
                  <TouchableOpacity
                    style={styles.stepperButton}
                    onPress={() => adjustReminderMinute(5)}
                    testID="reminder-minute-up"
                    accessibilityRole="button"
                    accessibilityLabel="Increase reminder minute"
                  >
                    <Icon name="add" size={18} color={theme.colors.surface} />
                  </TouchableOpacity>
                </View>
              </View>
            )}
          </View>

          <View style={styles.exportZone} testID="export-zone">
            <Text style={styles.exportZoneTitle}>Export My Data</Text>
            <Text style={styles.exportZoneDescription}>
              Download a copy of your progress, stats, settings, and chat
              history as a JSON file. Do this before uninstalling the app, as
              this data cannot be recovered afterwards.
            </Text>
            <TouchableOpacity
              style={[styles.exportButton, isExporting && styles.disabledButton]}
              onPress={handleExportData}
              disabled={isExporting}
              testID="export-data-button"
              accessibilityRole="button"
            >
              {isExporting ? (
                <ActivityIndicator size="small" color={theme.colors.surface} />
              ) : (
                <Text style={styles.exportButtonText}>Export My Data</Text>
              )}
            </TouchableOpacity>
          </View>

          <View style={styles.dangerZone} testID="danger-zone">
            <Text style={styles.dangerZoneTitle}>Danger Zone</Text>
            <Text style={styles.dangerZoneDescription}>
              Reset the entire app and return to the welcome screen. This will
              delete all user accounts, progress, and settings.
            </Text>
            <TouchableOpacity
              style={[styles.resetButton, isResetting && styles.disabledButton]}
              onPress={confirmReset}
              disabled={isResetting}
              testID="reset-button"
              accessibilityRole="button"
              accessibilityHint="Permanently deletes all your data"
            >
              {isResetting ? (
                <ActivityIndicator size="small" color={theme.colors.surface} />
              ) : (
                <Text style={styles.resetButtonText}>Reset App Completely</Text>
              )}
            </TouchableOpacity>
          </View>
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
    scrollView: {
      flex: 1,
    },
    content: {
      padding: currentTheme.spacing.lg,
    },
    reminderZone: {
      marginTop: currentTheme.spacing['3xl'],
      padding: currentTheme.spacing.lg,
      borderRadius: currentTheme.borderRadius.base,
      borderWidth: 1,
      borderColor: currentTheme.colors.info,
      backgroundColor: currentTheme.colors.surface,
    },
    reminderZoneTitle: {
      fontSize: currentTheme.typography.fontSizes.xl,
      fontWeight: currentTheme.typography.fontWeights.bold,
      color: currentTheme.colors.text,
      marginBottom: currentTheme.spacing.base,
    },
    reminderZoneDescription: {
      fontSize: currentTheme.typography.fontSizes.base,
      color: currentTheme.colors.textSecondary,
      marginBottom: currentTheme.spacing.lg,
      lineHeight: 20,
    },
    switchContainer: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
    },
    switchLabel: {
      fontSize: currentTheme.typography.fontSizes.base,
      color: currentTheme.colors.text,
    },
    timePickerRow: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'center',
      marginTop: currentTheme.spacing.lg,
    },
    timeStepper: {
      flexDirection: 'row',
      alignItems: 'center',
    },
    stepperButton: {
      width: 36,
      height: 36,
      borderRadius: currentTheme.borderRadius.base,
      backgroundColor: currentTheme.colors.primary,
      alignItems: 'center',
      justifyContent: 'center',
    },
    stepperButtonText: {
      fontSize: currentTheme.typography.fontSizes.lg,
      fontWeight: currentTheme.typography.fontWeights.bold,
      color: currentTheme.colors.surface,
    },
    timeValue: {
      minWidth: 36,
      textAlign: 'center',
      fontSize: currentTheme.typography.fontSizes.xl,
      fontWeight: currentTheme.typography.fontWeights.bold,
      color: currentTheme.colors.text,
      marginHorizontal: currentTheme.spacing.base,
    },
    timeSeparator: {
      fontSize: currentTheme.typography.fontSizes.xl,
      fontWeight: currentTheme.typography.fontWeights.bold,
      color: currentTheme.colors.text,
      marginHorizontal: currentTheme.spacing.sm,
    },
    exportZone: {
      marginTop: currentTheme.spacing['3xl'],
      padding: currentTheme.spacing.lg,
      borderRadius: currentTheme.borderRadius.base,
      borderWidth: 1,
      borderColor: currentTheme.colors.info,
      backgroundColor: currentTheme.colors.surface,
    },
    exportZoneTitle: {
      fontSize: currentTheme.typography.fontSizes.xl,
      fontWeight: currentTheme.typography.fontWeights.bold,
      color: currentTheme.colors.text,
      marginBottom: currentTheme.spacing.base,
    },
    exportZoneDescription: {
      fontSize: currentTheme.typography.fontSizes.base,
      color: currentTheme.colors.textSecondary,
      marginBottom: currentTheme.spacing.lg,
      lineHeight: 20,
    },
    exportButton: {
      backgroundColor: currentTheme.colors.primary,
      borderRadius: currentTheme.borderRadius.base,
      paddingVertical: currentTheme.spacing.lg,
      alignItems: 'center',
      ...currentTheme.shadows.base,
    },
    disabledButton: {
      opacity: 0.6,
    },
    exportButtonText: {
      fontSize: currentTheme.typography.fontSizes.lg,
      fontWeight: currentTheme.typography.fontWeights.bold,
      color: currentTheme.colors.surface,
    },
    dangerZone: {
      marginTop: currentTheme.spacing['3xl'],
      marginBottom: currentTheme.spacing['4xl'],
      padding: currentTheme.spacing.lg,
      borderRadius: currentTheme.borderRadius.base,
      borderWidth: 1,
      borderColor: currentTheme.colors.error,
      backgroundColor: currentTheme.colors.surface,
    },
    dangerZoneTitle: {
      fontSize: currentTheme.typography.fontSizes.xl,
      fontWeight: currentTheme.typography.fontWeights.bold,
      color: currentTheme.colors.error,
      marginBottom: currentTheme.spacing.base,
    },
    dangerZoneDescription: {
      fontSize: currentTheme.typography.fontSizes.base,
      color: currentTheme.colors.textSecondary,
      marginBottom: currentTheme.spacing.lg,
      lineHeight: 20,
    },
    resetButton: {
      backgroundColor: currentTheme.colors.error,
      borderRadius: currentTheme.borderRadius.base,
      paddingVertical: currentTheme.spacing.lg,
      alignItems: 'center',
      ...currentTheme.shadows.base,
    },
    resetButtonText: {
      fontSize: currentTheme.typography.fontSizes.lg,
      fontWeight: currentTheme.typography.fontWeights.bold,
      color: currentTheme.colors.surface,
    },
  });

export default SettingsScreen;
