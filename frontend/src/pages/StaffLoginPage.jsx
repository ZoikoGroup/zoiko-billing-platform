import LoginPage from "./LoginPage";

// /super-admin/login is the one sign-in page with "Zoiko staff" pre-selected (24 Dec 2026). The staff account is still separate
// (it posts to /api/auth/staff/login); only the page is shared.
export default function StaffLoginPage() {
  return <LoginPage initialAccount="staff" />;
}
