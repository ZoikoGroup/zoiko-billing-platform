import { useEffect, useId, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { AlertTriangle, ArrowRight, Copy, Plus } from "lucide-react";

import { Button, FORM_CONTROL_CLASS, FormGrid, FormModal, Select } from "../../components/billing-ui";
import { canApproveTaxRegistry, canWriteTaxRegistry } from "./access";
import { getEvidenceBundle, listAuthorities, listSourceRevisions, registerSourceRevision, retireSource } from "./taxRegistryService";
import ManifestCompare from "./ManifestCompare";
import EvidenceCapture, { EvidenceCaptured, ShaCompare, exactBytes } from "./EvidenceCapture";
import {
  ACTION_HELP, FIELD_HELP, GuideBar, GuidedField, GuideLayout, STEP_CARDS, plainError, useActions, useCountryChoice,
  useListTools, withHelp,
} from "./guide";
import {
  CountryCell, countryName, DECISION_REASON_MIN, DefinitionList, DetailModal, EvidenceExport, InlineError, LoadMore, MUTED, PANEL, ReasonModal, STRONG,
  TaxStatusBadge, TaxTable, errorNode, formatDateTime, formatShortDate, humanize, personLabel, useCursorList, usePeopleNames, useReferenceList,
  useSuccessToast, useTaxPeople,
} from "./shared";
import { isLegislature, sameRef, sameRefText, tierWarning } from "./sourceRules";

import { platformRolesOf } from "../../config/roles";
/* P2 Source register: legal source revisions per authority and handoff ref,
 * registration, and evidence capture (upload; the server computes the
 * SHA-256 and records the redistribution permission). Evidence is
 * write-once on the backend.
 * 29 Dec 2026 (items 144 to 151): a step bar, a review before Register, a warning for a likely wrong tier or a handoff ref in
 * use, retiring a source without evidence, and the checker's SHA-256 comparison. */

// Values are the API enum values (lower case); the labels come from humanize.
const TIERS = ["primary_legal_instrument", "official_dataset", "official_guidance", "licensed_provider", "secondary_commentary"];
const METHODS = ["official_api", "official_publication", "manual_verified_extraction", "commercial_feed"];
const opts = (values) => values.map((v) => ({ value: v, label: humanize(v) }));
const EMPTY = { authority_id: "", source_tier: "primary_legal_instrument", acquisition_method: "official_publication",
                permanent_url: "https://", title: "", citation: "", language: "en", handoff_ref: "", internal_notes: "" };

function Warning({ children, testId }) {
  return (
    <p data-testid={testId} role="status" className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">
      <AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden="true" /><span className="min-w-0 break-words">{children}</span>
    </p>
  );
}

/** Two steps: the form, then "You are registering: … Correct?". A source can't be edited once it is registered. */
function RegisterSourceModal({ open, onClose, onDone, sources }) {
  const authorities = useReferenceList(listAuthorities, open);
  const base = useId();
  const ids = Object.fromEntries(["a", "t", "m", "u", "ti", "c", "l", "h", "n"].map((k) => [k, `${base}-${k}`]));
  const [form, setForm] = useState(EMPTY);
  const [reviewing, setReviewing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const heading = useRef(null);
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e?.target ? e.target.value : e }));
  const authority = authorities.find((a) => String(a.id) === String(form.authority_id));
  const chooseAuthority = (id) => {
    const chosen = authorities.find((a) => String(a.id) === String(id));
    setForm((f) => ({ ...f, authority_id: id, ...(isLegislature(chosen) ? { source_tier: "primary_legal_instrument" } : {}) }));
  };
  const tierNote = tierWarning(form.source_tier, form.permanent_url);
  const refNote = sameRefText(form.handoff_ref, sameRef(form.handoff_ref, sources));
  useEffect(() => { if (open) { setReviewing(false); setError(null); } }, [open]);
  useEffect(() => { if (reviewing) heading.current?.focus(); }, [reviewing]);

  const submit = async () => {
    if (!reviewing) { setError(null); setReviewing(true); return; }
    setBusy(true);
    setError(null);
    try {
      const body = { ...form, authority_id: Number(form.authority_id) };
      for (const key of ["handoff_ref", "internal_notes"]) if (!body[key]) delete body[key];
      const created = await registerSourceRevision(body);
      setForm(EMPTY);
      onDone(created);
    } catch (err) {
      setError(plainError(err, "Couldn't register the source."));
    } finally {
      setBusy(false);
    }
  };
  const warnings = (
    <>
      {tierNote && <Warning testId="tier-warning">{tierNote}</Warning>}
      {refNote && <Warning testId="ref-warning">{refNote} Register it again only for a new revision or a corrected entry.</Warning>}
    </>
  );

  return (
    <FormModal open={open} onClose={onClose} onSubmit={submit} title={reviewing ? "Check before you register" : "Register a source revision"} icon={Plus}
               busy={busy} error={errorNode(error)} submitLabel={reviewing ? "Register" : "Review"} submitIcon={reviewing ? undefined : ArrowRight} size="lg"
               description={reviewing ? ACTION_HELP.source.register : "A revision is what a rate cites. Capture its evidence before a rate relying on it can be approved."}>
      {reviewing ? (
        <div data-testid="register-review" className="space-y-3">
          <p ref={heading} tabIndex={-1} className={`break-words text-base font-semibold focus:outline-none ${STRONG}`}>
            You are registering: {[form.handoff_ref.trim(), authority?.name, humanize(form.source_tier), form.permanent_url].filter(Boolean).join(" · ")}. Correct?
          </p>
          {warnings}
          <DefinitionList rows={[
            ["Handoff ref", form.handoff_ref || "Not set"], ["Authority", authority ? `${authority.code} — ${authority.name}` : "—"],
            ["Tier", humanize(form.source_tier)], ["Acquisition method", humanize(form.acquisition_method)],
            ["Title", form.title], ["Citation", form.citation], ["Permanent URL", form.permanent_url], ["Language", form.language],
            ["Internal notes", form.internal_notes || "None"],
          ]} />
          <button type="button" className="min-h-11 rounded text-sm font-semibold text-brand-700 underline underline-offset-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 dark:text-brand-300"
                  onClick={() => setReviewing(false)}>
            Go back and correct it
          </button>
        </div>
      ) : (
        <>
          <FormGrid>
            <GuidedField label="Authority" htmlFor={ids.a} required help={FIELD_HELP.authority}>
              <Select id={ids.a} value={form.authority_id} onChange={chooseAuthority} required placeholder="Choose…"
                      options={authorities.map((a) => ({ value: a.id, label: `${a.code} — ${a.name}` }))} />
            </GuidedField>
            <GuidedField label="Handoff ref" htmlFor={ids.h} hint="For example S11." help={FIELD_HELP.handoff}>
              <input autoComplete="off" id={ids.h} className={FORM_CONTROL_CLASS} maxLength={10} value={form.handoff_ref} onChange={set("handoff_ref")} />
            </GuidedField>
            <GuidedField label="Source tier" htmlFor={ids.t} required help={FIELD_HELP.tier}>
              <Select id={ids.t} value={form.source_tier} onChange={set("source_tier")} options={opts(TIERS)} placeholder="" />
            </GuidedField>
            <GuidedField label="Acquisition method" htmlFor={ids.m} required help={FIELD_HELP.method}>
              <Select id={ids.m} value={form.acquisition_method} onChange={set("acquisition_method")} options={opts(METHODS)} placeholder="" />
            </GuidedField>
          </FormGrid>
          <GuidedField label="Permanent URL" htmlFor={ids.u} required hint="Must be a permanent https:// address." help={FIELD_HELP.url}>
            <input autoComplete="off" id={ids.u} type="url" className={FORM_CONTROL_CLASS} value={form.permanent_url} onChange={set("permanent_url")} required pattern="https://.+"
                   title="An address that starts with https://" />
          </GuidedField>
          {warnings}
          <GuidedField label="Title" htmlFor={ids.ti} required>
            <input autoComplete="off" id={ids.ti} className={FORM_CONTROL_CLASS} value={form.title} onChange={set("title")} required />
          </GuidedField>
          <GuidedField label="Citation" htmlFor={ids.c} required help={FIELD_HELP.citation}>
            <input autoComplete="off" id={ids.c} className={FORM_CONTROL_CLASS} value={form.citation} onChange={set("citation")} required />
          </GuidedField>
          <FormGrid>
            <GuidedField label="Language" htmlFor={ids.l} required help={FIELD_HELP.language}>
              <input autoComplete="off" id={ids.l} className={FORM_CONTROL_CLASS} value={form.language} onChange={set("language")} required minLength={2} maxLength={10} />
            </GuidedField>
            <GuidedField label="Internal notes" htmlFor={ids.n}>
              <input autoComplete="off" id={ids.n} className={FORM_CONTROL_CLASS} value={form.internal_notes} onChange={set("internal_notes")} />
            </GuidedField>
          </FormGrid>
        </>
      )}
    </FormModal>
  );
}

