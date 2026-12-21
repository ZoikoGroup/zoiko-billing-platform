import { api } from "./api";

// In-app (bell) notifications for org users -- backend
// modules/notifications/router.py, mounted at /api/notifications.
export const notificationsApi = {
  list: (params = {}) => {
    const q = new URLSearchParams();
    if (params.unread_only) q.set("unread_only", "true");
    if (params.limit) q.set("limit", String(params.limit));
    if (params.before_id) q.set("before_id", String(params.before_id));
    if (params.category) q.set("category", params.category);
    const qs = q.toString();
    return api.get(`/api/notifications${qs ? `?${qs}` : ""}`);
  },
  unreadCount: () => api.get("/api/notifications/unread-count"),
  markRead: (id) => api.post(`/api/notifications/${id}/read`),
  markAllRead: () => api.post("/api/notifications/read-all"),
  // Overdue invoices, expiring contracts, 30+ day aging: counts + top rows.
  // Briefly cached and served stale-while-revalidate, so revisiting the page is instant.
  attention: () => api.get("/api/notifications/attention", { cacheTtl: 30000, staleWhileRevalidate: true }),
  // Not cached: "Last send" must include an email sent a moment ago (BUG-26).
  emailDeliveryStatus: () => api.get("/api/notifications/email-delivery-status"),
};
