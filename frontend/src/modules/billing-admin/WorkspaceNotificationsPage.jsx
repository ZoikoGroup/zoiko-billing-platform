import { Bell } from "lucide-react";
import WorkspaceHeader from "./WorkspaceHeader";
import NotificationsCenter from "../../components/notifications/NotificationsCenter";

// Billing admin notifications: the shared live notifications page
// (components/notifications/NotificationsCenter) inside the workspace frame.
export default function WorkspaceNotificationsPage() {
  return (
    <div className="p-4 sm:p-6 lg:p-8" style={{ background: "#ffffff", minHeight: "calc(100vh - 4rem)" }}>
      <NotificationsCenter header={<WorkspaceHeader title="Notifications" subtitle="Live billing activity and alerts" icon={Bell} />} />
    </div>
  );
}
