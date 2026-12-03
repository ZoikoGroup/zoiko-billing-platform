import { useId } from "react";

import { Field, FORM_CONTROL_CLASS } from "../../components/billing-ui";
import { checkGstin } from "./indiaGst";

/* GSTIN entry with live checksum feedback (same check as the backend). Feedback appears once something is
 * typed; a pass says "format and check character are valid", never "verified". Nothing is shown masked while
 * typing: the value is masked (last 4 only) after it is saved. */
export function GstinFeedback({ value, id }) {
  if (!String(value || "").trim()) return null;
  const r = checkGstin(value);
  return r.ok ? (
    <p id={id} role="status" className="mt-1 text-xs text-emerald-800">
      Format and check character are valid (state code {r.stateCode}). Not yet verified with the authority.
    </p>
  ) : (
    <p id={id} role="alert" className="mt-1 text-xs text-red-800">{r.message}</p>
  );
}

export default function GstinInput({ label = "GSTIN", value, onChange, required }) {
  const id = useId();
  const feedbackId = `${id}-feedback`;
  const hasFeedback = Boolean(String(value || "").trim());
  return (
    <Field label={label} htmlFor={id} required={required} hint="15 characters, for example 27AAPFU0939F1ZV.">
      <input id={id} className={FORM_CONTROL_CLASS} value={value ?? ""} maxLength={15} autoComplete="off" spellCheck={false}
             aria-invalid={value ? !checkGstin(value).ok : undefined}
             aria-describedby={hasFeedback ? feedbackId : undefined}
             onChange={(e) => onChange(e.target.value.toUpperCase().replace(/\s+/g, ""))} />
      <GstinFeedback value={value} id={feedbackId} />
    </Field>
  );
}
