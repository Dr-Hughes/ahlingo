// Note: Jest matchers are now built into @testing-library/react-native v12.4+

// Mock react-native modules
jest.mock('react-native-sqlite-storage', () => {
  const mockDB = {
    executeSql: jest.fn((_query, _params) =>
      Promise.resolve([{ rows: { length: 0, item: () => ({}) } }])
    ),
    close: jest.fn(() => Promise.resolve()),
  };

  return {
    __esModule: true,
    default: {
      DEBUG: jest.fn(),
      enablePromise: jest.fn(),
      openDatabase: jest.fn(() => mockDB),
    },
  };
});

jest.mock('react-native-fs', () => {
  const existsMock = jest.fn(() => Promise.resolve(true));
  const statMock = jest.fn(() => Promise.resolve({ size: 1024 }));
  const unlinkMock = jest.fn(() => Promise.resolve());
  const copyFileMock = jest.fn(() => Promise.resolve());
  const copyFileAssetsMock = jest.fn(() => Promise.resolve());
  const downloadFileMock = jest.fn(() => ({
    promise: Promise.resolve(),
    jobId: 1,
    statusCode: 200,
    contentLength: 1024,
    bytesWritten: 0,
    headers: {},
  }));

  return {
    DocumentDirectoryPath: '/mock/documents',
    ExternalDirectoryPath: '/mock/external',
    MainBundlePath: '/mock/bundle',
    exists: existsMock,
    copyFile: copyFileMock,
    copyFileAssets: copyFileAssetsMock,
    mkdir: jest.fn(() => Promise.resolve()),
    stat: statMock,
    unlink: unlinkMock,
    downloadFile: downloadFileMock,
  };
});

jest.mock('@react-native-async-storage/async-storage', () => ({
  getItem: jest.fn(() => Promise.resolve(null)),
  setItem: jest.fn(() => Promise.resolve()),
  removeItem: jest.fn(() => Promise.resolve()),
  clear: jest.fn(() => Promise.resolve()),
}));

jest.mock('react-native-vector-icons/MaterialIcons', () => 'MaterialIcons');

// Mock @notifee/react-native (used by NotificationService for daily
// practice reminders) since the real native module isn't available in Jest.
jest.mock('@notifee/react-native', () => ({
  __esModule: true,
  default: {
    requestPermission: jest.fn(() =>
      Promise.resolve({ authorizationStatus: 1 })
    ),
    createChannel: jest.fn(() => Promise.resolve('daily-practice-reminder')),
    createTriggerNotification: jest.fn(() =>
      Promise.resolve('daily-practice-reminder')
    ),
    cancelTriggerNotification: jest.fn(() => Promise.resolve()),
    getTriggerNotificationIds: jest.fn(() => Promise.resolve([])),
  },
  AuthorizationStatus: { NOT_DETERMINED: -1, DENIED: 0, AUTHORIZED: 1, PROVISIONAL: 2 },
  AndroidImportance: { NONE: 0, MIN: 1, LOW: 2, DEFAULT: 3, HIGH: 4 },
  RepeatFrequency: { NONE: -1, HOURLY: 0, DAILY: 1, WEEKLY: 2 },
  TriggerType: { TIMESTAMP: 0, INTERVAL: 1 },
}));

// Mock navigation-related modules for screen tests
jest.mock('@react-navigation/native', () => {
  const actual = jest.requireActual('@react-navigation/native');
  let focusEffectHasRun = false;

  const resetFocusEffect = () => {
    focusEffectHasRun = false;
  };

  (globalThis as any).__resetFocusEffectMock = resetFocusEffect;

  return {
    ...actual,
    useNavigation: () => ({
      navigate: jest.fn(),
      goBack: jest.fn(),
      replace: jest.fn(),
    }),
    useRoute: () => ({
      params: {},
    }),
    useFocusEffect: jest.fn(callback => {
      if (!focusEffectHasRun && typeof callback === 'function') {
        focusEffectHasRun = true;
        const cleanup = callback();
        return cleanup;
      }
      return () => {};
    }),
    usePreventRemove: jest.fn(),
    NavigationContainer: ({ children }: any) => children,
  };
});

// Mock BackHandler
jest.doMock('react-native/Libraries/Utilities/BackHandler', () => ({
  __esModule: true,
  default: {
    addEventListener: jest.fn(() => ({ remove: jest.fn() })),
    removeEventListener: jest.fn(),
  },
}));

// Mock theme utilities
jest.mock('../utils/theme', () => ({
  createTheme: jest.fn(() => ({
    colors: {
      primary: '#007AFF',
      secondary: '#5856D6',
      background: '#FFFFFF',
      text: '#000000',
      success: '#34C759',
      error: '#FF3B30',
      warning: '#FF9500',
    },
    spacing: { xs: 4, sm: 8, md: 16, lg: 24, xl: 32 },
    borderRadius: { base: 8, large: 12 },
    typography: {
      fontSizes: { sm: 12, md: 16, lg: 20, xl: 24 },
      fontWeights: { normal: '400', medium: '500', bold: '700' },
    },
    shadows: { base: {} },
  })),
  getAvailableThemes: jest.fn(() => ['frost', 'aurora', 'polar']),
}));

// Mock Redux hooks
jest.mock('react-redux', () => ({
  useSelector: jest.fn(),
  useDispatch: () => jest.fn(),
  Provider: ({ children }: any) => children,
  connect: () => (Component: any) => Component,
}));

// Global test timeout
jest.setTimeout(10000);

const globalAny = global as any;

if (typeof globalAny.window === 'undefined') {
  globalAny.window = global;
}

if (typeof globalAny.window.dispatchEvent !== 'function') {
  globalAny.window.dispatchEvent = () => {};
}

beforeEach(() => {
  (globalThis as any).__resetFocusEffectMock?.();
});
