import { useEffect, useId, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Plus } from "lucide-react";

import { Button, Field, FORM_CONTROL_CLASS, FormGrid, FormModal, Select } from "../../components/billing-ui";
import { canWriteTaxRegistry } from "./access";
import {
  getEvidenceBundle, listAuthorities, listSourceRevisions, registerSourceRevision,
} from "./taxRegistryService";
import EvidenceCapture, { EvidenceCaptured } from "./EvidenceCapture";
import {
  CountryCell, CountryFilter, DefinitionList, DetailModal, EvidenceExport, InlineError, LoadMore, MUTED, PANEL, STRONG,
  TaxStatusBadge, TaxTable, formatDateTime, humanize, personLabel, useCursorList, usePeopleNames, useReferenceList,
  useTaxPeople, errorNode } from "./shared";

import { platformRolesOf } from "../../config/roles";
/* P2 Source register: legal source revisions per authority and handoff ref,
 * registration, and evidence capture (upload; the server computes the
 * SHA-256 and records the redistribution permission). Evidence is
 * write-once on the backend. */

// Values are the API enum values (lower case); the labels come from humanize.
const TIERS = ["primary_legal_instrument", "official_dataset", "official_guidance", "licensed_provider", "secondary_commentary"];
const METHODS = ["official_api", "official_publication", "manual_verified_extraction", "commercial_feed"];
const opts = (values) => values.map((v) => ({ value: v, label: humanize(v) }));

function RegisterSourceModal({ open, onClose, onDone }) {
  const authorities = useReferenceList(listAuthorities, open);
  const base = useId();
  const ids = Object.fromEntries(["a", "t", "m", "u", "ti", "c", "l", "h", "n"].map((k) => [k, `${base}-${k}`]));
  const empty = { authority_id: "", source_tier: "primary_legal_instrument", acquisition_method: "official_publication",
                  permanent_url: "https://", title: "", citation: "", language: "en", handoff_ref: "", internal_notes: "" };
  const [form, setForm] = useState(empty);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e?.target ? e.target.value : e }));

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const body = { ...form, authority_id: Number(form.authority_id) };
      for (const key of ["handoff_ref", "internal_notes"]) if (!body[key]) delete body[key];
      const created = await registerSourceRevision(body);
      setForm(empty);
      onDone(created);
    } catch (err) {
      setError(err?.message || "Couldn't register the source.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <FormModal open={open} onClose={onClose} onSubmit={submit} title="Register a source revision" icon={Plus}
               busy={busy} error={errorNode(error)} submitLabel="Register" size="lg"
               description="A revision is what a rate cites. Capture its evidence before a rate relying on it can be approved.">
      <FormGrid>
        <Field label="Authority" htmlFor={ids.a} required>
          <Select id={ids.a} value={form.authority_id} onChange={set("authority_id")} required placeholder="Choose…"
                  options={authorities.map((a) => ({ value: a.id, label: `${a.code} — ${a.name}` }))} />
        </Field>
        <Field label="Handoff ref" htmlFor={ids.h} hint="For example S11.">
          <input id={ids.h} className={FORM_CONTROL_CLASS} maxLength={10} value={form.handoff_ref} onChange={set("handoff_ref")} />
        </Field>
        <Field label="Source tier" htmlFor={ids.t} required>
          <Select id={ids.t} value={form.source_tier} onChange={set("source_tier")} options={opts(TIERS)} placeholder="" />
        </Field>
        <Field label="Acquisition method" htmlFor={ids.m} required>
          <Select id={ids.m} value={form.acquisition_method} onChange={set("acquisition_method")} options={opts(METHODS)} placeholder="" />
        </Field>
      </FormGrid>
      <Field label="Permanent URL" htmlFor={ids.u} required hint="Must be a permanent https:// address.">
        <input id={ids.u} type="url" className={FORM_CONTROL_CLASS} value={form.permanent_url} onChange={set("permanent_url")} required />
      </Field>
      <Field label="Title" htmlFor={ids.ti} required>
        <input id={ids.ti} className={FORM_CONTROL_CLASS} value={form.title} onChange={set("title")} required />
      </Field>
      <Field label="Citation" htmlFor={ids.c} required>
        <input id={ids.c} className={FORM_CONTROL_CLASS} value={form.citation} onChange={set("citation")} required />
      </Field>
      <FormGrid>
        <Field label="Language" htmlFor={ids.l} required>
          <input id={ids.l} className={FORM_CONTROL_CLASS} value={form.language} onChange={set("language")} required minLength={2} maxLength={10} />
        </Field>
        <Field label="Internal notes" htmlFor={ids.n}>
          <input id={ids.n} className={FORM_CONTROL_CLASS} value={form.internal_notes} onChange={set("internal_notes")} />
        </Field>
      </FormGrid>
    </FormModal>
  );
}

