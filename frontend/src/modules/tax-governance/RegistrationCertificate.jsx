import { useId, useState } from "react";
import { Download, RefreshCw } from "lucide-react";

import { Button, Field, FORM_CONTROL_CLASS, FormModal } from "../../components/billing-ui";
import { shortDate } from "../../utils/dateText";
import { MUTED } from "../tax-control-center/shared";
import { evidenceProblem } from "./common";
import { getCertificateFile, replaceCertificate } from "./governanceService";
import SmartReason from "../../components/SmartReason";

/* Item 325: the certificate of a registration, with Replace. A replaced file is never deleted: it stays in the list below. */

const REASON_MIN = 10;
const EXTENSION = { "application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg" };

function ReplaceForm({ registration, onClose, onDone }) {
  const id = useId();
  const [file, setFile] = useState(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const submit = async () => {
    const problem = evidenceProblem(file) || (reason.trim().length < REASON_MIN ? `Say why, in at least ${REASON_MIN} characters.` : null);
    if (problem) { setError(problem); return; }
    setBusy(true); setError(null);
    try { onDone(await replaceCertificate(registration.id, file, reason.trim())); }
    catch (e) { setError(e?.message || "The certificate could not be replaced."); }
    finally { setBusy(false); }
  };
  return (
    <FormModal open onClose={onClose} onSubmit={submit} busy={busy} error={error} icon={RefreshCw} title="Replace the certificate" submitLabel="Replace"
      description="The old file is kept as history, and the audit log records both files and your reason.">
      <Field label="New certificate" htmlFor={`${id}-f`} required hint="PDF, PNG or JPEG, up to 5 MB.">
        <input id={`${id}-f`} type="file" accept="application/pdf,image/png,image/jpeg" className={FORM_CONTROL_CLASS} onChange={(e) => { setFile(e.target.files?.[0] || null); setError(null); }} />
      </Field>
      <Field label="Reason" htmlFor={`${id}-r`} required hint={`At least ${REASON_MIN} characters, for example "The first scan was cut off".`}>
        <textarea id={`${id}-r`} rows={2} maxLength={500} className={FORM_CONTROL_CLASS} value={reason} onChange={(e) => setReason(e.target.value)} />
        <SmartReason ask={{ action: "request", type: "certificate_replace", ids: [registration.id] }} value={reason} onPick={setReason} />
      </Field>
    </FormModal>
  );
}

export default function RegistrationCertificate({ registration: r, canReplace, nameOf, onDone }) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState(null);
  const files = r.certificates || [];
  if (!files.length) return null;
  const download = async (version) => {
    setError(null);
    try {
      const blob = await getCertificateFile(r.id, version);
      const href = URL.createObjectURL(blob);
      Object.assign(document.createElement("a"), { href, download: `certificate-${r.id}-v${version}.${EXTENSION[blob.type] || "bin"}` }).click();
      setTimeout(() => URL.revokeObjectURL(href), 1000);
    } catch (e) { setError(e?.message || "The file could not be downloaded."); }
  };
  const line = (c) => (
    <>
      <button type="button" onClick={() => download(c.version)} className="inline-flex items-center gap-1 font-semibold text-blue-800 underline underline-offset-2 dark:text-blue-300">
        <Download size={12} aria-hidden="true" />{c.filename || "Certificate"}<span className="sr-only"> (version {c.version})</span>
      </button>{" "}
      added {shortDate(String(c.added_at).slice(0, 10))} by {nameOf(c.added_by)}{c.reason ? `. Reason: ${c.reason}` : ""}
    </>
  );
  const old = files.filter((c) => !c.current).reverse();
  return (
    <div className={`mt-2 space-y-1 text-xs ${MUTED}`} data-testid={`certificate-${r.id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <p>Certificate: {line(files.find((c) => c.current))}</p>
        {canReplace && <Button size="sm" onClick={() => setOpen(true)}>Replace certificate</Button>}
      </div>
      {old.length > 0 && (
        <details>
          <summary className="cursor-pointer font-medium">{old.length === 1 ? "1 earlier file" : `${old.length} earlier files`}</summary>
          <ul className="mt-1 space-y-1 pl-4">{old.map((c) => <li key={c.version}>{line(c)}</li>)}</ul>
        </details>
      )}
      {error && <p role="alert" className="text-red-800">{error}</p>}
      {open && <ReplaceForm registration={r} onClose={() => setOpen(false)} onDone={() => { setOpen(false); onDone(); }} />}
    </div>
  );
}
