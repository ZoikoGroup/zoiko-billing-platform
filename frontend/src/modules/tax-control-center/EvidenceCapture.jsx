import { useId, useState } from "react";
import { CheckCircle2, Copy, FileText, ShieldAlert, Upload, XCircle } from "lucide-react";

import { Button, FORM_CONTROL_CLASS } from "../../components/billing-ui";
import { attachSourceEvidence, compareSourceSha256 } from "./taxRegistryService";
import { MUTED, STRONG, formatDateTime } from "./shared";
import { ACTION_HELP, FIELD_HELP, HelpTip, plainError } from "./guide";

/* P2 Source register: capture a legal source's evidence (write-once). The
 * browser checks size and type before sending; the server computes the
 * SHA-256 and refuses anything over 25 MB with a 413. */

export const MAX_EVIDENCE_BYTES = 25 * 1024 * 1024;
export const MAX_EVIDENCE_LABEL = "25 MB";
export const EVIDENCE_ACCEPT = ".pdf,.html,.htm,.png,application/pdf,text/html,image/png";
const ALLOWED_TYPES = ["application/pdf", "text/html", "image/png"];
const ALLOWED_EXTENSIONS = ["pdf", "html", "htm", "png"];

// Values are the API enum values (lower case).
export const PERMISSION_CHOICES = [
  { value: "permitted", label: "Permitted", help: "We may keep and show this copy, e.g. GOV.UK pages under the Open Government Licence." },
  { value: "restricted", label: "Restricted: internal evidence copy, not redistributed", help: "We keep a private copy as audit evidence. It is never published or passed on." },
  { value: "denied", label: "Denied", help: "The publisher doesn't allow reuse: rates citing this source are blocked." },
  { value: "unknown", label: "Unknown", help: "Not checked yet: rates citing this source can't be approved while it's unknown." },
];

