import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AlertTriangle, ArrowRight } from "lucide-react";

import { Button, Modal, Select } from "../../components/billing-ui";
import {
  approveInboxItem, fetchAllPages, getStagedRate, getStagedRateComparison, listApprovalsHistory, listApprovalsInbox, listMarketAvailability,
  listRulePacks, listTaxCodeSets, rejectInboxItem,
} from "./taxRegistryService";
import {
  CountryCell, CountryFlag, DECISION_REASON_MIN, DefinitionList, DialogItem, InlineError, LoadMore, MUTED, PANEL, ReasonModal, ResultSummary, STRONG,
  TaxStatusBadge, TaxTable, ValidationList, countryName, formatShortDate, formatShortDateTime, humanize, statusText, useCursorList,
  usePeopleNames, useStepUp, useSuccessToast,
} from "./shared";
import { ACTION_HELP, ButtonHelp, REJECT_START, plainError, useCountryChoice, useListTools } from "./guide";
import { MarketPartWarning } from "./separation";
import { MarketBatch, marketGroups } from "./MarketBatch";
import { actionsChanged } from "../../service/myActionsService";
import { goldenSummary, plainProblems } from "./plainText";
import { CodesTable, RemovedWarning, SetComparison } from "./TaxCodesScreen";
import { AvailabilityFacts, GateList } from "./MarketAvailabilityScreen";
import { GATES } from "./gates";
import { inboxItem } from "./itemLabels";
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
  const [regression, setRegression] = useState(null);         // the current report: the preview below says what it found
  const onRegression = useCallback((current, found) => setRegression(current ? found : null), []);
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
      {report && <ResultSummary summary={goldenSummary(report)} testId="golden-summary" />}
      {codeSet?.notes && <p className={`text-sm ${STRONG}`}><strong>Notes:</strong> {codeSet.notes}</p>}
      {rate && (
        <DefinitionList rows={[
          ["Rate", formatRate(rate.rate_percent)],
          cmp?.component && ["Where", `${cmp.component.jurisdiction_name} (${cmp.component.jurisdiction_code}) · ${cmp.component.code}`],
          ["Tax code", `${rate.tax_code} · ${rate.product_scope}`],
          ["Valid from", rate.valid_from ? formatShortDate(rate.valid_from) : "Not set"], ["Valid to", rate.valid_to ? `${formatShortDate(rate.valid_to)} (not included)` : "Open-ended"],
          ["Source", source ? `${source.handoff_ref ? `${source.handoff_ref} · ` : ""}${source.title}` : "Not set"],
          ["Evidence", source ? humanize(source.evidence_status) : "No source"],
          cmp?.superseded && ["Replaces", `Version #${cmp.superseded.id} at ${formatRate(cmp.superseded.rate_percent)}`],
        ]} />
      )}
      {cmp && (
        <>
          <ValidationList title="Errors" items={plainProblems(cmp.errors)} />
          <ValidationList title="Conflicts" items={plainProblems(cmp.conflicts)} />
          <ValidationList title="Warnings" items={plainProblems(cmp.warnings)} tone="amber" />
        </>
      )}
      <p className={`text-sm ${STRONG}`}><strong>Maker's reason:</strong> {item.reason || "None given"}</p>
      {PANEL_KIND[item.kind] && (
        <>
          <RegressionPanel kind={PANEL_KIND[item.kind]} id={item.id} user={user} onStatus={onRegression} rate={rate?.rate_percent ?? null}
                           tax={cmp?.component?.tax_type || pack?.markets?.[0]?.tax_type || ""} />
          <RetroPreviewPanel kind={PANEL_KIND[item.kind]} id={item.id} user={user} regression={regression} />
        </>
      )}
    </div>
  );
}

