import { api } from "./api";

// In-app (bell) notifications for org users -- backend
// modules/notifications/router.py, mounted at /api/notifications.
export const notificationsApi = {
  list: (params = {}) => {
    const q = new URLSearchParams();
    if (params.unread_only) q.set("unread_only", "true");
    if (params.limit) q.set("limit", String(params.limit));
    const qs = q.toString();
    return api.get(`/api/notifications${qs ? `?${qs}` : ""}`);
  },
  unreadCount: () => api.get("/api/notifications/unread-count"),
  markRead: (id) => api.post(`/api/notifications/${id}/read`),
  markAllRead: () => api.post("/api/notifications/read-all"),
  emailDeliveryStatus: () => api.get("/api/notifications/email-delivery-status"),
};