const STEPS = ["Register", "Capture evidence", "Compare SHA-256 (optional)", "Use in a rate"];
/** Which of the STEPS a source is on: its copy, the checker's comparison (which nobody has to make), then a rate. */
export const sourceStep = (s) => (s.evidence_status !== "CAPTURED" ? 1 : s.sha256_check?.matches ? 3 : 2);
function nextFor(source, step) {
  if (step === 1) return { what: "Capture the official copy below.", role: "maker" };
  if (step === 2 && source.sha256_check) return { what: "The last SHA-256 comparison did not match. Check the value and compare again, below.", role: "either" };
  if (step === 2) return { what: "Compare the file's SHA-256 with the manifest, below. This is optional: a rate can already cite this source.", role: "either" };
  return { what: "Choose it as the legal source of a rate. A different person approves that rate.", role: "maker" };
}

function RetiredNote({ source }) {
  const r = source.retirement;
  if (!r) return null;
  return (
    <div data-testid="retired-note" className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100">
      <p className="font-semibold">Retired by {r.by}{r.at ? ` · ${formatDateTime(r.at)}` : ""}</p>
      <p>Reason: {r.reason}</p>
      <p className="text-xs">It can&apos;t be used or changed. Register the source again if it is needed.</p>
    </div>
  );
}

