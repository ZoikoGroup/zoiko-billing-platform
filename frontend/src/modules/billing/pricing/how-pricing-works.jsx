import { Link } from "react-router-dom";
import { BookOpen } from "lucide-react";
import HRPage from "../../../components/HRPage";

// In-app guide: how a price gets onto an invoice, quote or subscription.
// Mirrors docs/PRICING_ENGINE.md (backend services/pricing_engine.py). Amounts
// in the examples are illustrative.

const PRECEDENCE = [
  ["1", "Pricing plan chosen on the line", "Flat, per unit, volume or graduated plan attached to the product."],
  ["2", "The customer's price list", "A list assigned to that customer, when it has an active item for the product."],
  ["3", "The organization's default price list", "The list marked Default, when it has an item for the product."],
  ["4", "Product catalog price", "Product.default_price: used when nothing above matches."],
];

const MODELS = [
  ["Flat", "One fixed price per period, whatever the quantity.", "₹1,500 / month, for 1 or for 10 → ₹1,500."],
  ["Per Unit", "Price × quantity.", "10 seats × ₹100 = ₹1,000."],
  ["Volume", "The whole quantity is priced at the one band it falls in.", "Bands: 1–10 at ₹100, 11+ at ₹80. 15 units = 15 × ₹80 = ₹1,200."],
  ["Graduated", "Each band is priced separately and the results are added.", "Same bands: 15 units = 10 × ₹100 + 5 × ₹80 = ₹1,400."],
];

const Section = ({ title, children }) => (
  <section className="bg-white rounded-3xl border border-slate-200 p-6 space-y-3">
    <h2 className="text-base font-semibold text-slate-900">{title}</h2>
    {children}
  </section>
);

export default function HowPricingWorksPage() {
  return (
    <HRPage title="How pricing works" subtitle="Where an invoice, quote or subscription line gets its price">
      <div className="space-y-6 max-w-4xl" data-testid="how-pricing-works">
        <Section title="1. Which price wins">
          <p className="text-sm text-slate-600">Every line gets its unit price from the first match in this order:</p>
          <ol className="divide-y divide-slate-100 border border-slate-200 rounded-2xl overflow-hidden">
            {PRECEDENCE.map(([n, name, note]) => (
              <li key={n} className="flex gap-3 px-4 py-3 text-sm">
                <span className="font-semibold text-brand-700 w-4">{n}</span>
                <span><span className="font-medium text-slate-800">{name}.</span> <span className="text-slate-600">{note}</span></span>
              </li>
            ))}
          </ol>
          <p className="text-sm text-slate-600">
            The price then passes through <b>currency pricing</b>, <b>pricing rules</b> and <b>discounts</b> (below). The preview on the
            invoice and quote forms uses the same calculation, so what you see is what the saved line gets.
          </p>
        </Section>

        <Section title="2. The pricing models">
          <div className="grid sm:grid-cols-2 gap-3">
            {MODELS.map(([name, what, example]) => (
              <div key={name} className="rounded-2xl border border-slate-200 p-4">
                <p className="text-sm font-semibold text-slate-800">{name}</p>
                <p className="text-sm text-slate-600 mt-1">{what}</p>
                <p className="text-xs text-slate-500 mt-2">e.g. {example}</p>
              </div>
            ))}
          </div>
          <p className="text-xs text-slate-500">"Tiered" is no longer offered: it was the same calculation as Volume, and existing Tiered plans now show as Volume with identical prices.</p>
        </Section>

        <Section title="3. Price lists, pricing rules and discounts">
          <ul className="text-sm text-slate-600 space-y-2 list-disc pl-5">
            <li><b>Price lists</b> set a <i>base price per product</i> (optionally by quantity break): "Acme pays ₹80 for Widget".{" "}
              <Link className="text-brand-700 underline" to="/billing/pricing/price-lists">Price Lists</Link></li>
            <li><b>Pricing rules</b> <i>adjust</i> the price that was found, by priority: −10% for a customer, a fixed price for a product, quantity breaks.{" "}
              <Link className="text-brand-700 underline" to="/billing/pricing/pricing-rules">Pricing Rules</Link></li>
            <li><b>Discounts</b> come last: automatic ones apply on their own, coupons only when the code is entered. If several qualify, the
              Pricing setting decides: <i>best discount wins</i> (default) or <i>stack</i>. Usage is counted when an invoice is issued, never for drafts.{" "}
              <Link className="text-brand-700 underline" to="/billing/pricing/discounts">Discount Engine</Link></li>
          </ul>
        </Section>

        <Section title="4. Currency pricing is not FX">
          <p className="text-sm text-slate-600">
            <b>Currency pricing</b> lets you set your own fixed price for a product in another currency (e.g. ₹1,500 and $18, no conversion).
            When no such price exists, the price is <b>converted</b> with the organization's saved exchange rates; the engine never calls a live rate service.{" "}
            <Link className="text-brand-700 underline" to="/billing/pricing/currency-pricing">Currency Pricing</Link>
          </p>
        </Section>

        <Section title="5. A plan in a subscription vs a one-off invoice">
          <ul className="text-sm text-slate-600 space-y-2 list-disc pl-5">
            <li><b>Subscription:</b> the plan's price and period are copied to the subscription. Trial days delay the first invoice; each period then renews at the plan price (plus tax and any setup fee on the first invoice).</li>
            <li><b>One-off invoice:</b> add the product as a line and <b>choose the pricing plan on that line</b>: its price fills in. With no plan chosen the line uses the customer's or default price list, else the catalog price. Issued invoices are never re-priced; drafts are.</li>
          </ul>
          <p className="text-xs text-slate-500">Tax is not part of a plan's price: each line's tax comes from Tax Pricing (the rate mapped to its product or category), else the Default Tax Rate.</p>
        </Section>

        <p className="text-sm"><Link className="inline-flex items-center gap-1 text-brand-700 underline" to="/billing/pricing/dashboard"><BookOpen size={14} /> Back to the Pricing dashboard</Link></p>
      </div>
    </HRPage>
  );
}