/** "ZB-TC v2", "Market availability #3": the start of the row's text; the title for kinds that have no summary. */
/** Item 165: a pack whose fixtures wait for signatures, and this person may sign them. */
export const toSign = (item) => (item.kind === "rule_pack" && item.can_sign && item.fixtures?.pending > 0 ? item.fixtures.pending : 0);
const itemName = (item) => (item.summary ? item.summary.split(" · ")[0] : item.title);
/** What is being decided, in one sentence (item 154). */
/** Item 202: a row has the person's name; the address is on hover. "Mara Maker (m@example.com)" → "Mara Maker". */
const nameOnly = (label) => String(label || "").replace(/ \([^()]*@[^()]*\)$/, "");
const shorten = (text, max = 90) => (text.length > max ? `${text.slice(0, max).replace(/\s+\S*$/, "")}…` : text);
const itemText = (item) => item.sentence || item.summary || item.title;
/** What the approve dialog opens with. The checker edits it; the two emergency kinds need no reason, so they get none. */
export const suggestedReason = (item) => (REVIEWED_KINDS.includes(item.kind) ? `Checked: ${itemText(item)}.` : "");

/** Item 182: what is wrong with a market's gates and what gate 07 says, so a wrong reference shows without opening the gates.
 *  `line` cuts gate 07 to one line, for the list. */
export function MarketChecks({ item, line = false }) {
  if (item.kind !== "market_availability" || !item.gate_07) return null;
  const seven = item.gate_07.evidence_ref || `nothing written (${statusText(item.gate_07.status).toLowerCase()})`;
  return (
    <div className="space-y-1 text-xs" data-testid="market-checks">
      {(item.gate_warnings || []).map((w) => (
        <p key={w.gate + w.message} data-testid="market-warning" className="flex items-start gap-1.5 font-medium text-amber-900 dark:text-amber-200">
          <AlertTriangle size={14} className="mt-px shrink-0" aria-hidden="true" />
          <span className="min-w-0 break-words">Gate {GATES.find((g) => g.key === w.gate)?.no || w.gate} {w.message}.</span>
        </p>
      ))}
      <p data-testid="gate-07-line" title={line ? seven : undefined} className={`${line ? "line-clamp-1" : ""} break-words ${STRONG}`}><span className="font-semibold">Gate 07:</span> {seven}</p>
    </div>
  );
}

