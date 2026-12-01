// ONE source for how a signed-in user is shown (header, sidebar footer,
// welcome banner): name, email and initials all come from the same profile
// fields, so the header and footer can never disagree.

const clean = (v) => (typeof v === "string" ? v.trim() : "");

export function displayNameOf(user) {
  if (!user) return "";
  const full = [clean(user.first_name), clean(user.last_name)].filter(Boolean).join(" ");
  return full || clean(user.name) || clean(user.full_name) || clean(user.display_name) || "";
}

// Name when there is one, else the email: what a single-line label shows.
export function labelOf(user) {
  return displayNameOf(user) || clean(user?.email) || "";
}

export function initialsOf(user) {
  if (!user) return "?";
  const name = displayNameOf(user);
  if (name) {
    const parts = name.split(/\s+/);
    return (parts.length > 1 ? parts[0][0] + parts[1][0] : name.slice(0, 2)).toUpperCase();
  }
  const email = clean(user.email);
  return email ? email.slice(0, 2).toUpperCase() : "?";
}
