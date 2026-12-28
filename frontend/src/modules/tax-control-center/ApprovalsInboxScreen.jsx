import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";

import { Button, FormModal, Select } from "../../components/billing-ui";
import {
  approveInboxItem, fetchAllPages, getStagedRate, getStagedRateComparison, listApprovalsHistory, listApprovalsInbox, listMarketAvailability,
  listRulePacks, listTaxCodeSets,
} from "./taxRegistryService";
import {
  DECISION_REASON_MIN, DefinitionList, InlineError, LoadMore, MUTED, PANEL, ReasonModal, STRONG,
  TaxStatusBadge, ValidationList, formatDateTime, formatShortDateTime, humanize, useCursorList,
  usePeopleNames, useStepUp,
} from "./shared";
import { CodesTable, RemovedWarning, SetComparison } from "./TaxCodesScreen";
import { AvailabilityFacts, GateList } from "./MarketAvailabilityScreen";
import { CodeHash } from "./RulePackDetail";
import { MarketList, inForceText } from "./rulePackLabels";
import { RegressionPanel } from "./RegressionPanel";
import { RetroPreviewPanel } from "./RetroScreens";
import { formatRate } from "../../utils/rateFormat";

/* P8 Approvals inbox (B1): every platform change IN_APPROVAL. can_approve /
 * reason_if_not come from the backend for the current user; a disabled
 * button shows that reason as text.
 * 28 Dec 2026, item 50: nothing is approved from the list. Every kind opens its review first (what is inside, against what
 * is published), and only then asks for the reason and the approval. */

const KINDS = [
  { value: "staged_rate", label: "Rates", section: "rates" },
  { value: "market_availability", label: "Market availability", section: "availability" },
  { value: "rule_pack", label: "Rule packs", section: "rule-packs" },
  { value: "tax_code_set", label: "Tax-code sets", section: "tax-codes" },
  { value: "activation_cancel", label: "Activation cancellations", section: null },
  { value: "rollback", label: "Emergency rollbacks", section: null },
];

/** Tax changes whose approval needs a reason (at least 10 characters; the backend says 400). For the two emergency kinds
 *  the reason is optional. */
export const REVIEWED_KINDS = ["staged_rate", "market_availability", "rule_pack", "tax_code_set"];
const PANEL_KIND = { staged_rate: "rate", rule_pack: "rule_pack" };    // kinds with a regression run and retro preview

