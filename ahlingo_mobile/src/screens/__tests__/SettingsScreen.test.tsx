import React from 'react';
import { Alert } from 'react-native';
import { fireEvent, waitFor } from '@testing-library/react-native';
import { useSelector } from 'react-redux';
import {
  renderWithProviders,
  createMockNavigationProp,
} from '../../test-utils';
import SettingsScreen from '../SettingsScreen';
import { mockTheme } from '../../test-utils/mocks';

jest.mock('../../hooks/useSettingsForm', () => ({
  __esModule: true,
  useSettingsForm: jest.fn(),
}));

jest.mock('../../hooks/useLocalModels', () => ({
  __esModule: true,
  useLocalModels: jest.fn(),
}));

// Shallow stand-ins for the child sections -- these are tested in their own
// component tests. Keeping SettingsScreen's test focused on its own
// rendering/wiring means we don't need to mock every service those
// components transitively depend on (TTSService, LocalLlamaService, etc.).
jest.mock('../../components/settings/BasicSettingsForm', () => {
  const { View, Text } = require('react-native');
  return {
    __esModule: true,
    default: () => (
      <View testID="basic-settings-form">
        <Text>BasicSettingsForm</Text>
      </View>
    ),
  };
});

jest.mock('../../components/settings/LocalModelsSection', () => {
  const { View, Text } = require('react-native');
  return {
    __esModule: true,
    default: () => (
      <View testID="local-models-section">
        <Text>LocalModelsSection</Text>
      </View>
    ),
  };
});

jest.mock('../../components/settings/TTSVoiceSettings', () => {
  const { View, Text } = require('react-native');
  return {
    __esModule: true,
    default: () => (
      <View testID="tts-voice-settings">
        <Text>TTSVoiceSettings</Text>
      </View>
    ),
  };
});

jest.mock('../../services/TTSService', () => ({
  __esModule: true,
  default: { setUserPreferredVoices: jest.fn() },
}));

jest.mock('../../services/DataExportService', () => ({
  __esModule: true,
  exportUserDataAsJson: jest.fn(),
}));

jest.mock('../../services/UserService', () => ({
  __esModule: true,
  DEFAULT_USERNAME: 'default_user',
  getMostRecentUser: jest.fn(),
  getUserSettings: jest.fn(),
}));

jest.mock('../../services/NotificationService', () => ({
  __esModule: true,
  requestNotificationPermission: jest.fn(),
  scheduleDailyReminder: jest.fn(),
  cancelDailyReminder: jest.fn(),
  isDailyReminderScheduled: jest.fn(),
  setReminderEnabledSetting: jest.fn(),
  setReminderTimeSetting: jest.fn(),
  REMINDER_ENABLED_SETTING: 'reminder_enabled',
  REMINDER_TIME_SETTING: 'reminder_time',
  DEFAULT_REMINDER_TIME: '09:00',
}));

jest.mock('../../contexts/ThemeContext', () => ({
  __esModule: true,
  ThemeProvider: ({ children }: any) => children,
  useTheme: () => ({
    theme: mockTheme,
    themeVariant: 'frost',
    setTheme: jest.fn(),
  }),
}));

const { useSettingsForm: mockUseSettingsForm } = jest.requireMock(
  '../../hooks/useSettingsForm'
);
const { useLocalModels: mockUseLocalModels } = jest.requireMock(
  '../../hooks/useLocalModels'
);
const { exportUserDataAsJson: mockExportUserDataAsJson } = jest.requireMock(
  '../../services/DataExportService'
);
const {
  getMostRecentUser: mockGetMostRecentUser,
  getUserSettings: mockGetUserSettings,
} = jest.requireMock('../../services/UserService');
const {
  requestNotificationPermission: mockRequestNotificationPermission,
  scheduleDailyReminder: mockScheduleDailyReminder,
  cancelDailyReminder: mockCancelDailyReminder,
  isDailyReminderScheduled: mockIsDailyReminderScheduled,
  setReminderEnabledSetting: mockSetReminderEnabledSetting,
} = jest.requireMock('../../services/NotificationService');

const defaultFormData = {
  language: 'French',
  difficulty: 'Beginner',
  apiKey: '',
  serverUrl: '',
  serverModel: '',
  username: 'testuser',
  theme: 'frost',
  enableLocalModels: false,
  preferLocalModels: false,
  preferredVoices: {},
};

const buildUseSettingsFormReturn = (overrides = {}) => ({
  formData: defaultFormData,
  languages: [{ label: 'French', value: 'French' }],
  difficulties: [{ label: 'Beginner', value: 'Beginner' }],
  themes: [{ label: 'Frost', value: 'frost' }],
  isResetting: false,
  serverStatus: { status: 'idle' },
  serverModelOptions: [],
  updateFormData: jest.fn(),
  handleReset: jest.fn(),
  loadInitialData: jest.fn(),
  refreshServerModels: jest.fn(),
  ...overrides,
});

const buildUseLocalModelsReturn = (overrides = {}) => ({
  availableLocalModels: [],
  downloadedModels: [],
  downloadProgress: {},
  isLoadingLocalModels: false,
  storageUsage: { totalSize: 0, modelCount: 0 },
  loadLocalModels: jest.fn(),
  downloadModel: jest.fn(),
  deleteModel: jest.fn(),
  ...overrides,
});