function SourceDetail({ source, sources, user, onChanged }) {
  const base = useId();
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const captured = source.evidence_status === "CAPTURED";
  const retired = Boolean(source.retirement);
  const nameOf = usePeopleNames();
  const people = useTaxPeople();
  const navigate = useNavigate();
  const toast = useSuccessToast();
  const [justUploaded, setJustUploaded] = useState(null);
  const actions = useActions({ onDone: onChanged, toast, done: () => ["Retired. Next: register the right source.", undefined] });
  // Approving a rate that cites this source needs a Tax Publisher other than you (maker != checker).
  const approvers = people && people
    .filter((p) => p.active && (p.platform_roles || [p.platform_role]).some((r) => String(r || "").toUpperCase() === "TAX_PUBLISHER") && p.id !== user?.id)
    .map((p) => personLabel(p));
  const step = sourceStep(source);
  const capturedBy = source.reviewed_by || (source.reviewer_user_id ? nameOf(source.reviewer_user_id) : null);
  const others = sameRef(source.handoff_ref, sources, source.id);
  const focus = (id) => { const el = document.getElementById(id); el?.scrollIntoView?.({ block: "center" }); el?.focus(); return el; };

  return (
    <GuideLayout footerTestId="source-footer">
      <GuideBar cards={STEP_CARDS.source} error={actions.error} testId="source-actions" steps={STEPS} current={step} label="Steps for this source" ended={retired} version={source} user={user}
        skipped={step > 2 && !source.sha256_check ? [2] : []}
        done={{ 0: { at: source.created_at }, 1: { by: capturedBy, at: source.retrieved_at }, 2: step > 2 ? source.sha256_check : null }}
        next={retired ? null : nextFor(source, step)} busyKey={actions.busy}
        actions={retired ? [] : withHelp("source", [
          { key: "retire", label: "Retire (no evidence yet)", hidden: !canWrite || captured, onClick: () => actions.ask("retire") },
          { key: "choose", label: "Choose the official copy", variant: "primary", hidden: !canWrite || captured, help: "Opens the file picker. Nothing is uploaded until you confirm.",
            onClick: () => focus(`${base}-file`)?.click() },
          { key: "goto-compare", label: "Go to the comparison", variant: "primary", hidden: step !== 2, help: "Takes you to the SHA-256 box below.", onClick: () => focus(`${base}-sha`) },
          { key: "rates", label: "Go to Rates", variant: "primary", hidden: step !== 3 || !canWrite, help: "Opens Rates and change review, where a rate can cite this source.",
            onClick: () => navigate("/super-admin/tax/rates") },
        ])} />
      <RetiredNote source={source} />
      {!retired && others.length > 0 && <Warning testId="ref-warning">{sameRefText(source.handoff_ref, others)}</Warning>}
      {canWrite && !captured && !retired && (
        <EvidenceCapture revision={source} inputId={`${base}-file`}
                         onDone={(updated, name) => { setJustUploaded(name); onChanged(updated);
                           toast.show("Evidence captured. Next: Choose this source in a rate. Who: a Tax Reviewer.", { to: "/super-admin/tax/rates", label: "Go to Rates" }); }} />
      )}
      {captured && <EvidenceCaptured revision={source} approvers={approvers} fileName={source.artifact_filename || justUploaded} capturedBy={capturedBy} />}
      {captured && <ShaCompare revision={source} inputId={`${base}-sha`} onCompared={onChanged} />}
      <details open={!canWrite || captured || retired} className="group">
        <summary className={`cursor-pointer text-sm font-bold ${STRONG}`}>Source details</summary>
        <div className="mt-3">
          <DefinitionList rows={[
            ["Authority", source.authority], ["Handoff ref", source.handoff_ref],
            ["Tier", humanize(source.source_tier)], ["Acquisition", humanize(source.acquisition_method)],
            ["Permanent URL", <a key="u" href={source.permanent_url} target="_blank" rel="noreferrer" className="break-all text-brand-700 underline dark:text-brand-300">{source.permanent_url}</a>],
            ["Citation", source.citation], ["Language", source.language],
            ["Evidence", <TaxStatusBadge key="e" status={source.evidence_status} />],
            // Recorded with the evidence: hidden until then instead of a confusing "Unknown".
            captured && ["Redistribution", humanize(source.redistribution_permission)],
            captured && ["SHA-256 (server)", <code key="s" className="break-all text-xs">{source.sha256}</code>],
            captured && ["Captured", formatDateTime(source.retrieved_at)],
            captured && ["Captured file", [source.artifact_filename, source.artifact_media_type, exactBytes(source.artifact_size_bytes)].filter(Boolean).join(" · ")],
            captured && ["Captured by", capturedBy],
            ["Registered", formatDateTime(source.created_at)],
            ["Internal notes", source.internal_notes],
          ]} />
        </div>
      </details>
      {captured && (
        <p className={`text-sm ${MUTED}`}>To withdraw a source, register a new revision and capture it with redistribution Denied.</p>
      )}
      <EvidenceExport noun="source" filename={`tax-evidence-source-${source.id}`}
                      fetchBundle={(format) => getEvidenceBundle("source_revision", source.id, format)} />
      <ReasonModal {...actions.dialog} help={{ staff: true, action: "request", type: "source_retire", ids: [source.id] }} busy={false} minLength={DECISION_REASON_MIN} item={`#${source.id} · ${[source.handoff_ref, source.title].filter(Boolean).join(" · ")}`} title="Retire this source" submitLabel="Retire"
                   description={ACTION_HELP.source.retire} onCancel={actions.stopAsking}
                   onSubmit={(reason) => { actions.stopAsking(); actions.act("retire", () => retireSource(source.id, reason), reason); }} />
      {toast.element}
    </GuideLayout>
  );
}