/** The review, then the approval: the reason and the Approve button appear only after the content was shown. */
/** `again`: { text, error } when the server refused the approval, to try again with what was typed. */
function ReviewAndApprove({ item, user, again, onCancel, onApprove, onReject }) {
  const [confirming, setConfirming] = useState(Boolean(again));
  const what = itemText(item);
  const optional = !REVIEWED_KINDS.includes(item.kind);
  if (!confirming) {
    return (
      <Modal open onClose={onCancel} title={`Review: ${itemName(item)}`} ariaLabel={`Review: ${itemName(item)}`} size="lg"
             description="Check what this changes. The next step asks for your reason; nothing is approved or rejected yet."
             footer={(
               <>
                 <Button variant="secondary" onClick={onCancel}>Cancel</Button>
                 <Button variant="danger" title={ACTION_HELP.rate.reject} onClick={onReject}>Reject</Button>
                 <Button variant="primary" icon={ArrowRight} onClick={() => setConfirming(true)}>Continue to approve</Button>
               </>
             )}>
        <div className="relative space-y-4">
          <DialogItem item={inboxItem(item)} />
          <p className={`text-sm font-semibold ${STRONG}`}>{what}</p>
          <MarketChecks item={item} />
          <InboxReview item={item} user={user} />
        </div>
      </Modal>
    );
  }
  return (
    <ReasonModal open item={inboxItem(item)} busy={false} error={again?.error || null} initial={again ? again.text : suggestedReason(item)} minLength={DECISION_REASON_MIN} optional={optional} title={`Approve: ${itemName(item)}`}
                 submitLabel="Approve"
                 description={item.kind === "rollback" ? "Approving applies the rollback at once. It needs MFA."
                   : "Approving needs MFA. A second step on its own page publishes it."}
                 hint={optional ? undefined : "Suggested text: change it to say what you checked."}
                 onCancel={onCancel} onSubmit={onApprove}>
      <p className={`text-sm font-semibold ${STRONG}`}>{what}</p>
      <RemovedWarning codes={item.changes?.removed} />
      <MarketChecks item={item} />
      {item.kind === "market_availability" && <MarketPartWarning versionId={item.id} />}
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
  const list = useCursorList(({ cursor }) => listApprovalsHistory({ kind: kind || undefined, cursor }), [kind], { all: true });
  const tools = useListTools({
    items: list.items, noun: "decisions", statusOf: (e) => e.outcome,
    searchText: (e) => `#${e.id} ${e.value || ""} ${e.title} ${e.decided_by_label || ""} ${e.submitted_by_label || ""} ${e.reason || ""} ${statusText(e.outcome)}`,
  });
  return (
    <>
      <InlineError message={list.error} />
      {list.items.length > 0 && tools.toolbar}
      {tools.rows.length === 0 && !list.loading ? (
        <p className={`py-6 text-center text-sm ${MUTED}`}>{tools.active ? "No decisions match these filters." : "No decisions yet."}</p>
      ) : (
        <ul className="divide-y divide-slate-100 dark:divide-slate-800" aria-label="Decided changes">
          {tools.rows.map((e) => {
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

/** What to do after a decision, and where. */
function decided(item, approved) {
  const meta = KINDS.find((k) => k.value === item.kind);
  const link = meta?.section ? { to: `/super-admin/tax/${meta.section}?open=${item.id}`, label: approved ? "Go to publish" : "Open it" } : undefined;
  const name = itemName(item);
  if (item.kind === "activation_cancel") return [approved ? `Approved: ${item.title}. The version is back to Approved.` : `Rejected: ${item.title}. It stays scheduled.`];
  if (item.kind === "rollback") return [approved ? `Applied: ${item.title}.` : `Rejected: ${item.title}. Nothing changed.`];
  return approved ? [`Approved: ${name}. Next: Publish it. Who: a Tax Publisher who didn't make it.`, link]
    : [`Rejected: ${name}. Next: the person who submitted it makes a corrected version.`, link];
}

export default function ApprovalsInboxScreen({ user }) {
  const [kind, setKind] = useState("");
  const [tab, setTab] = useState("waiting");
  // From a "Submitted" toast: /super-admin/tax/inbox?item=rule_pack-12 finds the item, and opens it for someone who can decide it.
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [wanted, setWanted] = useState(params.get("item"));
  const list = useCursorList(({ cursor }) => listApprovalsInbox({ cursor }), [], { all: true });
  const stepUp = useStepUp();
  const toast = useSuccessToast();
  const nameOf = usePeopleNames();
  const [country, setCountry] = useCountryChoice();
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);                 // [text, link]: stays until the next decision
  const [deciding, setDeciding] = useState(null);             // { item, how: "approve" | "reject", again, reviewed }

  const decide = async (item, how, reason, reviewed = false) => {
    const approved = how === "approve";
    setDeciding(null);
    setBusy(`${item.kind}-${item.id}`);
    setError(null);
    setNotice(null);
    try {
      const result = approved ? await stepUp.run((body) => approveInboxItem(item.kind, item.id, reason ? { reason, ...body } : body))
        : await rejectInboxItem(item.kind, item.id, reason);
      if (result) {
        const said = decided(item, approved);
        setNotice(said);
        toast.show(...said);
        actionsChanged();
        list.reload();
      }
    } catch (err) {
      setDeciding({ item, how, reviewed, again: { text: reason || "", error: plainError(err, approved ? "Approval failed." : "The rejection failed.") } });
    } finally {
      setBusy(null);
    }
  };

  const kindLabel = (k) => KINDS.find((x) => x.value === k)?.label || humanize(k);
  const items = list.items.map((i) => ({ ...i, key: `${i.kind}-${i.id}` }));
  const tools = useListTools({
    initialSearch: wanted ? `#${wanted.split("-")[1]}` : "",
    items, noun: "items waiting", country, setCountry, countryOf: (i) => i.country_code, statusOf: (i) => i.kind, statusLabel: kindLabel, needsMe: (i) => i.can_approve || toSign(i) > 0,
    searchText: (i) => `#${i.id} ${itemText(i)} ${i.title} ${i.summary || ""} ${kindLabel(i.kind)} ${nameOf(i.submitted_by) || ""} ${i.reason || ""} ${countryName(i.country_code) || ""}`,
  });
  const found = wanted && list.items.find((i) => `${i.kind}-${i.id}` === wanted);
  useEffect(() => {
    if (!found) return;
    setWanted(null);
    if (found.can_approve) setDeciding({ item: { ...found, key: wanted }, how: "approve" });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [found]);
  const askedBy = (i) => `${nameOnly(nameOf(i.submitted_by))}, ${formatShortDateTime(i.submitted_at)}`;
  const columns = [
    { key: "what", label: "What is being approved", heading: true, sort: "text", sortValue: itemText, render: (item, tight) => (
      <div className="min-w-0 space-y-1 xl:min-w-[15rem]">
        <p className={`flex items-start gap-2 font-semibold ${STRONG}`} data-testid="inbox-row-title" title={itemText(item)}>
          {item.country_code && <span className="mt-[3px] shrink-0"><CountryFlag code={item.country_code} /></span>}
          <span className="min-w-0 break-words">{inboxItem(item)}</span>
        </p>
        <p className={`break-words text-xs ${STRONG}`} data-testid="inbox-row-reason" title={item.reason || undefined}>{item.reason ? `Reason: ${shorten(item.reason)}` : "No reason given."}</p>
        {tight && <p className={`text-xs ${MUTED}`}>{askedBy(item)}</p>}
        <RemovedWarning codes={item.changes?.removed} />
        <MarketChecks item={item} line />
        {!item.can_approve && (
          <p id={`why-${item.key}`} className={`text-xs ${MUTED}`}><strong>{toSign(item) ? "First:" : "Approve unavailable:"}</strong> {item.reason_if_not}</p>
        )}
      </div>
    ) },
    { key: "kind", label: "Kind", sort: "text", sortValue: (i) => kindLabel(i.kind), render: (i) => kindLabel(i.kind) },
    { key: "submitted_at", label: "Asked", low: true, sort: "date", render: (i) => <span className="xl:whitespace-nowrap" title={nameOf(i.submitted_by) || undefined}>{askedBy(i)}</span> },
    { key: "decide", label: "Decision", right: true, render: (item) => {
      const meta = KINDS.find((k) => k.value === item.kind);
      return (
        <div className="flex flex-wrap items-center gap-2 max-sm:[&>*]:min-h-11 xl:flex-nowrap xl:justify-end xl:[&>*]:whitespace-nowrap">
          {meta?.section && (
            <Link to={`/super-admin/tax/${meta.section}?open=${item.id}`} className="inline-flex items-center rounded-lg py-1.5 pr-2 text-sm font-semibold text-brand-700 underline underline-offset-2 dark:text-brand-300">
              Open page<span className="sr-only"> of {itemName(item)}</span>
            </Link>
          )}
          {(item.can_approve || toSign(item) > 0) && (
            <Button size="sm" title={ACTION_HELP.rate.reject} onClick={() => setDeciding({ item, how: "reject" })}>
              Reject<span className="sr-only">: {itemName(item)}</span>
            </Button>
          )}
          {item.can_approve ? (
            <Button size="sm" variant="primary" loading={busy === item.key} title="Opens the details first. Nothing is approved until you confirm with a reason."
                    onClick={() => setDeciding({ item, how: "approve" })}>
              Review and approve<span className="sr-only">: {itemName(item)}</span>
            </Button>
          ) : toSign(item) > 0 && (
            <Button size="sm" variant="primary" title="Opens the rule pack at its fixtures. Nothing is signed until you sign there."
                    onClick={() => navigate(`/super-admin/tax/rule-packs?open=${item.id}&section=fixtures`)}>
              Sign the {toSign(item)} fixture{toSign(item) === 1 ? "" : "s"}<span className="sr-only"> of {itemName(item)}</span>
            </Button>
          )}
        </div>
      );
    } },
  ];

  return (
    <section className={PANEL} aria-labelledby="inbox-title">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <h2 id="inbox-title" className={`text-lg font-bold ${STRONG}`}>Approvals inbox</h2>
          <p className={`text-sm ${MUTED}`}>
            {tab === "waiting" ? "Oldest submission first. Items you prepared or submitted are read-only for you."
              : "Every decision, newest first: the outcome, who decided, when and why."}
          </p>
        </div>
        {tab === "decided" && (
          <label className="w-full text-sm sm:w-56">
            <span className={`mb-1 block text-xs font-semibold uppercase tracking-wider ${MUTED}`}>Kind</span>
            <Select value={kind} onChange={setKind} options={KINDS} placeholder="All kinds" aria-label="Filter by kind" />
          </label>
        )}
      </div>
      <div role="tablist" aria-label="Approvals" className="mb-4 inline-flex rounded-xl border border-slate-200 p-1 dark:border-slate-700">
        {TABS.map((t) => (
          <button key={t.key} type="button" role="tab" id={`inbox-tab-${t.key}`} aria-selected={tab === t.key}
            aria-controls={`inbox-panel-${t.key}`} onClick={() => setTab(t.key)}
            className={`rounded-lg px-4 py-1.5 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 max-sm:min-h-11 ${tab === t.key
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
          {notice && (
            <p data-testid="inbox-notice" className="mb-3 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm font-medium text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-100">
              {notice[0]}{notice[1] && <>{" "}<Link to={notice[1].to} className="font-semibold underline underline-offset-2">{notice[1].label}</Link></>}
            </p>
          )}
          {marketGroups(items.filter((i) => i.kind === "market_availability" && i.can_approve && i.country_code), { country: (i) => i.country_code, tax: (i) => String(i.title).split(" ")[1] }).map((g) => (
            <MarketBatch key={g.key} group={g} actions={["approve", "reject"]} labelOf={inboxItem} onDone={(text) => { if (text) setNotice([text]); list.reload(); }}
              contentOf={(i) => (
                <div className="space-y-2">
                  <p className={`break-words text-xs ${MUTED}`}>{i.reason ? `Reason: ${i.reason}` : "No reason given."} Asked by {askedBy(i)}.</p>
                  <MarketChecks item={i} />
                  <MarketPartWarning versionId={i.id} />
                  <InboxReview item={i} user={user} />
                </div>
              )} />
          ))}
          {items.length > 0 && tools.toolbar}
          <TaxTable caption="Waiting for approval" sortName="inbox" columns={columns} rows={tools.rows} cards
                    empty={list.loading ? "Loading…" : tools.active && items.length ? "Nothing waiting matches these filters." : "Nothing is waiting for approval."} />
          {tools.rows.length > 0 && (
            <div className="mt-3">
              <ButtonHelp items={[["Review and approve", `Opens the details, then asks for your reason. ${ACTION_HELP.rate.approve}`], ["Reject", ACTION_HELP.rate.reject]]} />
            </div>
          )}
          <LoadMore list={list} noun="items" />
        </div>
      )}
      {deciding?.how === "approve" && (
        <ReviewAndApprove key={`${deciding.item.key}-${Boolean(deciding.again)}`} item={deciding.item} again={deciding.again} user={user} onCancel={() => setDeciding(null)}
                          onReject={() => setDeciding({ item: deciding.item, how: "reject", reviewed: true })}
                          onApprove={(reason) => decide(deciding.item, "approve", reason)} />
      )}
      {deciding?.how === "reject" && (
        <ReasonModal open item={inboxItem(deciding.item)} busy={false} error={deciding.again?.error || null} initial={deciding.again ? deciding.again.text : REJECT_START} mustAdd={!deciding.again}
                     minLength={DECISION_REASON_MIN} title={`Reject: ${itemName(deciding.item)}`} submitLabel="Reject" description={ACTION_HELP.rate.reject}
                     onCancel={() => setDeciding(null)} onSubmit={(reason) => decide(deciding.item, "reject", reason, deciding.reviewed)}>
          <p className={`break-words text-sm font-semibold ${STRONG}`}>{itemText(deciding.item)}</p>
          <MarketChecks item={deciding.item} />
          {deciding.reviewed && (
            <button type="button" className="text-sm font-semibold text-brand-700 underline underline-offset-2 dark:text-brand-300"
                    onClick={() => setDeciding({ item: deciding.item, how: "approve" })}>
              Back to the review
            </button>
          )}
        </ReasonModal>
      )}
      {stepUp.modal}
      {toast.element}
    </section>
  );
}
