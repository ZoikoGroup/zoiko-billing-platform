import { useState, useEffect, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowDown, ArrowUp, ArrowRight, ChevronDown, ChevronLeft, ChevronUp, ChevronRight, Search, UserPlus, Users } from "lucide-react";
import { customerApi } from "../../service/billingService";
import useLatestRequest from "../billing/utils/useLatestRequest";

const LINE = "var(--saas-line, var(--color-slate-200))";
const INK = "var(--saas-ink, var(--color-slate-900))";
const INK_SOFT = "var(--saas-ink-soft, var(--color-slate-700))";
const INK_FAINT = "var(--saas-ink-faint, var(--color-slate-600))";
const PAGE_SIZE = 10;
// Collapsed preview size; "View more" expands to the paginated PAGE_SIZE view.
const PREVIEW_SIZE = 5;

// Header -> the API's sort_by field. Customer sorts by company name (the field
// the Customers page and the API default to); Created defaults to newest first.
const COLUMNS = [
  { label: "Customer", sort: "company_name" },
  { label: "Company", sort: null },
  { label: "Email", sort: "email" },
  { label: "Type", sort: "customer_type" },
  { label: "Country", sort: null },
  { label: "Created", sort: "created_at" },
  { label: "Status", sort: "status" },
];

const statusTone = (c) => ({ bg: `color-mix(in srgb, ${c} 10%, var(--saas-card, white))`, fg: `color-mix(in srgb, ${c} 68%, var(--ink-mix, black))`, dot: c });
const STATUS_STYLES = {
  active: statusTone("var(--color-emerald-600)"),
  inactive: statusTone("var(--color-slate-500)"),
  suspended: statusTone("var(--color-rose-600)"),
  pending: statusTone("var(--color-amber-600)"),
};
const AVATAR_COLORS = ["brand-600", "violet-600", "emerald-700", "amber-700", "pink-700", "brand-cyan-strong", "brand-navy"].map((c) => `var(--color-${c})`);
const avatarColor = (id) => AVATAR_COLORS[Math.abs(Number(id) || 0) % AVATAR_COLORS.length];
const initialsOf = (name) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase() || "?";

const nameOf = (c) => (c.display_name || c.company_name || [c.first_name, c.last_name].filter(Boolean).join(" ") || "Unnamed Customer").trim();
const dash = "—";