/** What the approver checks before approving: the proposal, its source and evidence, the checks, the maker's reason. */
export function InboxReview({ item, user }) {
  const [rate, setRate] = useState(null);
  const [cmp, setCmp] = useState(null);
  const [codeSet, setCodeSet] = useState(null);
  const [published, setPublished] = useState(null);
  const [version, setVersion] = useState(null);               // the market availability or rule-pack version
  const [error, setError] = useState(null);
  useEffect(() => {
    if (item.kind !== "staged_rate") return undefined;
    let cancelled = false;
    Promise.all([getStagedRate(item.id), getStagedRateComparison(item.id)])
      .then(([r, c]) => { if (!cancelled) { setRate(r); setCmp(c); } })
      .catch((err) => { if (!cancelled) setError(err?.message || "Couldn't load the proposal."); });
    return () => { cancelled = true; };
  }, [item.kind, item.id]);
  useEffect(() => {
    if (item.kind !== "tax_code_set") return undefined;
    let cancelled = false;
    fetchAllPages(listTaxCodeSets)
      .then((sets) => {
        const found = sets.find((s) => s.id === item.id);
        if (cancelled) return;
        if (!found) { setError("Couldn't find this tax-code set."); return; }
        setPublished(sets.find((s) => s.code === found.code && s.status === "ACTIVE") || null);
        setCodeSet(found);
      })
      .catch((err) => { if (!cancelled) setError(err?.message || "Couldn't load the tax codes."); });
    return () => { cancelled = true; };
  }, [item.kind, item.id]);
  useEffect(() => {
    const list = { market_availability: listMarketAvailability, rule_pack: listRulePacks }[item.kind];
    if (!list) return undefined;
    let cancelled = false;
    fetchAllPages(list)
      .then((rows) => {
        const found = rows.find((r) => r.id === item.id);
        if (cancelled) return;
        if (found) setVersion(found); else setError("Couldn't find this version. Open its own page to check it.");
      })
      .catch((err) => { if (!cancelled) setError(err?.message || "Couldn't load the details."); });
    return () => { cancelled = true; };
  }, [item.kind, item.id]);
  const source = cmp?.source;
  const pack = item.kind === "rule_pack" ? version : null;
  const report = pack?.golden_test_report;
  return (
    <div className="space-y-3" data-testid="inbox-review">
      <InlineError message={error} />
      {item.kind === "staged_rate" && !rate && !error && <p className={`text-sm ${MUTED}`}>Loading the proposal…</p>}
      {item.kind === "tax_code_set" && !codeSet && !error && <p className={`text-sm ${MUTED}`}>Loading the tax codes…</p>}
      {["market_availability", "rule_pack"].includes(item.kind) && !version && !error && <p className={`text-sm ${MUTED}`}>Loading the details…</p>}
      {codeSet && <SetComparison set={codeSet} published={published} />}
      {codeSet && <CodesTable set={codeSet} />}
      {version && item.kind === "market_availability" && <><AvailabilityFacts version={version} /><GateList version={version} /></>}
      {pack && (
        <DefinitionList rows={[
          ["Pack", `${pack.code} v${pack.version}`], ["Markets", <MarketList key="m" markets={pack.markets} />],
          ["In force for tax dates", inForceText(pack)], ["Code hash", <CodeHash key="h" hash={pack.code_hash} />],
          ["Golden tests", report ? `${report.passed} passed, ${report.failed} failed at ${report.commit}` : "Not attached"],
          ["Notes", pack.notes || "None"],
        ]} />
      )}
      {codeSet?.notes && <p className={`text-sm ${STRONG}`}><strong>Notes:</strong> {codeSet.notes}</p>}
      {rate && (
        <DefinitionList rows={[
          ["Rate", formatRate(rate.rate_percent)],
          cmp?.component && ["Where", `${cmp.component.jurisdiction_name} (${cmp.component.jurisdiction_code}) · ${cmp.component.code}`],
          ["Tax code", `${rate.tax_code} · ${rate.product_scope}`],
          ["Valid from", rate.valid_from || "Not set"], ["Valid to", rate.valid_to || "Open-ended"],
          ["Source", source ? `${source.handoff_ref ? `${source.handoff_ref} · ` : ""}${source.title}` : "Not set"],
          ["Evidence", source ? humanize(source.evidence_status) : "No source"],
          cmp?.superseded && ["Replaces", `Version #${cmp.superseded.id} at ${formatRate(cmp.superseded.rate_percent)}`],
        ]} />
      )}
      {cmp && (
        <>
          <ValidationList title="Errors" items={cmp.errors} />
          <ValidationList title="Conflicts" items={cmp.conflicts} />
          <ValidationList title="Warnings" items={cmp.warnings} tone="amber" />
        </>
      )}
      <p className={`text-sm ${STRONG}`}><strong>Maker's reason:</strong> {item.reason || "None given"}</p>
      {PANEL_KIND[item.kind] && (
        <>
          <RegressionPanel kind={PANEL_KIND[item.kind]} id={item.id} user={user} />
          <RetroPreviewPanel kind={PANEL_KIND[item.kind]} id={item.id} user={user} />
        </>
      )}
    </div>
  );
}

/** "ZB-TC v2", "Market availability #3": the start of the row's text; the title for kinds that have no summary. */
const itemName = (item) => (item.summary ? item.summary.split(" · ")[0] : item.title);

