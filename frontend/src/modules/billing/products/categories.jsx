import FullLabelSelect from "../../../components/FullLabelSelect";
import { useState, useEffect, useCallback, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { Folder, FolderOpen, Search, Plus, X, ChevronDown, ChevronRight, Package, AlertCircle, CheckCircle, Trash2, Pencil, Boxes, Layers, FolderX, Calendar, Network } from "lucide-react";
import HRPage from "../../../components/HRPage";
import { Button, Modal } from "../../../components/billing-ui";
import { productApi } from "../../../service/billingService";
import { formatDisplayDate, extractArray } from "../../../utils/billing-helpers";
import { useCurrency } from "../utils/CurrencyContext";
import { Spinner, ErrorState, EmptyState, useConfirmationDialog } from "../../../components/billing-shared";
import useLatestRequest from "../utils/useLatestRequest";
import { KpiGrid, KpiCard } from "../utils/KpiGrid";

// One light colour per top-level category (cycled), shown as a dot in the
// tree so sibling branches are easy to tell apart.
const BRANCH_DOTS = ["bg-sky-400", "bg-emerald-400", "bg-violet-400", "bg-amber-400", "bg-rose-400", "bg-cyan-400", "bg-indigo-400", "bg-orange-400"];
const TYPE_CHIPS = {
  service: "bg-sky-50 text-sky-700 ring-sky-100", good: "bg-emerald-50 text-emerald-700 ring-emerald-100",
  subscription: "bg-violet-50 text-violet-700 ring-violet-100", usage: "bg-amber-50 text-amber-700 ring-amber-100",
  retainer: "bg-cyan-50 text-cyan-700 ring-cyan-100",
};

// ProductCategoryCreate.code is a required, org-unique identifier the
// create/edit form never exposed a field for -- every "Add New Category"
// submission 422'd server-side, so no organization could ever successfully
// create a category (the root cause of the category dropdowns being empty
// everywhere else in the Products module). Derived automatically from the
// name rather than adding a user-facing field, since the name is already
// the meaningful identifier from the user's perspective.
function slugifyCategoryCode(name) {
  return (name || "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 50) || "category";
}

// GET /product-categories?root_only=false returns a FLAT list (parent_id on
// each row, ProductCategoryResponse.product_count = products directly in the
// category). The page expected nested `children` and a `direct_count` /
// `products_count` field, so the tree never nested and every count was 0.
export function buildCategoryTree(items) {
  if (items.some((c) => Array.isArray(c.children) && c.children.length > 0)) return items; // already nested
  const byId = new Map(items.map((c) => [c.id, { ...c, children: [] }]));
  const roots = [];
  for (const node of byId.values()) {
    const parent = node.parent_id != null && node.parent_id !== node.id ? byId.get(node.parent_id) : null;
    if (parent) parent.children.push(node);
    else roots.push(node);
  }
  return roots;
}

export const directProductCount = (category) =>
  Number(category.product_count ?? category.direct_count ?? category.products_count ?? 0) || 0;

function CategoryNode({ category, depth, selectedId, onSelect, onToggle, productCount, expandedMap, getCount, dot = "bg-brand-400", maxCount = 0 }) {
  const isSelected = selectedId === category.id;
  const hasChildren = (category.children_count ?? category.children?.length ?? 0) > 0;
  const expanded = !!expandedMap[category.id];
  return (
    <div>
      <div
        role="treeitem"
        tabIndex={0}
        aria-selected={isSelected}
        aria-expanded={hasChildren ? expanded : undefined}
        aria-level={depth + 1}
        title={category.name}
        onClick={() => onSelect(category)}
        onKeyDown={(e) => {
          // Rows were mouse-only: Enter/Space select, Right/Left expand/collapse.
          if (e.target !== e.currentTarget) return;
          if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(category); }
          else if (e.key === "ArrowRight" && hasChildren && !expanded) { e.preventDefault(); onToggle(category.id); }
          else if (e.key === "ArrowLeft" && hasChildren && expanded) { e.preventDefault(); onToggle(category.id); }
        }}
        className={`group relative flex w-full items-center gap-2 px-2 py-2 rounded-xl cursor-pointer transition-all duration-150 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${isSelected ? "bg-gradient-to-r from-brand-600 to-brand-hover text-white shadow-md shadow-brand-200" : "hover:bg-brand-50/70 hover:translate-x-0.5 text-slate-700"}`}
        style={{ paddingLeft: `${8 + depth * 20}px` }}
      >
        {hasChildren ? (
          <button
            type="button"
            tabIndex={-1}
            onClick={(e) => { e.stopPropagation(); onToggle(category.id); }}
            aria-label={`${expanded ? "Collapse" : "Expand"} ${category.name}`}
            className={`shrink-0 rounded p-0.5 ${isSelected ? "text-white/80 hover:text-white" : "text-slate-500 hover:text-slate-600"}`}
          >
            {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          </button>
        ) : <span className="w-[18px] shrink-0" />}
        {expanded ? (
          <FolderOpen size={16} className={`shrink-0 ${isSelected ? "text-white/90" : "text-brand-500"}`} />
        ) : (
          <Folder size={16} className={`shrink-0 ${isSelected ? "text-white/90" : "text-brand-500"}`} />
        )}
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-1.5">
            <span aria-hidden="true" className={`h-1.5 w-1.5 shrink-0 rounded-full ${isSelected ? "bg-white/80" : dot}`} />
            <span className="truncate text-sm font-medium">{category.name}</span>
            {category.is_active === false && <span className={`shrink-0 rounded px-1 text-[10px] font-semibold uppercase ${isSelected ? "bg-white/20" : "bg-slate-100 text-slate-500"}`}>Off</span>}
          </span>
          {maxCount > 0 && productCount > 0 && (
            <span aria-hidden="true" className={`mt-1 block h-1 overflow-hidden rounded-full ${isSelected ? "bg-white/25" : "bg-slate-100"}`}>
              <span className={`block h-full rounded-full ${isSelected ? "bg-white/80" : dot}`} style={{ width: `${Math.max(6, Math.round((productCount / maxCount) * 100))}%` }} />
            </span>
          )}
        </span>
        {productCount > 0 && (
          <span className={`shrink-0 text-[11px] font-semibold px-1.5 py-0.5 rounded-full ${isSelected ? "bg-white/20 text-white" : "bg-slate-100 text-slate-500 group-hover:bg-white"}`}>
            {productCount}
          </span>
        )}
      </div>
      {hasChildren && expanded && (
        <div className="relative mt-0.5" role="group">
          <span aria-hidden="true" className="absolute bottom-1 top-0 w-px bg-slate-200" style={{ left: `${17 + depth * 20}px` }} />
          {(category.children || []).map((child) => (
            <CategoryNode key={child.id} category={child} depth={depth + 1} selectedId={selectedId}
              onSelect={onSelect} onToggle={onToggle} productCount={getCount(child)} expandedMap={expandedMap} getCount={getCount}
              dot={dot} maxCount={maxCount} />
          ))}
        </div>
      )}
    </div>
  );
}

export default function CategoriesPage() {
  const { formatCurrency, baseCurrency } = useCurrency();
  const navigate = useNavigate();
  const { confirm, ConfirmationDialog } = useConfirmationDialog();
  const [categories, setCategories] = useState([]);
  const [selected, setSelected] = useState(null);
  const [selectedProducts, setSelectedProducts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadingProducts, setLoadingProducts] = useState(false);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [expandedChildren, setExpandedChildren] = useState({});
  const [refreshKey, setRefreshKey] = useState(0);
  const [successMessage, setSuccessMessage] = useState(null);
  // KPI filter for the tree: all | active | empty (shown as a flat list, like search).
  const [view, setView] = useState("all");

  const [showModal, setShowModal] = useState(false);
  const [editCategory, setEditCategory] = useState(null);
  const [form, setForm] = useState({ name: "", description: "", parent_id: "", is_active: true });
  const [formLoading, setFormLoading] = useState(false);
  const [formError, setFormError] = useState(null);

  const showSuccess = (msg) => {
    setSuccessMessage(msg);
    setTimeout(() => setSuccessMessage(null), 4000);
  };

  const fetchCategories = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const data = await productApi.listCategories({ root_only: false });
      setCategories(buildCategoryTree(extractArray(data)));
    } catch (err) {
      setError(err.message || "Failed to load categories");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { fetchCategories(); }, [fetchCategories, refreshKey]);

  // Only the latest selection's response may land (quickly picking A then B
  // could show A's products under B), and a failure is an error with Retry --
  // not a misleading "No products in this category".
  const beginProductsRequest = useLatestRequest();
  const [productsError, setProductsError] = useState(null);
  const fetchProducts = useCallback(async (category) => {
    if (!category) return;
    const isCurrent = beginProductsRequest();
    setLoadingProducts(true);
    setProductsError(null);
    try {
      const data = await productApi.list({ category_id: category.id, per_page: 200, page: 1 });
      if (!isCurrent()) return;
      setSelectedProducts(extractArray(data));
    } catch (err) {
      if (!isCurrent()) return;
      setSelectedProducts([]);
      setProductsError(err?.message || "Failed to load products for this category.");
    } finally {
      if (isCurrent()) setLoadingProducts(false);
    }
  }, [beginProductsRequest]);

  useEffect(() => {
    if (selected) fetchProducts(selected);
  }, [selected, fetchProducts]);

  const subtreeIds = (category, tree) => {
    const find = (list) => {
      for (const c of list) {
        if (c.id === category.id) return c;
        const hit = find(c.children || []);
        if (hit) return hit;
      }
      return null;
    };
    const node = find(tree) || category;
    return new Set(flatten([node]).map((c) => c.id));
  };

  const toggle = (id) => {
    setExpandedChildren((p) => ({ ...p, [id]: !p[id] }));
  };

  const productCountFor = (category) => {
    const direct = directProductCount(category);
    const children = category.children || [];
    const nested = children.reduce((s, c) => s + productCountFor(c), 0);
    return direct + nested;
  };

  const flatten = (list, depth = 0) =>
    list.flatMap((c) => [{ ...c, depth }, ...flatten(c.children || [], depth + 1)]);

  const filtered = useMemo(() => {
    const all = flatten(categories);
    return search ? all.filter((c) => c.name?.toLowerCase().includes(search.toLowerCase())) : all;
  }, [categories, search]);

  // When not searching, render only root categories and let CategoryNode's own
  // recursion draw the nested children based on expand/collapse state — mapping
  // over the fully-flattened `filtered` list here would render every descendant
  // twice (once as a flat row, again nested once its parent is expanded).
  const isActiveCat = (c) => c.status === "active" || c.is_active !== false;
  const viewList = view === "active" ? filtered.filter(isActiveCat)
    : view === "empty" ? filtered.filter((c) => productCountFor(c) === 0)
    : null;
  const treeList = viewList || (search ? filtered : categories);
  const flatMode = Boolean(search || viewList);

  useEffect(() => {
    if (!selected && filtered.length > 0 && !search) setSelected(filtered[0]);
  }, [filtered, selected, search]);

  const activeCount = filtered.filter((c) => c.status === "active" || c.is_active !== false).length;
  // `filtered` is the flattened tree, so sum DIRECT counts -- productCountFor
  // already includes descendants and would count nested products twice.
  const totalProducts = filtered.reduce((s, c) => s + directProductCount(c), 0);
  const allFlat = flatten(categories);
  const emptyCount = allFlat.filter((c) => productCountFor(c) === 0).length;
  const maxRootCount = Math.max(0, ...categories.map((c) => productCountFor(c)));
  const rootIndex = new Map(categories.map((c, i) => [c.id, i]));
  const rootOf = (c) => { let cur = c; const byId = new Map(allFlat.map((x) => [x.id, x])); while (cur?.parent_id != null && byId.has(cur.parent_id)) cur = byId.get(cur.parent_id); return cur; };
  const dotFor = (c) => BRANCH_DOTS[(rootIndex.get(rootOf(c)?.id) ?? 0) % BRANCH_DOTS.length];
  const pct = (a, b) => (b ? Math.round((a / b) * 100) : 0);
  const chooseView = (v) => { setView((cur) => (cur === v ? "all" : v)); setSearch(""); };

  const openCreate = () => {
    setEditCategory(null);
    setForm({ name: "", description: "", parent_id: "", is_active: true });
    setFormError(null);
    setShowModal(true);
  };

  const openEdit = (category) => {
    setEditCategory(category);
    setForm({ name: category.name || "", description: category.description || "", parent_id: category.parent_id ? String(category.parent_id) : "", is_active: category.status === "active" || category.is_active !== false });
    setFormError(null);
    setShowModal(true);
  };

  const handleSave = async () => {
    if (!form.name.trim()) { setFormError("Category name is required."); return; }
    setFormLoading(true);
    setFormError(null);
    try {
      const payload = {
        name: form.name,
        description: form.description || undefined,
        parent_id: form.parent_id ? parseInt(form.parent_id) : null,
        is_active: form.is_active,
      };
      if (editCategory) {
        await productApi.updateCategory(editCategory.id, payload);
      } else {
        const baseCode = slugifyCategoryCode(form.name);
        try {
          await productApi.createCategory({ ...payload, code: baseCode });
        } catch (err) {
          // A code collision (same slug already used in this org) is the
          // only expected failure mode here -- retry once with a short
          // random suffix rather than surfacing an internal "code" concept
          // the user never entered.
          if (err.status === 409) {
            await productApi.createCategory({ ...payload, code: `${baseCode}-${Math.random().toString(36).slice(2, 6)}` });
          } else {
            throw err;
          }
        }
      }
      setShowModal(false);
      setRefreshKey((k) => k + 1);
      showSuccess(editCategory ? "Category updated" : "Category created");
    } catch (err) {
      setFormError(err.message || "Failed to save category");
    } finally {
      setFormLoading(false);
    }
  };

  const handleDelete = async (category) => {
    const ok = await confirm({
      title: "Delete category",
      message: `Delete "${category.name}"? Products in it are not deleted, but will be uncategorized.`,
      confirmLabel: "Delete",
    });
    if (!ok) return;
    try {
      await productApi.deleteCategory(category.id);
      if (selected?.id === category.id) setSelected(null);
      setRefreshKey((k) => k + 1);
      showSuccess("Category deleted");
    } catch (err) {
      setError(err.message || "Failed to delete category");
    }
  };

  const totalChildren = (cat) => {
    const direct = cat.children?.length ?? 0;
    return direct + (cat.children || []).reduce((s, c) => s + totalChildren(c), 0);
  };

  if (loading) {
    return (
      <HRPage title="Categories" subtitle="Organize products into browsable categories">
        <div className="flex items-center justify-center py-16">
          <div className="h-8 w-8 animate-spin rounded-full border-2 border-brand border-t-transparent" />
        </div>
      </HRPage>
    );
  }

  if (error && categories.length === 0) {
    return (
      <HRPage title="Categories" subtitle="Organize products into browsable categories">
        <ErrorState message={error} onRetry={() => setRefreshKey((k) => k + 1)} />
      </HRPage>
    );
  }

  return (
    <HRPage
      title="Categories"
      subtitle="Organize products into browsable categories"
      actions={
        <button onClick={openCreate}
          className="inline-flex items-center gap-2 px-4 py-2.5 bg-gradient-to-r from-brand to-brand-hover text-white rounded-xl text-sm font-semibold shadow-sm hover:shadow-lg hover:shadow-brand-200 transition-all">
          <Plus size={18} /> Add New Category
        </button>
      }
    >
      {successMessage && (
        <div className="mb-6 flex items-center justify-between p-3.5 rounded-xl bg-emerald-50 border border-emerald-200">
          <div className="flex items-center gap-2 text-sm text-emerald-800">
            <CheckCircle size={16} className="text-emerald-700" /> {successMessage}
          </div>
          <button onClick={() => setSuccessMessage(null)} aria-label="Dismiss" className="text-emerald-700 hover:text-emerald-800"><X size={16} /></button>
        </div>
      )}

      <KpiGrid count={4} className="mb-6" label="Category overview">
        <KpiCard label="Categories" value={allFlat.length.toLocaleString()} icon={Layers} tone="indigo"
          hint={`${categories.length} top-level · ${allFlat.length - categories.length} nested`}
          onClick={() => chooseView("all")} active={view === "all"} ariaLabel="Show all categories"
          tooltip="Every category, including nested ones." />
        <KpiCard label="Active" value={activeCount.toLocaleString()} icon={CheckCircle} tone="emerald"
          hint={`${pct(activeCount, allFlat.length)}% shown on product forms`} progress={pct(activeCount, allFlat.length)}
          onClick={() => chooseView("active")} active={view === "active"} ariaLabel="Show active categories"
          tooltip="Active categories can be picked on new products." />
        <KpiCard label="Categorised products" value={totalProducts.toLocaleString()} icon={Package} tone="sky"
          hint={maxRootCount ? `Largest branch: ${maxRootCount}` : "No products assigned yet"} to="/billing/products"
          tooltip="Products assigned to a category, counted once in their own category." />
        <KpiCard label="Empty categories" value={emptyCount.toLocaleString()} icon={FolderX} tone={emptyCount ? "amber" : "emerald"}
          hint={emptyCount ? "No products in them or below" : "Every category is in use"}
          onClick={() => chooseView("empty")} active={view === "empty"} ariaLabel="Show empty categories"
          tooltip="Categories with no products, directly or in nested categories." />
      </KpiGrid>

      <div className="grid grid-cols-1 lg:grid-cols-[320px_1fr] gap-6">
        {/* ── Left: Category Tree ── as tall as the details pane; a long tree scrolls inside it. */}
        <div className="bg-white border border-slate-200 rounded-3xl card-shadow overflow-hidden flex flex-col lg:h-0 lg:min-h-full transition-shadow duration-300 hover:shadow-[0_10px_40px_rgba(15,23,42,0.06)]">
          <div className="px-5 py-4 border-b border-slate-100 flex items-center justify-between bg-gradient-to-b from-slate-50/70 to-white">
            <div className="flex items-center gap-2">
              <Boxes className="h-4 w-4 text-brand" />
              <h3 className="text-sm font-semibold text-slate-800">Categories</h3>
            </div>
            <span className="text-xs text-slate-500 font-medium">{activeCount} active · {totalProducts} products</span>
          </div>
          <div className="p-3 border-b border-slate-100">
            <div className="relative">
              <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
              <input type="text" placeholder="Search categories..." value={search} onChange={(e) => setSearch(e.target.value)}
                aria-label="Search categories"
                className="w-full pl-9 pr-3 py-2 border border-slate-200 rounded-xl text-sm transition-colors hover:border-slate-300 focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </div>
            {view !== "all" && (
              <div className="mt-2 flex items-center justify-between gap-2 rounded-lg bg-brand-50 px-2.5 py-1.5 text-xs font-medium text-brand-700">
                <span>Showing {view === "active" ? "active" : "empty"} categories ({treeList.length})</span>
                <button type="button" onClick={() => setView("all")} aria-label="Show the full category tree" className="rounded p-0.5 hover:bg-white"><X size={12} /></button>
              </div>
            )}
          </div>
          <div className="flex-1 overflow-y-auto p-2 space-y-0.5" role="tree" aria-label="Product categories">
            {treeList.length === 0 ? (
              <div className="px-4 py-10 text-center">
                <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-50 ring-1 ring-slate-100"><Folder className="h-6 w-6 text-slate-300" /></div>
                <p className="text-sm font-medium text-slate-600">No categories found</p>
                {(search || view !== "all") ? (
                  <button type="button" onClick={() => { setSearch(""); setView("all"); }} className="mt-2 text-xs font-medium text-brand-600 hover:text-brand-700 hover:underline">Show all categories</button>
                ) : (
                  <button type="button" onClick={openCreate} className="mt-2 text-xs font-medium text-brand-600 hover:text-brand-700 hover:underline">Create your first category</button>
                )}
              </div>
            ) : (
              treeList.map((c) => (
                <CategoryNode key={c.id} category={c} depth={flatMode ? c.depth : 0} selectedId={selected?.id}
                  onSelect={(cat) => { setSelected(cat); setSearch(""); }}
                  onToggle={toggle} productCount={productCountFor(c)} expandedMap={expandedChildren} getCount={productCountFor}
                  dot={dotFor(c)} maxCount={maxRootCount} />
              ))
            )}
          </div>
        </div>

        {/* ── Right: Details Pane ── min-height, not height: the pane grows with its
            content, so the Products section is never squeezed and cut off (BUG-35). */}
        <div data-testid="category-details" className="min-w-0 bg-white border border-slate-200 rounded-3xl card-shadow overflow-hidden flex flex-col lg:min-h-[calc(100vh-240px)] transition-shadow duration-300 hover:shadow-[0_10px_40px_rgba(15,23,42,0.06)]">
          {!selected ? (
            <div className="flex-1 flex items-center justify-center p-10">
              <div className="text-center">
                <FolderOpen className="h-10 w-10 text-slate-300 mx-auto mb-3" />
                <p className="text-sm font-medium text-slate-500">Select a category</p>
                <p className="text-xs text-slate-500 mt-1">Choose a category from the tree to see details and products.</p>
              </div>
            </div>
          ) : (
            <>
              <div className="relative overflow-hidden px-6 py-5 border-b border-slate-100">
                <span aria-hidden="true" className="pointer-events-none absolute -right-16 -top-16 h-48 w-48 rounded-full bg-brand-100/50 blur-3xl" />
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-3">
                      <div className="h-11 w-11 rounded-2xl bg-gradient-to-br from-brand to-brand-hover flex items-center justify-center shrink-0 shadow-sm">
                        <Package className="h-5 w-5 text-white" />
                      </div>
                      <div className="min-w-0">
                        <h2 className="text-lg font-bold text-slate-800 truncate" title={selected.name}>{selected.name}</h2>
                        <span className={`inline-flex items-center gap-1.5 mt-1 px-2.5 py-0.5 rounded-full text-xs font-medium ${selected.status === "active" || selected.is_active !== false ? "bg-emerald-100 text-emerald-700" : "bg-slate-100 text-slate-500"}`}>
                          <span className={`h-1.5 w-1.5 rounded-full ${selected.status === "active" || selected.is_active !== false ? "bg-emerald-500" : "bg-slate-400"}`} />
                          {selected.status === "active" || selected.is_active !== false ? "Active" : "Inactive"}
                        </span>
                      </div>
                    </div>
                    <p className="text-sm text-slate-500 mt-3 max-w-prose">{selected.description || "No description provided."}</p>
                  </div>
                  <div className="flex items-center gap-1">
                    <button onClick={() => openEdit(selected)} aria-label="Edit category"
                      className="p-2 rounded-lg border border-transparent hover:border-brand-100 hover:bg-brand-50 text-slate-500 hover:text-brand-700 transition-all hover:shadow-sm" title="Edit category">
                      <Pencil size={16} />
                    </button>
                    <button onClick={() => handleDelete(selected)} aria-label="Delete category"
                      className="p-2 rounded-lg border border-transparent hover:border-red-100 hover:bg-red-50 text-slate-500 hover:text-red-600 transition-all hover:shadow-sm" title="Delete category">
                      <Trash2 size={16} />
                    </button>
                  </div>
                </div>

                <KpiGrid count={4} className="relative mt-6" label="Category details">
                  <KpiCard label="Direct products" value={selectedProducts.length} icon={Package} tone="sky"
                    hint="In this category itself" />
                  <KpiCard label="Nested categories" value={totalChildren(selected)} icon={Network} tone="violet"
                    hint={totalChildren(selected) ? (expandedChildren[selected.id] ? "Expanded in the tree" : "Click to expand") : "No sub-categories"}
                    onClick={totalChildren(selected) ? () => toggle(selected.id) : undefined}
                    ariaLabel={totalChildren(selected) ? `${expandedChildren[selected.id] ? "Collapse" : "Expand"} nested categories of ${selected.name}` : undefined} />
                  <KpiCard label="Total products" value={productCountFor(selected)} icon={Boxes} tone="indigo"
                    hint={`${pct(productCountFor(selected), totalProducts)}% of categorised products`} progress={pct(productCountFor(selected), totalProducts)} />
                  <KpiCard label="Created" value={selected.created_at ? formatDisplayDate(selected.created_at) : "—"} icon={Calendar} tone="slate"
                    valueClassName="text-base text-slate-900" hint={selected.updated_at ? `Updated ${formatDisplayDate(selected.updated_at)}` : "Not edited since"} />
                </KpiGrid>
              </div>

              <div className="px-6 py-4 border-b border-slate-100 flex items-center justify-between">
                <h3 className="text-sm font-semibold text-slate-800">Products in {selected.name}</h3>
                <button onClick={() => navigate("/billing/products")}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-brand-700 bg-brand-50 hover:bg-brand-100 rounded-lg transition-all hover:shadow-sm">
                  <Package size={13} /> Browse all products
                </button>
              </div>

              <div className="flex flex-1 flex-col">
                {loadingProducts ? (
                  <div className="flex flex-1 items-center justify-center py-10"><Spinner /></div>
                ) : productsError ? (
                  <div className="px-6 py-8"><ErrorState message={productsError} onRetry={() => fetchProducts(selected)} /></div>
                ) : selectedProducts.length === 0 ? (
                  <div className="flex flex-1 flex-col p-6 *:flex-1">
                    {/* Totals include nested categories; say so instead of implying the category is empty. */}
                    {productCountFor(selected) > 0 ? (
                      <EmptyState icon={Package} title="No products directly in this category"
                        message={`${productCountFor(selected)} product(s) are in its nested categories — select a nested category to see them.`} />
                    ) : (
                      <EmptyState icon={Package} title="No products in this category"
                        message="Products added to this category will appear here." />
                    )}
                  </div>
                ) : (
                  <div className="overflow-x-auto lg:max-h-[60vh] lg:overflow-y-auto">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="bg-slate-50/60 border-b border-slate-100">
                          <th className="px-6 py-2.5 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider">Product</th>
                          <th className="px-6 py-2.5 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider">Type</th>
                          <th className="px-6 py-2.5 text-right text-xs font-semibold text-slate-500 uppercase tracking-wider">Price</th>
                          <th className="px-6 py-2.5 text-center text-xs font-semibold text-slate-500 uppercase tracking-wider">Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-50">
                        {selectedProducts.map((p) => (
                          <tr key={p.id} className="group transition-colors cursor-pointer hover:bg-brand-50/40" onClick={() => navigate(`/billing/products/${p.id}`)}>
                            <td className="px-6 py-3">
                              <div className="flex items-center gap-3">
                                {p.image_url ? (
                                  <img src={p.image_url} alt="" className="h-8 w-8 rounded-lg object-cover" />
                                ) : (
                                  <div className="h-8 w-8 rounded-lg bg-gradient-to-br from-slate-50 to-slate-100 ring-1 ring-slate-200 flex items-center justify-center transition-transform group-hover:scale-105">
                                    <Package className="h-3.5 w-3.5 text-slate-500" />
                                  </div>
                                )}
                                <div>
                                  <p className="font-medium text-slate-800 transition-colors group-hover:text-brand-700">{p.name}</p>
                                  {p.code && <p className="text-xs text-slate-500 font-mono">{p.code}</p>}
                                </div>
                              </div>
                            </td>
                            <td className="px-6 py-3">
                              {p.product_type ? (
                                <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium capitalize ring-1 ring-inset ${TYPE_CHIPS[p.product_type] || "bg-slate-100 text-slate-600 ring-slate-200"}`}>{p.product_type}</span>
                              ) : <span className="text-slate-400">—</span>}
                            </td>
                            <td className="px-6 py-3 text-right font-semibold text-slate-800">{formatCurrency(p.default_price || 0, p.currency || baseCurrency)}</td>
                            <td className="px-6 py-3 text-center">
                              <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium ${p.status === "active" ? "bg-emerald-100 text-emerald-700" : "bg-slate-100 text-slate-500"}`}>
                                <span className={`h-1.5 w-1.5 rounded-full ${p.status === "active" ? "bg-emerald-500" : "bg-slate-400"}`} />
                                {p.status || "inactive"}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </div>

      {/* ── Create / Edit Category Modal ── */}
      {showModal && (
        <Modal
          open
          dense
          onClose={() => setShowModal(false)}
          title={editCategory ? "Edit Category" : "Add New Category"}
          description={editCategory ? `Update "${editCategory.name}"` : "Create a category to organize products"}
          size="sm"
          footer={
            <>
              <Button variant="secondary" onClick={() => setShowModal(false)}>Cancel</Button>
              <Button variant="primary" onClick={handleSave} disabled={formLoading || !form.name.trim()}>{formLoading ? "Saving..." : editCategory ? "Save Changes" : "Create Category"}</Button>
            </>
          }
        >
          {formError && (
            <div className="flex items-center gap-2 p-3 mb-4 bg-red-50 border border-red-200 rounded-xl text-sm text-red-700">
              <AlertCircle size={16} /> {formError}
            </div>
          )}
          <div className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1">Category Name *</label>
              <input type="text" value={form.name} placeholder="e.g. Networking"
                onChange={(e) => setForm((p) => ({ ...p, name: e.target.value }))}
                className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </div>
            <div>
              <label htmlFor="category-parent" className="block text-sm font-medium text-slate-700 mb-1">Parent Category</label>
              <FullLabelSelect id="category-parent" value={form.parent_id} onChange={(e) => setForm((p) => ({ ...p, parent_id: e.target.value }))}
                className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                <option value="">None (root category)</option>
                {/* Every category (not just roots), indented by depth. When
                    editing, the category itself and its descendants are
                    excluded so it can't be made its own ancestor. */}
                {flatten(categories)
                  .filter((c) => !editCategory || !subtreeIds(editCategory, categories).has(c.id))
                  .map((c) => <option key={c.id} value={c.id}>{"  ".repeat(c.depth)}{c.name}</option>)}
              </FullLabelSelect>
            </div>
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1">Description</label>
              <textarea rows={3} value={form.description} placeholder="Optional description"
                onChange={(e) => setForm((p) => ({ ...p, description: e.target.value }))}
                className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </div>
            <label className="flex items-center justify-between p-4 bg-slate-50 rounded-xl border border-slate-200 cursor-pointer">
              <div>
                <p className="text-sm font-medium text-slate-700">Active</p>
                <p className="text-xs text-slate-500 mt-0.5">Inactive categories are hidden from new product forms</p>
              </div>
              <input type="checkbox" checked={form.is_active} onChange={(e) => setForm((p) => ({ ...p, is_active: e.target.checked }))}
                className="h-5 w-5 rounded border-slate-300 text-brand-600 focus:ring-brand/30" />
            </label>
          </div>
        </Modal>
      )}

      {ConfirmationDialog}
    </HRPage>
  );
}
