import React from "react";
import RolloutControlsPage from "./RolloutControlsPage";

/** /super-admin/role-alignment keeps working: it opens the Summary tab of Rollout controls (Role alignment was merged into it). */
export default function RoleAlignmentPage() {
  return <RolloutControlsPage tab="summary" />;
}