/** The review, then the approval: the reason and the Approve button appear only after the content was shown. */
function ReviewAndApprove({ item, user, onCancel, onApprove }) {
  const [confirming, setConfirming] = useState(false);
  const what = item.summary || item.title;
  const optional = !REVIEWED_KINDS.includes(item.kind);
  if (!confirming) {
    return (
      <FormModal open onClose={onCancel} onSubmit={() => setConfirming(true)} title={`Review: ${itemName(item)}`} submitLabel="Continue to approve"
                 submitIcon={ArrowRight} size="lg"
                 description="Check what this changes. The next step asks for your reason; nothing is approved yet.">
        <p className={`text-sm font-semibold ${STRONG}`}>{what}</p>
        <InboxReview item={item} user={user} />
      </FormModal>
    );
  }
  return (
    <ReasonModal open busy={false} error={null} minLength={DECISION_REASON_MIN} optional={optional} title={`Approve: ${itemName(item)}`}
                 submitLabel="Approve"
                 description={item.kind === "rollback" ? "Approving applies the rollback at once. It needs MFA."
                   : "Approving needs MFA. A second step on its own page publishes it."}
                 onCancel={onCancel} onSubmit={onApprove}>
      <p className={`text-sm font-semibold ${STRONG}`}>{what}</p>
      <RemovedWarning codes={item.changes?.removed} />
      <button type="button" className="text-sm font-semibold text-brand-700 underline underline-offset-2 dark:text-brand-300"
              onClick={() => setConfirming(false)}>
        Back to the review
      </button>
      {/* No reason is asked for here, so a double click on Continue must not approve. */}
      {optional && (
        <label className={`flex items-start gap-2 text-sm ${STRONG}`}>
          <input type="checkbox" required className="mt-0.5 h-4 w-4 shrink-0" /> I checked what this changes
        </label>
      )}
    </ReasonModal>
  );
}

/* 24 Dec 2026 (item 19): the decided history. Commit a98035b added one to the tenant Finance Approvals page
 * (/approvals); this inbox (platform tax changes) had none. One row per decision, newest first. */
function DecidedList({ kind }) {
  const list = useCursorList(({ cursor }) => listApprovalsHistory({ kind: kind || undefined, cursor }), [kind]);
  return (
    <>
      <InlineError message={list.error} />
      {list.items.length === 0 && !list.loading ? (
        <p className={`py-6 text-center text-sm ${MUTED}`}>No decisions yet.</p>
      ) : (
        <ul className="divide-y divide-slate-100 dark:divide-slate-800" aria-label="Decided changes">
          {list.items.map((e) => {
            const meta = KINDS.find((k) => k.value === e.kind);
            return (
              <li key={`${e.kind}-${e.id}-${e.outcome}`} className="space-y-1 py-3" data-testid="decided-item">
                <div className="flex flex-wrap items-center gap-2">
                  <TaxStatusBadge status={e.outcome} />
                  {e.value && <span className={`text-base font-bold ${STRONG}`}>{e.value}</span>}
                  <span className={`font-semibold ${STRONG}`}>{e.title}</span>
                </div>
                <p className={`text-xs ${MUTED}`}>
                  {meta?.label || humanize(e.kind)} #{e.id} · {humanize(e.outcome)} by{" "}
                  <span className={STRONG}>{e.decided_by_label || "an unknown account"}</span> · {formatShortDateTime(e.decided_at)}
                  {e.submitted_by_label ? ` · submitted by ${e.submitted_by_label}` : ""}
                </p>
                <p className="text-sm">
                  {e.reason ? <><span className={MUTED}>Reason:</span> <span className={STRONG}>{e.reason}</span></>
                    : <span className={MUTED}>No reason recorded (decided before reasons were required).</span>}
                </p>
                {e.proposal_reason && <p className={`text-xs ${MUTED}`}>Proposed because: {e.proposal_reason}</p>}
              </li>
            );
          })}
        </ul>
      )}
      <LoadMore list={list} noun="decisions" />
    </>
  );
}

const TABS = [{ key: "waiting", label: "Waiting" }, { key: "decided", label: "Decided" }];

