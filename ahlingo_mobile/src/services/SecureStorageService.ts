import * as Keychain from 'react-native-keychain';

/**
 * Secure storage for the user's LLM API key.
 *
 * The API key used to be stored in plaintext in the `user_settings` table of
 * the app's SQLite database, which lives in app-accessible storage and can
 * be read by anything with access to the device's filesystem (e.g. a backup,
 * a rooted device, or another process with storage access). This service
 * stores it in the OS-provided secure keychain (iOS Keychain / Android
 * Keystore) instead, via `react-native-keychain`.
 *
 * The app currently has a single local user, so the key is scoped under a
 * single fixed `service` name rather than per-username.
 */

const API_KEY_SERVICE = 'ahlingo_openai_api_key';
// react-native-keychain's generic password API always requires a
// "username" alongside the secret; it isn't meaningful here, so a fixed
// placeholder is used.
const API_KEY_USERNAME = 'ahlingo';

/**
 * Reads the stored API key from the secure keychain.
 *
 * @returns The stored API key, or `null` if none is stored (or it could not
 * be read).
 */
export const getApiKey = async (): Promise<string | null> => {
  try {
    const credentials = await Keychain.getGenericPassword({
      service: API_KEY_SERVICE,
    });

    if (!credentials) {
      return null;
    }

    return credentials.password;
  } catch (error) {
    console.error('Failed to read API key from secure storage:', error);
    return null;
  }
};

/**
 * Saves the API key to the secure keychain. Passing an empty/blank string
 * clears any previously stored key.
 */
export const setApiKey = async (key: string): Promise<void> => {
  try {
    if (!key || key.trim() === '') {
      await clearApiKey();
      return;
    }

    await Keychain.setGenericPassword(API_KEY_USERNAME, key, {
      service: API_KEY_SERVICE,
    });
  } catch (error) {
    console.error('Failed to save API key to secure storage:', error);
    throw error;
  }
};

/**
 * Removes any stored API key from the secure keychain.
 */
export const clearApiKey = async (): Promise<void> => {
  try {
    await Keychain.resetGenericPassword({ service: API_KEY_SERVICE });
  } catch (error) {
    console.error('Failed to clear API key from secure storage:', error);
    throw error;
  }
};

export const SecureStorageService = {
  getApiKey,
  setApiKey,
  clearApiKey,
};

export default SecureStorageService;
