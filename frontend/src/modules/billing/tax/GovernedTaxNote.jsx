/* A company on governed tax has no rate to choose: the server works VAT out from tax codes when the document is saved, and the
 * saved document then shows the result or why it is held (28 Dec 2026, item 76). A line typed by hand has no tax code. */
export default function GovernedTaxNote({ lines = [], documentLabel = "invoice", taxWord = "VAT", estimated = false }) {
  const typed = lines.map((l, i) => ({ ...l, n: i + 1 })).filter((l) => !l.product_id && String(l.description || "").trim());
  return (
    <div className="space-y-2">
      <p role="note" data-testid="governed-tax-note" className="rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-xs text-blue-900">
        {taxWord} is worked out {estimated ? "for you and confirmed " : ""}when you save, from each product's tax code. The saved {documentLabel} shows the {taxWord}, or why it is held.
      </p>
      {typed.length > 0 && (
        <p role="alert" data-testid="typed-line-warning" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          {typed.length === 1 ? `Line ${typed[0].n} was` : `Lines ${typed.map((l) => l.n).join(", ")} were`} typed by hand, so {typed.length === 1 ? "it has" : "they have"} no
          tax code and the {taxWord} will be held. Pick a product from your catalog instead.
        </p>
      )}
    </div>
  );
}
