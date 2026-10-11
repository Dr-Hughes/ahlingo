import React from 'react';
import { Alert } from 'react-native';
import { fireEvent, waitFor } from '@testing-library/react-native';
import {
  renderWithProviders,
  createMockNavigationProp,
} from '../../test-utils';
import ChatbotScreen from '../ChatbotScreen';
import { mockTheme } from '../../test-utils/mocks';

// ChatInput imports `colors`/`spacing`/`typography` constants directly from
// `utils/theme` (not via ThemeContext). The global setup mock for this module
// only stubs `createTheme`/`getAvailableThemes`, which breaks ChatInput's
// module-level `StyleSheet.create` call. Use the real module here instead.
jest.mock('../../utils/theme', () => jest.requireActual('../../utils/theme'));

jest.mock('../../services/UserService', () => ({
  __esModule: true,
  getUserSettings: jest.fn(),
}));

jest.mock('../../services/ChatService', () => ({
  __esModule: true,
  createChat: jest.fn(),
  getUserChats: jest.fn(),
  getChatMessages: jest.fn(),
  addChatMessage: jest.fn(),
  deleteChat: jest.fn(),
  getRecentChatForUser: jest.fn(),
  getChatById: jest.fn(),
  updateChatModel: jest.fn(),
}));

jest.mock('../../services/ModelService', () => ({
  __esModule: true,
  ModelService: {
    fetchAllModels: jest.fn(),
    isLocalModel: jest.fn((id: string) => id.startsWith('local:')),
    extractLocalModelId: jest.fn((id: string) => id.replace('local:', '')),
    getModelSize: jest.fn(() => ''),
  },
}));

jest.mock('../../services/OpenAIService', () => ({
  __esModule: true,
  OpenAIService: {
    generateSystemPrompt: jest.fn(() => 'system prompt'),
    convertChatMessagesToOpenAI: jest.fn(() => []),
    validateAPISettings: jest.fn(() => ({ isValid: true })),
    sendMessageStream: jest.fn(() => Promise.resolve(new AbortController())),
  },
}));

jest.mock('../../services/LocalLlamaService', () => ({
  __esModule: true,
  default: {
    isReady: jest.fn(() => true),
    getCurrentModel: jest.fn(() => null),
    initializeModel: jest.fn(() => Promise.resolve()),
    completion: jest.fn(() => Promise.resolve()),
    isModelDownloaded: jest.fn(() => Promise.resolve(true)),
    getDownloadedModels: jest.fn(() => Promise.resolve([])),
    getAvailableModels: jest.fn(() => []),
  },
}));

jest.mock('../../hooks/useUserData', () => ({
  __esModule: true,
  useUserData: jest.fn(),
}));

jest.mock('../../contexts/ThemeContext', () => ({
  ThemeProvider: ({ children }: any) => children,
  useTheme: () => ({
    theme: mockTheme,
    themeVariant: 'frost',
    setTheme: jest.fn(),
  }),
}));

jest.mock('../../components/ConversationsList', () => {
  const { View, Text } = require('react-native');
  return function MockConversationsList(props: any) {
    if (!props.visible) {
      return null;
    }
    return (
      <View testID="conversations-list-stub">
        <Text>Conversations Stub</Text>
      </View>
    );
  };
});

const { getUserSettings: mockGetUserSettings } =
  jest.requireMock('../../services/UserService');
const {
  createChat: mockCreateChat,
  getUserChats: mockGetUserChats,
  getChatMessages: mockGetChatMessages,
  addChatMessage: mockAddChatMessage,
  getRecentChatForUser: mockGetRecentChatForUser,
  getChatById: mockGetChatById,
  updateChatModel: mockUpdateChatModel,
} = jest.requireMock('../../services/ChatService');
const { ModelService: mockModelService } = jest.requireMock(
  '../../services/ModelService'
);
const { useUserData: mockUseUserData } = jest.requireMock(
  '../../hooks/useUserData'
);
const { useSelector: mockUseSelector } = jest.requireMock('react-redux');

const baseUserData = {
  loading: false,
  error: null,
  username: 'testuser',
  userSettings: {},
  userId: 1,
  language: 'French',
  difficulty: 'Beginner',
  reload: jest.fn(),
};

