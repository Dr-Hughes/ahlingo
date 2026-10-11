import notifee, {
  AndroidImportance,
  AuthorizationStatus,
  RepeatFrequency,
  TriggerType,
} from '@notifee/react-native';
import { getMostRecentUser, setUserSetting } from './UserService';

/**
 * Local daily practice reminder notifications.
 *
 * Persists the user's enabled/disabled state and chosen time via the same
 * `user_settings` key/value mechanism used by every other setting (see
 * `UserService.getUserSettings` / `setUserSetting`).
 */

export const REMINDER_ENABLED_SETTING = 'reminder_enabled';
export const REMINDER_TIME_SETTING = 'reminder_time';
export const DEFAULT_REMINDER_TIME = '09:00';

const REMINDER_CHANNEL_ID = 'daily-practice-reminder';
const REMINDER_NOTIFICATION_ID = 'daily-practice-reminder';

/**
 * Request permission to display notifications.
 *
 * On Android 13+ (API 33) this triggers the runtime `POST_NOTIFICATIONS`
 * permission prompt. On iOS this triggers the standard notification
 * permission prompt. Returns true if the user granted (or already had)
 * permission.
 */
export const requestNotificationPermission = async (): Promise<boolean> => {
  try {
    const settings = await notifee.requestPermission();
    return (
      settings.authorizationStatus === AuthorizationStatus.AUTHORIZED ||
      settings.authorizationStatus === AuthorizationStatus.PROVISIONAL
    );
  } catch (error) {
    console.error('Failed to request notification permission:', error);
    return false;
  }
};

const ensureReminderChannel = async (): Promise<string> => {
  return notifee.createChannel({
    id: REMINDER_CHANNEL_ID,
    name: 'Daily Practice Reminder',
    importance: AndroidImportance.DEFAULT,
  });
};

/**
 * Compute the next occurrence (today or tomorrow) of the given local
 * hour/minute as a millisecond timestamp.
 */
const nextTriggerTimestamp = (hour: number, minute: number): number => {
  const now = new Date();
  const next = new Date();
  next.setHours(hour, minute, 0, 0);

  if (next.getTime() <= now.getTime()) {
    next.setDate(next.getDate() + 1);
  }

  return next.getTime();
};

/**
 * Schedule a daily reminder notification at the given local time.
 *
 * Cancels any existing scheduled reminder first so re-saving the time
 * doesn't stack duplicate notifications.
 */
export const scheduleDailyReminder = async (
  hour: number,
  minute: number
): Promise<void> => {
  await cancelDailyReminder();
  await ensureReminderChannel();

  await notifee.createTriggerNotification(
    {
      id: REMINDER_NOTIFICATION_ID,
      title: 'Time to practice!',
      body: 'Keep your streak going — a few minutes of practice today.',
      android: {
        channelId: REMINDER_CHANNEL_ID,
        pressAction: {
          id: 'default',
        },
      },
    },
    {
      type: TriggerType.TIMESTAMP,
      timestamp: nextTriggerTimestamp(hour, minute),
      repeatFrequency: RepeatFrequency.DAILY,
    }
  );
};

/**
 * Cancel the scheduled daily reminder, if any.
 */
export const cancelDailyReminder = async (): Promise<void> => {
  await notifee.cancelTriggerNotification(REMINDER_NOTIFICATION_ID);
};

/**
 * Check whether a daily reminder is currently scheduled.
 */
export const isDailyReminderScheduled = async (): Promise<boolean> => {
  try {
    const ids = await notifee.getTriggerNotificationIds();
    return ids.includes(REMINDER_NOTIFICATION_ID);
  } catch (error) {
    console.error('Failed to check scheduled reminders:', error);
    return false;
  }
};

/**
 * Persist the reminder's enabled state for the current user.
 */
export const setReminderEnabledSetting = async (
  enabled: boolean
): Promise<void> => {
  const username = await getMostRecentUser();
  await setUserSetting(
    username,
    REMINDER_ENABLED_SETTING,
    enabled ? 'true' : 'false'
  );
};

/**
 * Persist the reminder's chosen time (e.g. '09:00') for the current user.
 */
export const setReminderTimeSetting = async (time: string): Promise<void> => {
  const username = await getMostRecentUser();
  await setUserSetting(username, REMINDER_TIME_SETTING, time);
};