export default function RecentCustomersTable({ totalCustomers = 0 }) {
  const navigate = useNavigate();
  const beginRequest = useLatestRequest();
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");
  const [sort, setSort] = useState({ field: "created_at", dir: "desc" });
  const [page, setPage] = useState(1);
  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [expanded, setExpanded] = useState(false);
  const perPage = expanded ? PAGE_SIZE : PREVIEW_SIZE;

  useEffect(() => {
    const t = setTimeout(() => { setDebounced(search.trim()); setPage(1); }, 350);
    return () => clearTimeout(t);
  }, [search]);

  const load = useCallback(async () => {
    const isCurrent = beginRequest();
    setLoading(true);
    setError(null);
    try {
      const res = await customerApi.list({
        page, per_page: perPage, search_term: debounced || undefined,
        sort_by: sort.field, sort_order: sort.dir, include_inactive: false,
      });
      if (!isCurrent()) return;
      const items = res?.items || res?.data || (Array.isArray(res) ? res : []);
      setRows(Array.isArray(items) ? items : []);
      setTotal(Number(res?.total ?? items.length ?? 0));
    } catch (err) {
      if (isCurrent()) { setError(err?.detail || err?.message || "Failed to load customers"); setRows([]); setTotal(0); }
    } finally {
      if (isCurrent()) setLoading(false);
    }
  }, [beginRequest, page, perPage, debounced, sort]);

  useEffect(() => { load(); }, [load]);

  const toggleSort = (field) => {
    setPage(1);
    setSort((s) => (s.field === field ? { field, dir: s.dir === "asc" ? "desc" : "asc" } : { field, dir: field === "created_at" ? "desc" : "asc" }));
  };
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const toggleExpanded = () => { setPage(1); setExpanded((v) => !v); };
  const searching = Boolean(debounced);

  return (
    <section aria-label="Recent customers" data-testid="recent-customers">
      <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
        <div>
          <h2 className="text-[15px] font-bold tracking-tight" style={{ color: INK }}>Recent Customers</h2>
          <p className="mt-0.5 text-[12px]" style={{ color: "var(--saas-ink-faint, var(--color-slate-600))" }}>Newest active customers first. Sort by any column or search.</p>
        </div>
        <div className="flex items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2" style={{ color: INK_FAINT }} />
            <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search customers"
              placeholder="Search name, company or email" className="w-64 rounded-lg border bg-white py-2 pl-8 pr-3 text-xs shadow-sm outline-none transition focus:border-blue-400 focus:ring-2 focus:ring-blue-100" style={{ borderColor: LINE }} />
          </div>
          {totalCustomers > 0 && (
            <button type="button" onClick={() => navigate("/billing/customers")} className="inline-flex items-center gap-1 rounded-lg border bg-white px-3 py-2 text-[12px] font-semibold text-blue-600 shadow-sm transition hover:bg-blue-50" style={{ borderColor: LINE }}>
              View all {totalCustomers}<ArrowRight className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {error && (
        <div role="alert" className="mb-3 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700">
          {error} <button type="button" className="ml-2 underline" onClick={load}>Retry</button>
        </div>
      )}

      <div className="overflow-hidden rounded-2xl border bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]" style={{ borderColor: LINE }}>
        {!loading && rows.length === 0 && !error ? (
          <div className="px-5 py-14 text-center">
            <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-xl bg-blue-50"><Users className="h-6 w-6 text-blue-600" /></div>
            <p className="text-sm font-semibold" style={{ color: INK }}>
              {searching ? "No customers match your search." : "No customers have been added yet."}
            </p>
            {!searching && <p className="mb-4 mt-1 text-xs" style={{ color: INK_FAINT }}>Add your first customer to start billing.</p>}
            {!searching && (
              <button type="button" onClick={() => navigate("/billing/customers")}
                className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 py-2 text-xs font-semibold text-white">
                <UserPlus className="h-3.5 w-3.5" /> Add Customer
              </button>
            )}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full" style={{ borderCollapse: "collapse" }}>
              <thead>
                <tr>
                  {COLUMNS.map((c) => (
                    <th key={c.label} scope="col" aria-sort={c.sort && sort.field === c.sort ? (sort.dir === "asc" ? "ascending" : "descending") : undefined}
                      className="bg-table-head px-4 py-3 text-left text-[11px] font-bold uppercase tracking-wider" style={{ color: INK_SOFT, borderBottom: `1px solid ${LINE}` }}>
                      {c.sort ? (
                        <button type="button" onClick={() => toggleSort(c.sort)} className="inline-flex items-center gap-1 uppercase tracking-wider transition hover:text-blue-600">
                          {c.label}
                          {sort.field === c.sort && (sort.dir === "asc" ? <ArrowUp size={11} /> : <ArrowDown size={11} />)}
                        </button>
                      ) : c.label}
                    </th>
                  ))}
                  <th scope="col" className="bg-table-head px-4 py-3 text-right text-[11px] font-bold uppercase tracking-wider" style={{ color: INK_SOFT, borderBottom: `1px solid ${LINE}` }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {loading && rows.length === 0 && Array.from({ length: 4 }).map((_, i) => (
                  <tr key={`sk${i}`}><td colSpan={COLUMNS.length + 1} className="px-4 py-3"><div className="h-5 animate-pulse rounded bg-slate-100" /></td></tr>
                ))}
                {rows.map((c) => (
                  <tr key={c.id} className="cursor-pointer transition-colors hover:bg-blue-50/40" data-testid={`customer-row-${c.id}`}
                    onClick={(e) => { if (!e.target.closest("button")) navigate(`/billing/customers/${c.id}`); }}>
                    <td className="px-4 py-3 text-sm font-semibold" style={{ borderBottom: `1px solid ${LINE}`, color: INK }}>
                      <span className="flex items-center gap-2.5">
                        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-[11px] font-bold text-white" style={{ background: avatarColor(c.id) }} aria-hidden="true">
                          {initialsOf(nameOf(c))}
                        </span>
                        <span className="truncate">{nameOf(c)}</span>
                      </span>
                    </td>
                    <td className="px-4 py-3 text-sm" style={{ borderBottom: `1px solid ${LINE}`, color: INK_SOFT }}>{c.company_name || dash}</td>
                    <td className="px-4 py-3 text-sm" style={{ borderBottom: `1px solid ${LINE}`, color: INK_SOFT }}>{c.email || dash}</td>
                    <td className="px-4 py-3 text-sm" style={{ borderBottom: `1px solid ${LINE}`, color: INK_SOFT }}>
                      {c.customer_type ? (
                        <span className="inline-flex rounded-md bg-slate-100 px-2 py-0.5 text-[11.5px] font-medium capitalize" style={{ color: INK_SOFT }}>{String(c.customer_type).replace(/_/g, " ")}</span>
                      ) : dash}
                    </td>
                    <td className="px-4 py-3 text-sm" style={{ borderBottom: `1px solid ${LINE}`, color: INK_SOFT }}>{c.billing_country || dash}</td>
                    <td className="px-4 py-3 text-sm" style={{ borderBottom: `1px solid ${LINE}`, color: INK_SOFT }}>{c.created_at ? String(c.created_at).slice(0, 10) : dash}</td>
                    <td className="px-4 py-3" style={{ borderBottom: `1px solid ${LINE}` }}>
                      {c.status ? (() => {
                        const st = STATUS_STYLES[String(c.status).toLowerCase()] || STATUS_STYLES.inactive;
                        return (
                          <span className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11.5px] font-semibold capitalize" style={{ background: st.bg, color: st.fg }}>
                            <span className="h-1.5 w-1.5 rounded-full" style={{ background: st.dot }} />{c.status}
                          </span>
                        );
                      })() : <span className="text-sm" style={{ color: INK_SOFT }}>{dash}</span>}
                    </td>
                    <td className="px-4 py-3 text-right" style={{ borderBottom: `1px solid ${LINE}` }}>
                      <button type="button" onClick={() => navigate(`/billing/customers/${c.id}`)} aria-label={`View ${nameOf(c)}`}
                        className="rounded-lg border px-2.5 py-1 text-xs font-semibold text-blue-700 transition hover:border-blue-300 hover:bg-blue-50" style={{ borderColor: LINE }}>View</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {!expanded && total > PREVIEW_SIZE && (
          <div className="border-t px-4 py-2.5 text-center" style={{ borderColor: LINE }}>
            <button type="button" onClick={toggleExpanded} className="inline-flex items-center gap-1 text-xs font-semibold text-blue-600 hover:underline">
              View more<ChevronDown size={14} />
            </button>
          </div>
        )}
        {expanded && total > PREVIEW_SIZE && (
          <div className="flex items-center justify-between border-t px-4 py-2.5 text-xs" style={{ borderColor: LINE, color: INK_FAINT }}>
            <span data-testid="customers-page-info">Page {page} of {pages} · {total} customers</span>
            <span className="flex items-center gap-1">
              <button type="button" onClick={toggleExpanded} className="mr-2 inline-flex items-center gap-1 font-semibold text-blue-600 hover:underline">
                Show less<ChevronUp size={14} />
              </button>
              {total > PAGE_SIZE && (<>
              <button type="button" aria-label="Previous page" disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))} className="rounded border p-1.5 disabled:opacity-40" style={{ borderColor: LINE }}><ChevronLeft size={14} /></button>
              <button type="button" aria-label="Next page" disabled={page >= pages} onClick={() => setPage((p) => Math.min(pages, p + 1))} className="rounded border p-1.5 disabled:opacity-40" style={{ borderColor: LINE }}><ChevronRight size={14} /></button>
              </>)}
            </span>
          </div>
        )}
      </div>
    </section>
  );
}
