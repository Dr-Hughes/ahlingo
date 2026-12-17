import { Platform, Share } from 'react-native';
import RNFS from 'react-native-fs';
import { executeSql, rowsToArray, getSingleRow } from '../utils/databaseUtils';
import { SQL_QUERIES } from '../utils/constants';

/**
 * Data export service - lets a user pull their own progress, stats, settings
 * and chat history out of the app-local SQLite database as a single JSON file.
 *
 * This is the only way for a user to back up or migrate their data, since
 * uninstalling the app otherwise means permanent, total loss.
 */

export interface ExportedExerciseAttempt {
  exercise_id: number;
  is_correct: number;
  attempt_date: string;
}

export interface ExportedChatMessage {
  role: 'user' | 'assistant';
  content: string;
  timestamp: string;
}

export interface ExportedChat {
  id: number;
  language: string;
  difficulty: string;
  model: string;
  chat_name: string | null;
  created_at: string;
  last_updated: string;
  messages: ExportedChatMessage[];
}

export interface UserDataExport {
  exportedAt: string;
  username: string;
  settings: { [settingName: string]: string };
  attempts: ExportedExerciseAttempt[];
  chats: ExportedChat[];
}

// Settings that are never written to a plaintext export (handled by Keychain elsewhere).
const EXCLUDED_SETTING_NAMES = new Set(['api_key']);

/**
 * Gather all of a user's data (settings, exercise attempts, chat history) into
 * a single plain JSON-serializable object.
 */
export const buildUserDataExport = async (
  username: string
): Promise<UserDataExport> => {
  const userResult = await executeSql(SQL_QUERIES.GET_USER_BY_NAME, [
    username,
  ]);
  const userRow = getSingleRow<{ id: number }>(userResult && userResult[0]);

  if (!userRow) {
    throw new Error(`User "${username}" not found`);
  }

  const userId = userRow.id;

  // Settings (excluding anything sensitive, e.g. api_key)
  const settingsResult = await executeSql(SQL_QUERIES.GET_USER_SETTINGS, [
    userId,
  ]);
  const settingsRows = rowsToArray<{
    setting_name: string;
    setting_value: string;
  }>(settingsResult && settingsResult[0] && settingsResult[0].rows);

  const settings: { [settingName: string]: string } = {};
  settingsRows.forEach(row => {
    if (!EXCLUDED_SETTING_NAMES.has(row.setting_name)) {
      settings[row.setting_name] = row.setting_value;
    }
  });

  // Exercise attempts
  const attemptsResult = await executeSql(
    'SELECT exercise_id, is_correct, attempt_date FROM user_exercise_attempts WHERE user_id = ? ORDER BY attempt_date ASC',
    [userId]
  );
  const attempts = rowsToArray<ExportedExerciseAttempt>(
    attemptsResult && attemptsResult[0] && attemptsResult[0].rows
  );

  // Chats + their messages
  const chatsResult = await executeSql(SQL_QUERIES.GET_USER_CHATS, [userId]);
  const chatRows = rowsToArray<{
    id: number;
    user_id: number;
    language: string;
    difficulty: string;
    model: string;
    chat_name: string | null;
    created_at: string;
    last_updated: string;
  }>(chatsResult && chatsResult[0] && chatsResult[0].rows);

  const chats: ExportedChat[] = [];
  for (const chatRow of chatRows) {
    const messagesResult = await executeSql(SQL_QUERIES.GET_CHAT_MESSAGES, [
      chatRow.id,
    ]);
    const messages = rowsToArray<{
      role: 'user' | 'assistant';
      content: string;
      timestamp: string;
    }>(messagesResult && messagesResult[0] && messagesResult[0].rows);

    chats.push({
      id: chatRow.id,
      language: chatRow.language,
      difficulty: chatRow.difficulty,
      model: chatRow.model,
      chat_name: chatRow.chat_name,
      created_at: chatRow.created_at,
      last_updated: chatRow.last_updated,
      messages: messages.map(m => ({
        role: m.role,
        content: m.content,
        timestamp: m.timestamp,
      })),
    });
  }

  return {
    exportedAt: new Date().toISOString(),
    username,
    settings,
    attempts,
    chats,
  };
};

// Android's share sheet can reject a raw file:// URI on some OEM skins due to
// FileProvider restrictions, so large-text sharing via `message` is the safer
// default there. iOS reliably supports sharing a file URL, which also avoids
// the message-length limits some share targets impose.
const ANDROID_INLINE_SHARE_LIMIT_BYTES = 500_000;

/**
 * Builds the full data export for `username`, writes it to a JSON file in the
 * app's document directory, and opens the OS share sheet so the user can save
 * or send it elsewhere. Resolves with the path of the written file.
 */
export const exportUserDataAsJson = async (
  username: string
): Promise<string> => {
  const exportData = await buildUserDataExport(username);
  const json = JSON.stringify(exportData, null, 2);

  const timestamp = new Date().toISOString().replace(/[:.]/g, '-');
  const fileName = `ahlingo_export_${timestamp}.json`;
  const filePath = `${RNFS.DocumentDirectoryPath}/${fileName}`;

  await RNFS.writeFile(filePath, json, 'utf8');

  if (
    Platform.OS === 'android' &&
    json.length > ANDROID_INLINE_SHARE_LIMIT_BYTES
  ) {
    // Too large to share inline; fall back to the file URI route anyway, best effort.
    await Share.share({
      url: `file://${filePath}`,
      title: 'AHLingo Data Export',
    });
  } else if (Platform.OS === 'android') {
    await Share.share({
      message: json,
      title: 'AHLingo Data Export',
    });
  } else {
    await Share.share({
      url: `file://${filePath}`,
      title: 'AHLingo Data Export',
    });
  }

  return filePath;
};

export default {
  buildUserDataExport,
  exportUserDataAsJson,
};