export function formatBytes(bytes) {
  if (bytes == null) return "—";
  if (bytes < 1024) return `${bytes} bytes`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** "2.3 MB (2,400,000 bytes)": the exact number too, to compare with the manifest (items 150 and 151). */
export function exactBytes(bytes) {
  if (bytes == null) return "—";
  const all = `${Number(bytes).toLocaleString("en-US")} bytes`;
  return bytes < 1024 ? all : `${formatBytes(bytes)} (${all})`;
}

function hostOf(url) {
  try { return new URL(url).hostname.toLowerCase(); } catch { return ""; }
}

/** Official UK government pages (gov.uk, legislation.gov.uk) are Open
 *  Government Licence: Permitted. Anything else needs an explicit choice. */
export function defaultPermissionFor(url) {
  const host = hostOf(url);
  return host === "gov.uk" || host.endsWith(".gov.uk") ? "permitted" : "";
}

/** A blocking problem with the chosen file, or null. Checked before upload. */
export function evidenceFileProblem(file) {
  if (!file) return null;
  if (file.size === 0) return "This file is empty. Choose the saved copy of the source.";
  if (file.size > MAX_EVIDENCE_BYTES) {
    return `File too large (max ${MAX_EVIDENCE_LABEL}). This file is ${formatBytes(file.size)}.`;
  }
  const ext = (file.name.split(".").pop() || "").toLowerCase();
  if (!ALLOWED_TYPES.includes(file.type) && !ALLOWED_EXTENSIONS.includes(ext)) {
    return "Use a PDF, HTML or PNG file.";
  }
  return null;
}

const STOP_WORDS = new Set(["the", "and", "for", "act", "of", "uk", "a", "an", "to", "in", "on"]);
const words = (s) => String(s || "").toLowerCase().split(/[^a-z0-9]+/).filter((w) => w.length >= 3 && !STOP_WORDS.has(w));

/** Soft check: does the file name mention the source's ref or a title word?
 *  Returns a warning (never blocks), or null. */
export function fileNameWarning(file, revision) {
  if (!file || !revision) return null;
  const name = String(file.name || "").toLowerCase().replace(/[^a-z0-9]+/g, " ");
  const ref = String(revision.handoff_ref || "").toLowerCase();
  const titleWords = words(revision.title);
  if (ref && name.includes(ref)) return null;
  if (titleWords.some((w) => name.includes(w))) return null;
  if (!ref && titleWords.length === 0) return null;
  const expect = [ref && `"${revision.handoff_ref}"`, revision.title && `words from "${revision.title}"`].filter(Boolean).join(" or ");
  return `The file name doesn't mention ${expect}. Check that this is the right document before you attach it. If this file legitimately covers several sources (e.g. the AU-03 file holds the rounding section for AU-06), you can continue.`;
}

/** Plain-English error with a "What to do" line; the technical part goes under Details. */
export function describeUploadError(err, file) {
  const status = err?.status;
  const code = err?.code;
  if (status === 413 || code === "FILE_TOO_LARGE") {
    return { title: `File too large (max ${MAX_EVIDENCE_LABEL}).`,
             todo: "Save a smaller copy (for example, print only the relevant pages to PDF) and try again." };
  }
  if (status === 0 && file && file.size > 1024 * 1024) {
    return { title: "The upload didn't reach the server.",
             todo: `Check your connection and try again. If files over 1 MB keep failing, the web server's upload limit is lower than ${MAX_EVIDENCE_LABEL}: ask your administrator to raise it.` };
  }
  if (status === 0 || status === 408) {
    return { title: "Couldn't reach the server.", todo: "Check your connection and try again." };
  }
  if (status === 409) {
    return { title: "This source already has evidence.",
             todo: "Evidence is write-once. Register a new revision of the source to capture a different file." };
  }
  if (status === 403) {
    return { title: "You can't capture evidence.", todo: "Ask a Tax Reviewer to capture it." };
  }
  if (status === 400 || status === 422) {
    return { title: err?.message || "The server didn't accept this file.",
             todo: "Check the file and the redistribution choice, then try again." };
  }
  return { title: "Couldn't capture the evidence.",
           todo: "Try again. If it keeps failing, send the details below to support." };
}

function UploadError({ error }) {
  if (!error) return null;
  const { title, todo, details } = error;
  return (
    <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800 dark:border-red-800 dark:bg-red-950 dark:text-red-200">
      <p className="flex items-start gap-2 font-semibold">
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />{title}
      </p>
      <p className="mt-1"><span className="font-semibold">What to do: </span>{todo}</p>
      {details && (
        <details className="mt-2 text-xs opacity-90">
          <summary className="cursor-pointer">Details</summary>
          <code className="mt-1 block break-all">{details}</code>
        </details>
      )}
    </div>
  );
}

/** Item 150: the checker compares the captured copy with the SHA-256 they were given. Recorded, and nothing else changes. */
export function ShaCompare({ revision, onCompared, inputId }) {
  const own = useId();
  const id = inputId || own;
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const last = revision.sha256_check;
  const compare = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try { onCompared(await compareSourceSha256(revision.id, value)); } catch (err) { setError(plainError(err, "Couldn't compare the values.")); } finally { setBusy(false); }
  };
  return (
    <section aria-labelledby={`${id}-title`} className="rounded-lg border border-slate-200 p-4 text-sm dark:border-slate-700">
      <h3 id={`${id}-title`} className={`text-base font-bold ${STRONG}`}>Compare with expected SHA-256</h3>
      <p className={`mt-1 ${MUTED}`}>{ACTION_HELP.source.compare}</p>
      <form className="mt-3 flex flex-wrap items-end gap-2" onSubmit={compare}>
        <div className="min-w-0 flex-1 basis-64">
          <label htmlFor={id} className={`mb-1 block text-xs font-semibold uppercase tracking-wider ${MUTED}`}>Expected SHA-256</label>
          <input id={id} className={`${FORM_CONTROL_CLASS} font-mono`} value={value} onChange={(e) => setValue(e.target.value)} required autoComplete="off"
                 spellCheck={false} placeholder="Paste the 64 characters from the manifest" aria-describedby={error ? `${id}-error` : undefined} aria-invalid={error ? true : undefined} />
        </div>
        <Button size="sm" type="submit" className="max-sm:min-h-11" loading={busy} title={ACTION_HELP.source.compare}>Compare</Button>
      </form>
      {error && <p id={`${id}-error`} role="alert" className="mt-2 font-semibold text-red-700 dark:text-red-300">{error}</p>}
      <div role="status" data-testid="sha-result">
        {last && (
          <p className={`mt-3 flex items-start gap-2 rounded-lg border p-3 ${last.matches
            ? "border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-100"
            : "border-red-200 bg-red-50 text-red-900 dark:border-red-800 dark:bg-red-950 dark:text-red-100"}`}>
            {last.matches ? <CheckCircle2 size={18} className="mt-0.5 shrink-0" aria-hidden="true" /> : <XCircle size={18} className="mt-0.5 shrink-0" aria-hidden="true" />}
            <span>
              <strong>{last.matches ? "Matches" : "Doesn't match"}</strong>
              {last.matches ? ": the captured file is the expected one." : ": the captured file is not the expected one. Check the value first. If it is right, register the source again with the right file."}
              <span className="block text-xs">Compared by {last.by}{last.at ? `, ${formatDateTime(last.at)}` : ""}</span>
            </span>
          </p>
        )}
      </div>
    </section>
  );
}