const statusOf = (r) => (r.retirement ? "RETIRED" : r.evidence_status);

export default function SourceRegisterScreen({ user }) {
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const list = useCursorList(({ cursor }) => listSourceRevisions({ cursor }), [], { all: true });
  const [registering, setRegistering] = useState(false);
  const [comparing, setComparing] = useState(false);          // item 238
  const [open, setOpen] = useState(null);
  const [showRetired, setShowRetired] = useState(false);
  const [country, setCountry] = useCountryChoice();
  const toast = useSuccessToast();
  // Opened from a rate's "Source" link: /super-admin/tax/sources?source=<id>.
  const [params, setParams] = useSearchParams();
  const wanted = params.get("source");
  const closeDetail = () => { setOpen(null); if (wanted) setParams({}, { replace: true }); };
  useEffect(() => {
    if (!wanted || open) return;
    const hit = list.items.find((r) => String(r.id) === String(wanted));
    if (hit) setOpen(hit);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wanted, list.items]);

  const retiredCount = list.items.filter((r) => r.retirement).length;
  const tools = useListTools({
    items: showRetired ? list.items : list.items.filter((r) => !r.retirement), noun: "sources", country, setCountry, countryOf: (r) => r.country_code, statusOf,
    searchText: (r) => `#${r.id} ${r.handoff_ref || ""} ${r.title} ${r.authority || ""} ${humanize(r.source_tier)} ${r.citation || ""}`,
    needsMe: (r) => canWrite && !r.retirement && r.evidence_status !== "CAPTURED",
    more: (
      <label className={`flex min-h-[2.75rem] items-center gap-2 whitespace-nowrap text-sm ${STRONG}`}>
        <input type="checkbox" className="h-4 w-4" checked={showRetired} onChange={(e) => setShowRetired(e.target.checked)} />
        Show retired{retiredCount ? ` (${retiredCount})` : ""}
      </label>
    ),
  });

  const columns = [
    { key: "title", label: "Title", heading: true, sort: "text", render: (r) => {
      const others = r.retirement ? [] : sameRef(r.handoff_ref, list.items, r.id);
      return (
        <span className="block min-w-[11rem] max-w-[26rem] whitespace-normal break-words">
          <span className="font-semibold">{r.title}</span>
          <span className={`block text-xs ${MUTED}`}>#{r.id}{r.redistribution_permission && r.evidence_status === "CAPTURED" ? ` · Redistribution ${humanize(r.redistribution_permission).toLowerCase()}` : ""}</span>
          {others.length > 0 && (
            <span data-testid="duplicate-ref" className="mt-0.5 flex items-start gap-1 text-xs font-semibold text-amber-800 dark:text-amber-200">
              <Copy size={13} className="mt-0.5 shrink-0" aria-hidden="true" />{r.handoff_ref} is also used by {others.map((o) => `#${o.id}`).join(", ")}
            </span>
          )}
        </span>
      );
    } },
    { key: "country", label: "Country", sort: "text", sortValue: (r) => countryName(r.country_code), render: (r) => <CountryCell code={r.country_code} /> },
    { key: "authority", label: "Authority", low: true, sort: "text" },
    { key: "handoff_ref", label: "Ref", nowrap: true, sort: "text", render: (r) => r.handoff_ref || <span className={MUTED}>Not set</span> },
    { key: "source_tier", label: "Tier", low: true, sort: "text", sortValue: (r) => humanize(r.source_tier), render: (r) => humanize(r.source_tier) },
    { key: "evidence_status", label: "Evidence", sort: "status", sortValue: statusOf, render: (r) => <TaxStatusBadge status={statusOf(r)} /> },
    { key: "retrieved_at", label: "Captured", nowrap: true, sort: "date", render: (r) => (r.retrieved_at ? formatShortDate(r.retrieved_at) : <span className={MUTED}>Not yet</span>) },
    { key: "created_at", label: "Registered", low: true, nowrap: true, sort: "date", render: (r) => formatShortDate(r.created_at) },
  ];

  return (
    <section className={PANEL} aria-labelledby="sources-title">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 max-w-2xl">
          <h2 id="sources-title" className={`text-lg font-bold ${STRONG}`}>Source register</h2>
          <p className={`text-sm ${MUTED}`}>Legal sources behind every rate. A source without captured evidence cannot back an approved rate.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {(canWrite || canApproveTaxRegistry(platformRolesOf(user))) && <Button size="sm" className="max-sm:min-h-11" title="Compares a list of hashes with the captured evidence. Changes nothing." onClick={() => setComparing(true)}>Compare with manifest</Button>}
          {canWrite && <Button variant="primary" size="sm" icon={Plus} className="max-sm:min-h-11" title={ACTION_HELP.source.register} onClick={() => setRegistering(true)}>Register source</Button>}
        </div>
      </div>
      <InlineError message={list.error} />
      {tools.toolbar}
      <TaxTable caption="Source revisions" sortName="sources" columns={columns} rows={tools.rows} onOpen={setOpen} cards dim={(r) => Boolean(r.retirement)}
                empty={list.loading ? "Loading…" : tools.active ? "No sources match these filters." : "No source revisions yet."} />
      <LoadMore list={list} noun="sources" />

      {comparing && <ManifestCompare onClose={() => setComparing(false)} />}
      <RegisterSourceModal open={registering} onClose={() => setRegistering(false)} sources={list.items}
                           onDone={(created) => { setRegistering(false); list.reload(); setOpen(created);
                             toast.show("Registered. Next: Capture evidence. Who: a Tax Reviewer."); }} />
      <DetailModal open={Boolean(open)} onClose={closeDetail} size="drawer" title={open ? `Source #${open.id}: ${open.title}` : ""}>
        {open && <SourceDetail key={open.id} source={open} sources={list.items} user={user} onChanged={(updated) => { setOpen(updated); list.reload(); }} />}
        {toast.element}
      </DetailModal>
    </section>
  );
}
