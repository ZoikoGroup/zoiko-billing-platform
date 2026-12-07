import { Bell } from "lucide-react";
import NotificationsCenter from "../../components/notifications/NotificationsCenter";

// Org admin notifications: the shared live notifications page
// (components/notifications/NotificationsCenter), same real org-scoped
// feed and alerts as the billing-admin workspace page.
export default function OrgAdminNotificationsPage() {
  return (
    <NotificationsCenter
      header={(
        <div className="flex items-center gap-3 border-b border-slate-200 pb-4">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand">
            <Bell className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-lg font-extrabold text-slate-900">Notifications</h1>
            <p className="text-xs font-medium text-slate-500">Live billing activity and alerts for your organization</p>
          </div>
        </div>
      )}
    />
  );
}
