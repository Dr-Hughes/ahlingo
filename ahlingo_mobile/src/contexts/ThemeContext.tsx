import React, {
  createContext,
  useContext,
  useState,
  useEffect,
  ReactNode,
} from 'react';
import { createTheme, ThemeVariant } from '../utils/theme';
import {
  getUserSettings,
  getMostRecentUser,
  setUserSetting,
} from '../services/UserService';

const DEFAULT_THEME_VARIANT: ThemeVariant = 'frost';

interface ThemeContextType {
  theme: ReturnType<typeof createTheme>;
  themeVariant: ThemeVariant;
  setTheme: (variant: ThemeVariant) => Promise<void>;
}

const ThemeContext = createContext<ThemeContextType | undefined>(undefined);

interface ThemeProviderProps {
  children: ReactNode;
}

export const ThemeProvider: React.FC<ThemeProviderProps> = ({ children }) => {
  const [themeVariant, setThemeVariant] = useState<ThemeVariant>(
    DEFAULT_THEME_VARIANT
  );
  const [theme, setThemeState] = useState(() =>
    createTheme(DEFAULT_THEME_VARIANT)
  );

  // Load saved theme on mount
  useEffect(() => {
    loadSavedTheme();
  }, []);

  const loadSavedTheme = async () => {
    try {
      const username = await getMostRecentUser();
      const userSettings = await getUserSettings(username);
      const savedTheme = userSettings.theme as ThemeVariant;

      if (savedTheme && ['frost', 'aurora', 'polar'].includes(savedTheme)) {
        setThemeVariant(savedTheme);
        setThemeState(createTheme(savedTheme));
      }
    } catch (error) {
      console.error('Failed to load saved theme:', error);
    }
  };

  const setTheme = async (variant: ThemeVariant) => {
    try {
      // Update local state (triggers re-render) - this is the sole source
      // of truth for the current theme; there is no module-level state to
      // keep in sync.
      setThemeVariant(variant);
      setThemeState(createTheme(variant));

      // Save to database
      const username = await getMostRecentUser();
      await setUserSetting(username, 'theme', variant);
    } catch (error) {
      console.error('Failed to save theme:', error);
    }
  };

  const value: ThemeContextType = {
    theme,
    themeVariant,
    setTheme,
  };

  return (
    <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
  );
};

export const useTheme = (): ThemeContextType => {
  const context = useContext(ThemeContext);
  if (context === undefined) {
    throw new Error('useTheme must be used within a ThemeProvider');
  }
  return context;
};