export function EvidenceCaptured({ revision, fileName, capturedBy, approvers }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard?.writeText(revision.sha256);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };
  return (
    <section aria-label="Evidence captured" className="rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-100">
      <h3 className="flex items-center gap-2 text-base font-bold">
        <CheckCircle2 className="h-5 w-5" aria-hidden="true" />Evidence captured
      </h3>
      <dl className="mt-3 space-y-2">
        <div>
          <dt className="font-semibold">SHA-256 (computed by the server)</dt>
          <dd className="mt-1 flex flex-wrap items-center gap-2">
            <code className="break-all text-xs">{revision.sha256}</code>
            <Button size="sm" variant="secondary" icon={Copy} onClick={copy}>{copied ? "Copied" : "Copy SHA-256"}</Button>
            <span role="status" className="sr-only">{copied ? "SHA-256 copied" : ""}</span>
          </dd>
        </div>
        {(fileName || revision.artifact_media_type) && (
          <div>
            <dt className="font-semibold">File</dt>
            <dd>{[fileName, revision.artifact_media_type, revision.artifact_size_bytes != null && exactBytes(revision.artifact_size_bytes)].filter(Boolean).join(" · ")}</dd>
          </div>
        )}
        <div>
          <dt className="font-semibold">Captured</dt>
          <dd>{[capturedBy && `by ${capturedBy}`, revision.retrieved_at && formatDateTime(revision.retrieved_at)].filter(Boolean).join(", ") || "—"}</dd>
        </div>
        <div>
          <dt className="font-semibold">Redistribution</dt>
          <dd>{PERMISSION_CHOICES.find((p) => p.value === String(revision.redistribution_permission || "").toLowerCase())?.label || "—"}</dd>
        </div>
      </dl>
      <div className="mt-3 border-t border-emerald-200 pt-3 dark:border-emerald-800">
        <p>Evidence is permanent, and there is no separate approval of a source. A rate that cites this source must be approved by a Tax Publisher who didn't prepare it.</p>
        <p className="mt-1">
          <span className="font-semibold">Who can approve: </span>
          {approvers && approvers.length > 0 ? approvers.join(", ")
            : approvers ? "no other Tax Publisher is set up yet. Ask a Platform Administrator to assign one." : "loading…"}
        </p>
      </div>
    </section>
  );
}

