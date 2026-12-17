import { renderHook, waitFor, act } from '@testing-library/react-native';
import { Alert } from 'react-native';
import { useSettingsForm } from '../useSettingsForm';

jest.mock('../../services/DatabaseService', () => ({
  __esModule: true,
  getLanguages: jest.fn(),
  getDifficulties: jest.fn(),
}));

jest.mock('../../services/UserService', () => ({
  __esModule: true,
  DEFAULT_USERNAME: 'default_user',
  getMostRecentUser: jest.fn(),
  getUserSettings: jest.fn(),
  setUserSetting: jest.fn(),
  updateUserLogin: jest.fn(),
  resetAppCompletely: jest.fn(),
}));

jest.mock('../../services/SecureStorageService', () => ({
  __esModule: true,
  SecureStorageService: {
    getApiKey: jest.fn(),
    setApiKey: jest.fn(),
    clearApiKey: jest.fn(),
  },
}));

jest.mock('../../services/ModelService', () => ({
  __esModule: true,
  ModelService: {
    fetchAvailableModels: jest.fn(),
  },
}));

// `setTheme` needs to be a stable jest.fn() reference across renders so it
// can be asserted on; jest's module factory hoisting allows referencing a
// variable prefixed with "mock" here.
const mockSetTheme = jest.fn().mockResolvedValue(undefined);
jest.mock('../../contexts/ThemeContext', () => ({
  __esModule: true,
  useTheme: () => ({
    theme: {},
    themeVariant: 'frost',
    setTheme: mockSetTheme,
  }),
}));

const {
  getLanguages: mockGetLanguages,
  getDifficulties: mockGetDifficulties,
} = jest.requireMock('../../services/DatabaseService');
const {
  getMostRecentUser: mockGetMostRecentUser,
  getUserSettings: mockGetUserSettings,
  setUserSetting: mockSetUserSetting,
  updateUserLogin: mockUpdateUserLogin,
  resetAppCompletely: mockResetAppCompletely,
} = jest.requireMock('../../services/UserService');
const { SecureStorageService: mockSecureStorageService } = jest.requireMock(
  '../../services/SecureStorageService'
);
const { ModelService: mockModelService } = jest.requireMock(
  '../../services/ModelService'
);

describe('useSettingsForm', () => {
  beforeEach(() => {
    mockGetLanguages.mockResolvedValue([]);
    mockGetDifficulties.mockResolvedValue([]);
    mockGetMostRecentUser.mockResolvedValue('testuser');
    mockGetUserSettings.mockResolvedValue({});
    mockSetUserSetting.mockResolvedValue(undefined);
    mockUpdateUserLogin.mockResolvedValue(undefined);
    mockResetAppCompletely.mockResolvedValue(undefined);
    mockSecureStorageService.getApiKey.mockResolvedValue(null);
    mockSecureStorageService.setApiKey.mockResolvedValue(undefined);
    mockSecureStorageService.clearApiKey.mockResolvedValue(undefined);
    mockModelService.fetchAvailableModels.mockResolvedValue([]);
    mockSetTheme.mockClear();
  });

  it('loads languages, difficulties, and user settings on mount', async () => {
    mockGetLanguages.mockResolvedValue([
      { language_id: 1, language: 'Spanish' },
    ]);
    mockGetDifficulties.mockResolvedValue([
      { difficulty_id: 1, difficulty_level: 'Advanced' },
    ]);
    mockGetUserSettings.mockResolvedValue({
      language: 'Spanish',
      difficulty: 'Advanced',
      // Populated by UserService's internal keychain migration/lookup --
      // see the "persists the API key" test below for how a *save* is
      // routed through SecureStorageService rather than written here.
      api_key: 'sk-secure-value',
      server_url: '',
      server_model: '',
      enable_local_models: 'true',
      prefer_local_models: 'false',
      preferred_voices: JSON.stringify({ French: 'fr-voice-1' }),
    });

    const { result } = renderHook(() => useSettingsForm());

    await waitFor(() =>
      expect(result.current.formData.language).toBe('Spanish')
    );

    expect(result.current.formData.difficulty).toBe('Advanced');
    expect(result.current.formData.apiKey).toBe('sk-secure-value');
    expect(result.current.formData.enableLocalModels).toBe(true);
    expect(result.current.formData.preferLocalModels).toBe(false);
    expect(result.current.formData.preferredVoices).toEqual({
      French: 'fr-voice-1',
    });
    expect(result.current.languages.map(l => l.value)).toEqual(
      expect.arrayContaining(['Spanish', 'English'])
    );
    expect(result.current.difficulties.map(d => d.value)).toEqual(
      expect.arrayContaining(['Advanced'])
    );
    expect(mockGetLanguages).toHaveBeenCalled();
    expect(mockGetDifficulties).toHaveBeenCalled();
    expect(mockGetMostRecentUser).toHaveBeenCalled();
    expect(mockGetUserSettings).toHaveBeenCalledWith('testuser');
  });

  it('persists the API key through SecureStorageService, never as a plaintext setting', async () => {
    const { result } = renderHook(() => useSettingsForm());

    await waitFor(() =>
      expect(result.current.languages.length).toBeGreaterThan(0)
    );

    act(() => {
      result.current.updateFormData('apiKey', 'sk-new-secret');
    });

    await waitFor(
      () =>
        expect(mockSecureStorageService.setApiKey).toHaveBeenCalledWith(
          'sk-new-secret'
        ),
      { timeout: 3000 }
    );

    const plaintextApiKeyWrites = mockSetUserSetting.mock.calls.filter(
      (call: unknown[]) => call[1] === 'api_key'
    );
    expect(plaintextApiKeyWrites).toHaveLength(0);
  });

  it('immediately persists a non-text setting change (e.g. difficulty) via setUserSetting', async () => {
    const { result } = renderHook(() => useSettingsForm());

    await waitFor(() =>
      expect(result.current.languages.length).toBeGreaterThan(0)
    );

    act(() => {
      result.current.updateFormData('difficulty', 'Advanced');
    });

    await waitFor(() =>
      expect(mockSetUserSetting).toHaveBeenCalledWith(
        'testuser',
        'difficulty',
        'Advanced'
      )
    );
  });

  it('shows an alert and keeps the form usable when auto-save fails', async () => {
    const alertSpy = jest.spyOn(Alert, 'alert').mockImplementation(() => {});
    mockSetUserSetting.mockRejectedValueOnce(new Error('db write failed'));

    const { result } = renderHook(() => useSettingsForm());

    await waitFor(() =>
      expect(result.current.languages.length).toBeGreaterThan(0)
    );

    act(() => {
      result.current.updateFormData('difficulty', 'Advanced');
    });

    await waitFor(() =>
      expect(alertSpy).toHaveBeenCalledWith(
        'Error',
        'Failed to save settings automatically. Please try again.'
      )
    );

    // The hook should not crash, and the in-memory form state should still
    // reflect the user's edit even though persistence failed.
    expect(result.current.formData.difficulty).toBe('Advanced');

    alertSpy.mockRestore();
  });
});