describe('SettingsScreen', () => {
  const navigation = createMockNavigationProp();

  beforeEach(() => {
    (useSelector as unknown as jest.Mock).mockImplementation(
      (selector: any) => selector({ settings: { isLoading: false } })
    );

    mockUseSettingsForm.mockReturnValue(buildUseSettingsFormReturn());
    mockUseLocalModels.mockReturnValue(buildUseLocalModelsReturn());

    mockExportUserDataAsJson.mockReset();
    mockGetMostRecentUser.mockReset();
    mockGetMostRecentUser.mockResolvedValue('testuser');
    mockGetUserSettings.mockReset();
    mockGetUserSettings.mockResolvedValue({});
    mockRequestNotificationPermission.mockReset();
    mockRequestNotificationPermission.mockResolvedValue(true);
    mockScheduleDailyReminder.mockReset();
    mockScheduleDailyReminder.mockResolvedValue(undefined);
    mockCancelDailyReminder.mockReset();
    mockCancelDailyReminder.mockResolvedValue(undefined);
    mockIsDailyReminderScheduled.mockReset();
    mockIsDailyReminderScheduled.mockResolvedValue(false);
    mockSetReminderEnabledSetting.mockReset();
    mockSetReminderEnabledSetting.mockResolvedValue(undefined);
  });

  it('renders the main settings sections when data is loaded', async () => {
    const { getByTestId } = renderWithProviders(
      <SettingsScreen navigation={navigation as any} />
    );

    await waitFor(() => expect(mockGetMostRecentUser).toHaveBeenCalled());

    expect(getByTestId('settings-screen')).toBeTruthy();
    expect(getByTestId('basic-settings-form')).toBeTruthy();
    expect(getByTestId('local-models-section')).toBeTruthy();
    expect(getByTestId('tts-voice-settings')).toBeTruthy();
    expect(getByTestId('reminder-zone')).toBeTruthy();
    expect(getByTestId('export-zone')).toBeTruthy();
    expect(getByTestId('danger-zone')).toBeTruthy();
    expect(getByTestId('export-data-button')).toBeTruthy();
    expect(getByTestId('reset-button')).toBeTruthy();
  });

  it('exports user data and shows a success alert', async () => {
    const alertSpy = jest.spyOn(Alert, 'alert').mockImplementation(() => {});
    mockExportUserDataAsJson.mockResolvedValue('/mock/documents/export.json');

    const { getByTestId } = renderWithProviders(
      <SettingsScreen navigation={navigation as any} />
    );

    fireEvent.press(getByTestId('export-data-button'));

    await waitFor(() =>
      expect(mockExportUserDataAsJson).toHaveBeenCalledWith('testuser')
    );
    await waitFor(() =>
      expect(alertSpy).toHaveBeenCalledWith(
        'Export Complete',
        expect.stringContaining('/mock/documents/export.json')
      )
    );

    alertSpy.mockRestore();
  });

  it('shows an error alert when exporting user data fails', async () => {
    const alertSpy = jest.spyOn(Alert, 'alert').mockImplementation(() => {});
    mockExportUserDataAsJson.mockRejectedValue(new Error('disk full'));

    const { getByTestId } = renderWithProviders(
      <SettingsScreen navigation={navigation as any} />
    );

    fireEvent.press(getByTestId('export-data-button'));

    await waitFor(() =>
      expect(alertSpy).toHaveBeenCalledWith(
        'Export Failed',
        expect.any(String)
      )
    );

    alertSpy.mockRestore();
  });

  it('does not reset immediately; only resets after confirming the destructive alert', async () => {
    const handleReset = jest.fn();
    mockUseSettingsForm.mockReturnValue(
      buildUseSettingsFormReturn({ handleReset })
    );

    let capturedButtons: any[] = [];
    const alertSpy = jest
      .spyOn(Alert, 'alert')
      .mockImplementation((_title, _message, buttons) => {
        capturedButtons = buttons || [];
      });

    const { getByTestId } = renderWithProviders(
      <SettingsScreen navigation={navigation as any} />
    );

    fireEvent.press(getByTestId('reset-button'));

    // A single tap must only pop a confirmation -- it must not reset yet.
    expect(alertSpy).toHaveBeenCalledWith(
      'Reset App Completely',
      expect.any(String),
      expect.any(Array)
    );
    expect(handleReset).not.toHaveBeenCalled();

    const confirmButton = capturedButtons.find(
      button => button.text === 'Reset App'
    );
    expect(confirmButton).toBeDefined();
    expect(confirmButton.style).toBe('destructive');

    confirmButton.onPress();

    expect(handleReset).toHaveBeenCalledTimes(1);

    alertSpy.mockRestore();
  });

  it('toggles the daily reminder and schedules it via the notification service', async () => {
    const { getByTestId } = renderWithProviders(
      <SettingsScreen navigation={navigation as any} />
    );

    await waitFor(() => expect(mockGetMostRecentUser).toHaveBeenCalled());

    fireEvent(getByTestId('reminder-toggle'), 'valueChange', true);

    await waitFor(() =>
      expect(mockRequestNotificationPermission).toHaveBeenCalled()
    );
    await waitFor(() =>
      expect(mockScheduleDailyReminder).toHaveBeenCalledWith(9, 0)
    );
    await waitFor(() =>
      expect(mockSetReminderEnabledSetting).toHaveBeenCalledWith(true)
    );
  });
});