export default function EvidenceCapture({ revision, onDone, inputId }) {
  const base = useId();
  const fileId = inputId || `${base}-file`;
  const [file, setFile] = useState(null);
  const [permission, setPermission] = useState(() => defaultPermissionFor(revision.permanent_url));
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const problem = evidenceFileProblem(file);
  const warning = problem ? null : fileNameWarning(file, revision);
  const ready = Boolean(file) && !problem && Boolean(permission);
  const sourceLabel = `Source #${revision.id}: ${revision.title}`;

  const pick = (e) => {
    setFile(e.target.files?.[0] || null);
    setConfirming(false);
    setError(null);
  };

  const upload = async () => {
    setBusy(true);
    setError(null);
    try {
      const updated = await attachSourceEvidence(revision.id, file, permission);
      onDone(updated, file.name);
    } catch (err) {
      const text = describeUploadError(err, file);
      const ref = err?.correlationId || err?.requestId;
      const details = [err?.status != null && `HTTP ${err.status}`, err?.code, err?.message, ref && `Reference: ${ref}`]
        .filter(Boolean).join(" · ");
      setError({ ...text, details });
      setConfirming(false);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby={`${base}-title`} className="rounded-lg border border-brand-200 bg-brand-50/40 p-4 dark:border-brand-800 dark:bg-brand-950/30">
      <h3 id={`${base}-title`} className={`text-base font-bold ${STRONG}`}>Capture evidence</h3>
      <p className={`mt-1 text-sm ${MUTED}`}>Upload the official copy of this page. The server computes its SHA-256; evidence can't be changed afterwards.</p>
      <dl className="mt-3 grid grid-cols-1 gap-x-6 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
        <dt className={MUTED}>Source</dt><dd className={STRONG}>{revision.title}{revision.handoff_ref ? ` (${revision.handoff_ref})` : ""}</dd>
        <dt className={MUTED}>Authority</dt><dd className={STRONG}>{revision.authority || "—"}</dd>
        <dt className={MUTED}>Permanent URL</dt>
        <dd><a href={revision.permanent_url} target="_blank" rel="noreferrer" className="break-all text-brand-700 underline dark:text-brand-300">{revision.permanent_url}</a></dd>
      </dl>

      <div className="mt-4 space-y-4">
        <UploadError error={error} />
        <div>
          <label htmlFor={fileId} className={`block text-sm font-semibold ${STRONG}`}>Evidence file <span aria-hidden="true">*</span></label>
          <p id={`${fileId}-hint`} className={`text-xs ${MUTED}`}>PDF, HTML or PNG, max {MAX_EVIDENCE_LABEL}.</p>
          <input id={fileId} type="file" accept={EVIDENCE_ACCEPT} className="mt-1 block w-full text-sm" onChange={pick}
                 aria-required="true" aria-describedby={`${fileId}-hint`} disabled={busy} />
          {file && (
            <p className={`mt-2 flex items-center gap-2 text-sm ${STRONG}`} data-testid="chosen-file">
              <FileText className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span className="break-all">{file.name}</span>
              <span className={MUTED}>· {exactBytes(file.size)} · {file.type || "unknown type"}</span>
            </p>
          )}
          {problem && <p role="alert" className="mt-1 text-sm font-semibold text-red-700 dark:text-red-300">{problem}</p>}
          {warning && <p role="status" className="mt-1 text-sm text-amber-800 dark:text-amber-200">{warning}</p>}
        </div>

        <fieldset disabled={busy}>
          <legend className={`text-sm font-semibold ${STRONG}`}>Redistribution permission <span aria-hidden="true">*</span></legend>
          <span className="float-right"><HelpTip label="Redistribution permission" text={FIELD_HELP.permission} id={`${base}-permission-help`} /></span>
          <div className="mt-1 space-y-2">
            {PERMISSION_CHOICES.map((p) => (
              <label key={p.value} className="flex items-start gap-2 text-sm">
                <input type="radio" name={`${base}-permission`} value={p.value} checked={permission === p.value}
                       onChange={() => setPermission(p.value)} className="mt-1" aria-describedby={`${base}-${p.value}-help`} />
                <span>
                  <span className={`font-semibold ${STRONG}`}>{p.label}</span>
                  <span id={`${base}-${p.value}-help`} className={`block text-xs ${MUTED}`}>{p.help}</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>

        {!confirming ? (
          <div>
            <Button variant="primary" size="sm" icon={Upload} disabled={!ready || busy} title={ACTION_HELP.source.capture} onClick={() => setConfirming(true)}>Capture evidence</Button>
            <p className={`mt-1 text-xs ${MUTED}`}>{ACTION_HELP.source.capture}{!ready && !problem ? ` ${!file ? "Choose the file first." : "Choose the redistribution permission first."}` : ""}</p>
          </div>
        ) : (
          <div role="group" aria-labelledby={`${base}-confirm`} className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-100">
            <p id={`${base}-confirm`}>
              <span className="font-semibold">Evidence is permanent (write-once).</span> Attach {file.name} to {sourceLabel}?
            </p>
            <div className="mt-2 flex gap-2">
              <Button size="sm" variant="secondary" onClick={() => setConfirming(false)} disabled={busy}>Cancel</Button>
              <Button size="sm" variant="primary" icon={Upload} loading={busy} onClick={upload}>Confirm</Button>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