const remoteModels = [
  { id: 'gpt-4', name: 'GPT-4', isLocal: false },
  { id: 'gpt-3.5', name: 'GPT-3.5', isLocal: false },
];

const existingChat = {
  id: 1,
  user_id: 1,
  language: 'French',
  difficulty: 'Beginner',
  model: 'gpt-4',
  chat_name: 'Old chat',
  created_at: '2026-01-01T00:00:00.000Z',
};

const existingMessages = [
  {
    id: 10,
    chat_id: 1,
    role: 'user' as const,
    content: 'Hello',
    timestamp: '2026-01-01T00:00:00.000Z',
  },
  {
    id: 11,
    chat_id: 1,
    role: 'assistant' as const,
    content: 'Hi there',
    timestamp: '2026-01-01T00:00:01.000Z',
  },
];

describe('ChatbotScreen', () => {
  const navigation = createMockNavigationProp();
  let alertSpy: jest.SpyInstance;

  beforeEach(() => {
    jest.clearAllMocks();
    navigation.navigate.mockClear();

    alertSpy = jest.spyOn(Alert, 'alert').mockImplementation(() => {});

    mockUseSelector.mockReturnValue({
      language: 'French',
      difficulty: 'Beginner',
    });

    mockUseUserData.mockReturnValue(baseUserData);

    mockGetUserSettings.mockResolvedValue({
      server_url: 'http://localhost:1234',
      api_key: '',
      enable_local_models: 'false',
      server_model: '',
      prefer_local_models: 'false',
    });

    mockModelService.fetchAllModels.mockResolvedValue(remoteModels);

    mockGetUserChats.mockResolvedValue([existingChat]);
    mockGetRecentChatForUser.mockResolvedValue(existingChat);
    mockGetChatMessages.mockResolvedValue(existingMessages);
    mockGetChatById.mockResolvedValue(existingChat);
    mockCreateChat.mockResolvedValue(2);
    mockAddChatMessage.mockResolvedValue(undefined);
    mockUpdateChatModel.mockResolvedValue(undefined);
  });

  afterEach(() => {
    alertSpy.mockRestore();
  });

  it('renders the chat screen with existing conversation once loaded', async () => {
    const { getByText } = renderWithProviders(
      <ChatbotScreen navigation={navigation as any} />
    );

    await waitFor(() => expect(getByText('Hello')).toBeTruthy());
    expect(getByText('Hi there')).toBeTruthy();
    expect(getByText('gpt-4')).toBeTruthy();
  });

  describe('setup issue empty states', () => {
    it('shows the no-server empty state and navigates to Settings without using Alert.alert', async () => {
      mockGetUserSettings.mockResolvedValue({
        server_url: '',
        api_key: '',
        enable_local_models: 'false',
        server_model: '',
        prefer_local_models: 'false',
      });
      mockModelService.fetchAllModels.mockResolvedValue([]);

      const { getByText } = renderWithProviders(
        <ChatbotScreen navigation={navigation as any} />
      );

      await waitFor(() =>
        expect(getByText('No AI Server Configured')).toBeTruthy()
      );
      expect(alertSpy).not.toHaveBeenCalled();

      fireEvent.press(getByText('Go to Settings'));
      expect(navigation.navigate).toHaveBeenCalledWith('Settings');
    });

    it('shows the no-models empty state when the server has no models', async () => {
      mockGetUserSettings.mockResolvedValue({
        server_url: 'http://localhost:1234',
        api_key: '',
        enable_local_models: 'false',
        server_model: '',
        prefer_local_models: 'false',
      });
      mockModelService.fetchAllModels.mockResolvedValue([]);

      const { getByText } = renderWithProviders(
        <ChatbotScreen navigation={navigation as any} />
      );

      await waitFor(() =>
        expect(getByText('No AI Models Available')).toBeTruthy()
      );
      expect(alertSpy).not.toHaveBeenCalled();

      fireEvent.press(getByText('Go to Settings'));
      expect(navigation.navigate).toHaveBeenCalledWith('Settings');
    });

    it('shows the no-working-models empty state when models exist but none are usable', async () => {
      mockGetUserSettings.mockResolvedValue({
        server_url: 'http://localhost:1234',
        api_key: '',
        enable_local_models: 'true',
        server_model: '',
        prefer_local_models: 'false',
      });
      mockModelService.fetchAllModels.mockResolvedValue([
        { id: 'local:foo', name: 'Foo', isLocal: true, isDownloaded: false },
      ]);

      const { getByText } = renderWithProviders(
        <ChatbotScreen navigation={navigation as any} />
      );

      await waitFor(() =>
        expect(getByText('No Working AI Models')).toBeTruthy()
      );
      expect(alertSpy).not.toHaveBeenCalled();

      fireEvent.press(getByText('Go to Settings'));
      expect(navigation.navigate).toHaveBeenCalledWith('Settings');
    });
  });

  describe('model selector', () => {
    it('toggles the model dropdown open and closed, and updates the selected model', async () => {
      const { getByText, queryByText } = renderWithProviders(
        <ChatbotScreen navigation={navigation as any} />
      );

      await waitFor(() => expect(getByText('gpt-4')).toBeTruthy());

      // Dropdown closed initially
      expect(queryByText('GPT-3.5')).toBeNull();

      fireEvent.press(getByText('gpt-4'));

      await waitFor(() => expect(getByText('GPT-3.5')).toBeTruthy());

      fireEvent.press(getByText('GPT-3.5'));

      await waitFor(() => {
        expect(mockUpdateChatModel).toHaveBeenCalledWith(1, 'gpt-3.5');
      });

      // Dropdown should close and selected model should update
      await waitFor(() => expect(getByText('gpt-3.5')).toBeTruthy());
      expect(queryByText('GPT-3.5')).toBeNull();
    });
  });

  describe('sending a message', () => {
    it('does nothing when the input is empty', async () => {
      const { getByText, getByLabelText } = renderWithProviders(
        <ChatbotScreen navigation={navigation as any} />
      );

      await waitFor(() => expect(getByText('Hello')).toBeTruthy());

      expect(getByLabelText('Message input')).toBeTruthy();
      fireEvent.press(getByText('Send'));

      expect(mockAddChatMessage).not.toHaveBeenCalled();
    });

    it('sends a typed message and shows it in the message list', async () => {
      mockAddChatMessage.mockResolvedValue(undefined);
      mockGetChatMessages
        .mockResolvedValueOnce(existingMessages) // initial load
        .mockResolvedValueOnce([
          ...existingMessages,
          {
            id: 12,
            chat_id: 1,
            role: 'user' as const,
            content: 'New message',
            timestamp: '2026-01-01T00:00:02.000Z',
          },
        ]);

      const { getByText, getByLabelText } = renderWithProviders(
        <ChatbotScreen navigation={navigation as any} />
      );

      await waitFor(() => expect(getByText('Hello')).toBeTruthy());

      fireEvent.changeText(getByLabelText('Message input'), 'New message');
      fireEvent.press(getByText('Send'));

      await waitFor(() => {
        expect(mockAddChatMessage).toHaveBeenCalledWith(
          1,
          'user',
          'New message'
        );
      });
      await waitFor(() => expect(getByText('New message')).toBeTruthy());
    });
  });

  describe('new chat and conversations list', () => {
    it('starts a fresh conversation when New is pressed', async () => {
      mockGetChatById.mockResolvedValue({
        id: 2,
        user_id: 1,
        language: 'French',
        difficulty: 'Beginner',
        model: 'gpt-4',
        chat_name: undefined,
        created_at: '2026-01-02T00:00:00.000Z',
      });

      const { getByText, queryByText } = renderWithProviders(
        <ChatbotScreen navigation={navigation as any} />
      );

      await waitFor(() => expect(getByText('Hello')).toBeTruthy());

      fireEvent.press(getByText('New'));

      await waitFor(() => expect(mockCreateChat).toHaveBeenCalled());
      await waitFor(() => expect(queryByText('Hello')).toBeNull());
      expect(getByText('French - Beginner')).toBeTruthy();
    });

    it('opens the conversations list when Conversations is pressed', async () => {
      const { getByText, queryByTestId } = renderWithProviders(
        <ChatbotScreen navigation={navigation as any} />
      );

      await waitFor(() => expect(getByText('Hello')).toBeTruthy());

      expect(queryByTestId('conversations-list-stub')).toBeNull();

      fireEvent.press(getByText('Conversations'));

      await waitFor(() =>
        expect(queryByTestId('conversations-list-stub')).toBeTruthy()
      );
    });
  });
});
