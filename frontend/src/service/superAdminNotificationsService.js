import { api } from "./api";

/**
 * Super Admin platform notifications (backend: super_admin/notification_router.py):
 * open attention items + recent platform audit events, with per-user read
 * state. Drives the top-bar bell badge and /super-admin/notifications.
 */
const BASE = "/api/super-admin/notifications";

export const getPlatformNotifications = ({ unreadOnly = false, limit = 50 } = {}) =>
  api.get(BASE, { params: { unread_only: unreadOnly, limit } });

export const getPlatformNotificationUnreadCount = () => api.get(`${BASE}/unread-count`);

export const markPlatformNotificationRead = (source, id) =>
  api.post(`${BASE}/${encodeURIComponent(source)}/${encodeURIComponent(id)}/read`, {});

export const markAllPlatformNotificationsRead = () => api.post(`${BASE}/read-all`, {});