export default function SourceRegisterScreen({ user }) {
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const list = useCursorList(({ cursor }) => listSourceRevisions({ cursor }), []);
  const [registering, setRegistering] = useState(false);
  const [open, setOpen] = useState(null);
  const nameOf = usePeopleNames();
  const people = useTaxPeople();
  const [capturedFile, setCapturedFile] = useState(null);     // { id, name } of the file just uploaded
  const captured = open?.evidence_status === "CAPTURED";
  // Approving a rate that cites this source needs a Tax Publisher other than you (maker != checker).
  const approvers = people && people
    .filter((p) => p.active && String(p.platform_role || "").toUpperCase() === "TAX_PUBLISHER" && p.id !== user?.id)
    .map((p) => personLabel(p));
  const closeDetail = () => { setOpen(null); setCapturedFile(null); if (params.get("source")) setParams({}, { replace: true }); };
  const [country, setCountry] = useState("");
  const filterId = useId();
  const rows = useMemo(() => list.items.filter((r) => !country || r.country_code === country), [list.items, country]);
  // Opened from a rate's "Source" link: /super-admin/tax/sources?source=<id>.
  const [params, setParams] = useSearchParams();
  const wanted = params.get("source");
  useEffect(() => {
    if (!wanted || open) return;
    const hit = list.items.find((r) => String(r.id) === String(wanted));
    if (hit) setOpen(hit);
    else if (list.hasMore && !list.loading) list.loadMore?.();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wanted, list.items, list.hasMore, list.loading]);

  const columns = [
    { key: "id", label: "#" },
    { key: "country", label: "Country", render: (r) => <CountryCell code={r.country_code} /> },
    { key: "authority", label: "Authority" },
    { key: "handoff_ref", label: "Ref" },
    { key: "title", label: "Title" },
    { key: "source_tier", label: "Tier", render: (r) => humanize(r.source_tier) },
    { key: "evidence_status", label: "Evidence", render: (r) => <TaxStatusBadge status={r.evidence_status} /> },
    // Not meaningful until evidence is captured (it is recorded with the evidence).
    { key: "redistribution_permission", label: "Redistribution",
      render: (r) => (r.evidence_status === "CAPTURED" ? humanize(r.redistribution_permission) : "—") },
  ];

  return (
    <section className={PANEL} aria-labelledby="sources-title">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="sources-title" className={`text-lg font-bold ${STRONG}`}>Source register</h2>
          <p className={`text-sm ${MUTED}`}>Legal sources behind every rate. A source without captured evidence cannot back an approved rate.</p>
        </div>
        <div className="flex flex-wrap items-end gap-2">
          <CountryFilter id={filterId} value={country} onChange={setCountry} codes={list.items.map((r) => r.country_code)} />
          {canWrite && <Button variant="primary" size="sm" icon={Plus} onClick={() => setRegistering(true)}>Register source</Button>}
        </div>
      </div>
      <InlineError message={list.error} />
      <TaxTable caption="Source revisions" columns={columns} rows={rows} onOpen={setOpen}
                empty={country ? "No sources for this country (in the rows loaded)." : "No source revisions yet."} />
      <LoadMore list={list} noun="sources" />

      <RegisterSourceModal open={registering} onClose={() => setRegistering(false)}
                           onDone={() => { setRegistering(false); list.reload(); }} />
      <DetailModal open={Boolean(open)} onClose={closeDetail} title={open ? `Source #${open.id}: ${open.title}` : ""}>
        {open && (
          <>
            {canWrite && !captured && (
              <EvidenceCapture key={open.id} revision={open}
                               onDone={(updated, fileName) => { setCapturedFile({ id: updated.id, name: fileName }); setOpen(updated); list.reload(); }} />
            )}
            {captured && (
              <EvidenceCaptured revision={open} approvers={approvers}
                                fileName={capturedFile?.id === open.id ? capturedFile.name : null}
                                capturedBy={open.reviewed_by || (open.reviewer_user_id ? nameOf(open.reviewer_user_id) : null)} />
            )}
            {!canWrite && !captured && (
              <p className={`text-sm ${MUTED}`}>Evidence isn't captured yet. A Tax Reviewer captures it.</p>
            )}
            <details open={!canWrite || captured} className="group">
              <summary className={`cursor-pointer text-sm font-bold ${STRONG}`}>Source details</summary>
              <div className="mt-3">
                <DefinitionList rows={[
                  ["Authority", open.authority], ["Handoff ref", open.handoff_ref],
                  ["Tier", humanize(open.source_tier)], ["Acquisition", humanize(open.acquisition_method)],
                  ["Permanent URL", <a key="u" href={open.permanent_url} target="_blank" rel="noreferrer" className="break-all text-brand-700 underline dark:text-brand-300">{open.permanent_url}</a>],
                  ["Citation", open.citation], ["Language", open.language],
                  ["Evidence", <TaxStatusBadge key="e" status={open.evidence_status} />],
                  // Recorded with the evidence: hidden until then instead of a confusing "Unknown".
                  captured && ["Redistribution", humanize(open.redistribution_permission)],
                  captured && ["SHA-256 (server)", <code key="s" className="break-all text-xs">{open.sha256}</code>],
                  captured && ["Captured", formatDateTime(open.retrieved_at)],
                  captured && ["Artifact", open.artifact_media_type ? `${open.artifact_media_type}, ${open.artifact_size_bytes} bytes` : "—"],
                  captured && ["Captured by", open.reviewed_by || (open.reviewer_user_id ? nameOf(open.reviewer_user_id) : null)],
                  ["Registered", formatDateTime(open.created_at)],
                  ["Internal notes", open.internal_notes],
                ]} />
              </div>
            </details>
            {captured && (
              <p className={`text-sm ${MUTED}`}>To withdraw a source, register a new revision and capture it with redistribution Denied.</p>
            )}
            <EvidenceExport noun="source" filename={`tax-evidence-source-${open.id}`}
                            fetchBundle={(format) => getEvidenceBundle("source_revision", open.id, format)} />
          </>
        )}
      </DetailModal>
    </section>
  );
}