export default function ApprovalsInboxScreen({ user }) {
  const [kind, setKind] = useState("");
  const [tab, setTab] = useState("waiting");
  const list = useCursorList(({ cursor }) => listApprovalsInbox({ kind: kind || undefined, cursor }), [kind]);
  const stepUp = useStepUp();
  const nameOf = usePeopleNames();
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [reviewing, setReviewing] = useState(null);

  const approve = async (item, reason) => {
    setBusy(`${item.kind}-${item.id}`);
    setError(null);
    setNotice(null);
    try {
      const result = await stepUp.run((body) => approveInboxItem(item.kind, item.id, reason ? { reason, ...body } : body));
      if (result) {
        setNotice(item.kind === "activation_cancel" ? `Approved: ${item.title}. The version is back to Approved.`
          : item.kind === "rollback" ? `Applied: ${item.title}.`
            : `Approved: ${itemName(item)}. Publish it from its screen.`);
        list.reload();
      }
    } catch (err) {
      setError(err?.message || "Approval failed.");
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className={PANEL} aria-labelledby="inbox-title">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="inbox-title" className={`text-lg font-bold ${STRONG}`}>Approvals inbox</h2>
          <p className={`text-sm ${MUTED}`}>
            {tab === "waiting" ? "Oldest submission first. Items you prepared or submitted are read-only for you."
              : "Every decision, newest first: the outcome, who decided, when and why."}
          </p>
        </div>
        <label className="w-56 text-sm">
          <span className={`mb-1 block text-xs font-semibold uppercase tracking-wider ${MUTED}`}>Kind</span>
          <Select value={kind} onChange={setKind} options={KINDS} placeholder="All kinds" aria-label="Filter by kind" />
        </label>
      </div>
      <div role="tablist" aria-label="Approvals" className="mb-4 inline-flex rounded-xl border border-slate-200 p-1 dark:border-slate-700">
        {TABS.map((t) => (
          <button key={t.key} type="button" role="tab" id={`inbox-tab-${t.key}`} aria-selected={tab === t.key}
            aria-controls={`inbox-panel-${t.key}`} onClick={() => setTab(t.key)}
            className={`rounded-lg px-4 py-1.5 text-sm font-semibold ${tab === t.key
              ? "bg-brand-600 text-white" : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-white/10"}`}>
            {t.label}{t.key === "waiting" && !list.loading ? ` (${list.items.length}${list.hasMore ? "+" : ""})` : ""}
          </button>
        ))}
      </div>
      {tab === "decided" ? (
        <div role="tabpanel" id="inbox-panel-decided" aria-labelledby="inbox-tab-decided"><DecidedList kind={kind} /></div>
      ) : (
      <div role="tabpanel" id="inbox-panel-waiting" aria-labelledby="inbox-tab-waiting">
      <InlineError message={error || list.error} />
      {notice && <p role="status" className="mb-3 text-sm font-medium text-emerald-800 dark:text-emerald-200">{notice}</p>}
      {list.items.length === 0 && !list.loading ? (
        <p className={`py-6 text-center text-sm ${MUTED}`}>Nothing is waiting for approval.</p>
      ) : (
        <ul className="divide-y divide-slate-100 dark:divide-slate-800">
          {list.items.map((item) => {
            const meta = KINDS.find((k) => k.value === item.kind);
            const key = `${item.kind}-${item.id}`;
            return (
              <li key={key} className="flex flex-wrap items-start justify-between gap-3 py-3">
                <div className="min-w-0">
                  <p className={`break-words font-semibold ${STRONG}`} data-testid="inbox-row-title">{item.summary || item.title}</p>
                  <RemovedWarning codes={item.changes?.removed} />
                  <p className={`text-xs ${MUTED}`}>
                    {meta?.label || humanize(item.kind)} #{item.id} · submitted by {nameOf(item.submitted_by)} ·{" "}
                    {formatDateTime(item.submitted_at)}
                  </p>
                  {item.reason && <p className={`text-xs ${STRONG}`}>Reason: {item.reason}</p>}
                  {!item.can_approve && (
                    <p id={`why-${key}`} className={`mt-1 text-xs ${MUTED}`}>
                      <strong>Approve unavailable:</strong> {item.reason_if_not}
                    </p>
                  )}
                </div>
                <div className="flex shrink-0 flex-wrap items-end gap-2">
                  {meta?.section && (
                    <Link to={`/super-admin/tax/${meta.section}`} className="inline-flex items-center rounded-lg px-3 py-1.5 text-sm font-semibold text-brand-700 underline underline-offset-2 dark:text-brand-300">
                      Open page<span className="sr-only"> of {meta.label}</span>
                    </Link>
                  )}
                  <Button
                    size="sm"
                    variant="primary"
                    disabled={!item.can_approve}
                    loading={busy === key}
                    aria-describedby={item.can_approve ? undefined : `why-${key}`}
                    onClick={() => setReviewing(item)}
                  >
                    Review and approve<span className="sr-only">: {itemName(item)}</span>
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      <LoadMore list={list} noun="items" />
      </div>
      )}
      {reviewing && (
        <ReviewAndApprove key={`${reviewing.kind}-${reviewing.id}`} item={reviewing} user={user} onCancel={() => setReviewing(null)}
                          onApprove={(reason) => { const item = reviewing; setReviewing(null); approve(item, reason); }} />
      )}
      {stepUp.modal}
    </section>
  );
}
