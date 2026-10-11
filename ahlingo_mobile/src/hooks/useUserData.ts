import { useState, useEffect, useCallback } from 'react';
import { useAppDispatch } from '../store';
import { setSettings } from '../store/slices/settingsSlice';
import {
  getMostRecentUser,
  getUserSettings,
  getUserId,
  UserSettings,
  DEFAULT_USERNAME,
} from '../services/UserService';

/**
 * Custom hook for loading user data (settings, ID, etc.)
 *
 * The database is the single source of truth for persisted user settings
 * (language/difficulty/etc.). On every successful load this hook writes the
 * loaded values into Redux's `settingsSlice`, so the store is kept as a thin,
 * always-up-to-date cache that other parts of the app can read for UI
 * purposes without re-querying the database. The values returned from this
 * hook always come directly from the DB load (never from Redux), so there is
 * only one direction of data flow: DB -> Redux cache.
 */
export const useUserData = () => {
  const dispatch = useAppDispatch();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [username, setUsername] = useState<string>(DEFAULT_USERNAME);
  const [userSettings, setUserSettings] = useState<UserSettings>({});
  const [userId, setUserId] = useState<number | null>(null);
  const [language, setLanguage] = useState<string>('French');
  const [difficulty, setDifficulty] = useState<string>('Beginner');

  const loadUserData = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);

      // Get current user
      const currentUsername = await getMostRecentUser();
      setUsername(currentUsername);

      // Get user settings
      const settings = await getUserSettings(currentUsername);
      setUserSettings(settings);

      // Get user ID
      const id = await getUserId(currentUsername);
      setUserId(id);

      // The DB is the source of truth; fall back to a hardcoded default only
      // when the DB genuinely has no value yet.
      const effectiveLanguage = settings.language || 'French';
      const effectiveDifficulty = settings.difficulty || 'Beginner';

      setLanguage(effectiveLanguage);
      setDifficulty(effectiveDifficulty);

      // Keep Redux's settingsSlice as a thin cache reflecting the just-loaded
      // DB values, so other parts of the app can read them via useSelector
      // without re-reading the database themselves.
      dispatch(
        setSettings({
          language: effectiveLanguage,
          difficulty: effectiveDifficulty,
        })
      );
    } catch (err) {
      const errorMessage =
        err instanceof Error ? err.message : 'Failed to load user data';
      setError(errorMessage);
      console.error('Failed to load user data:', err);
    } finally {
      setLoading(false);
    }
  }, [dispatch]);

  useEffect(() => {
    loadUserData();
  }, [loadUserData]);

  return {
    loading,
    error,
    username,
    userSettings,
    userId,
    language,
    difficulty,
    reload: loadUserData,
  };
};
