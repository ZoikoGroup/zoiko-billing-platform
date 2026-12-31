import { useEffect, useState } from "react";

const lettersOf = (name) => {
  const words = String(name || "").split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  return ((words.length > 1 ? words[0][0] + words[1][0] : (words[0] || "?").slice(0, 2))).toUpperCase();
};

/** Item 356: a company's own logo, or its initials when there is none (or the picture doesn't load). The name is always written
 *  next to it, so this is decoration for a screen reader. */
export default function CompanyMark({ name, logo, className = "h-10 w-10 text-sm" }) {
  const [broken, setBroken] = useState(false);
  useEffect(() => setBroken(false), [logo]);
  if (logo && !broken) {
    return (
      <span aria-hidden="true" data-testid="company-logo" className={`flex shrink-0 items-center justify-center overflow-hidden rounded-lg border border-slate-200 bg-white p-0.5 ${className}`}>
        <img src={logo} alt="" referrerPolicy="no-referrer" onError={() => setBroken(true)} className="max-h-full max-w-full object-contain" />
      </span>
    );
  }
  return (
    <span aria-hidden="true" data-testid="company-initials" className={`flex shrink-0 items-center justify-center rounded-lg bg-brand-600 font-semibold text-white ${className}`}>
      {lettersOf(name)}
    </span>
  );
}
