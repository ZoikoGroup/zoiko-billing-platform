import { useState } from "react";

// Item 397: a UK VAT or Australian GST invoice on the customer's page. It prints the texts the server prepared
// (billing/services/vat_invoice.view), the same ones as the PDF and the email: nothing is worked out here.

const LABEL = "text-[11px] font-bold tracking-wide text-[#0b7a6f]";
const HEADING = "text-sm font-bold text-[#102d44]";

function Party({ label, name, lines }) {
  return (
    <div className="min-w-0">
      <h2 className={LABEL}>{label}</h2>
      <p className="mt-1 break-words text-base font-bold text-[#102d44]">{name}</p>
      {lines.map((line) => <p key={line} className="break-words text-sm leading-6 text-[#4b5b68]">{line}</p>)}
    </div>
  );
}

function LineText({ line }) {
  return (
    <>
      <p className="break-words font-bold text-[#102d44]">{line.title}</p>
      {[line.detail, ...line.notes].filter(Boolean).map((t) => <p key={t} className="break-words text-xs leading-5 text-[#4b5b68]">{t}</p>)}
    </>
  );
}

const CELLS = ["qty", "net_unit", "gross_unit", "rate", "net", "tax", "gross"];

export default function VatInvoiceDocument({ doc, logoUrl }) {
  const [logoFailed, setLogoFailed] = useState(false);
  return (
    <article data-testid="vat-invoice" aria-label={`${doc.title} ${doc.number}`}
      className="overflow-hidden rounded-2xl border border-[#dde3e8] bg-white text-[#102d44] shadow-sm">
      <div className="h-2 bg-[#102d44]" />
      <div className="space-y-6 p-5 sm:p-8">
        <header className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            {logoUrl && !logoFailed ? (
              <img src={logoUrl} alt={`${doc.brand} logo`} data-testid="seller-logo" onError={() => setLogoFailed(true)}
                className="block max-h-14 max-w-[200px] object-contain" />
            ) : (
              <>
                <p className="break-words text-xl font-bold uppercase sm:text-2xl">{doc.brand}</p>
                <p className="text-xs font-bold text-[#0b7a6f]">{doc.brand_country}</p>
              </>
            )}
          </div>
          <div className="sm:text-right">
            <h1 className="text-2xl font-extrabold sm:text-3xl">{doc.title}</h1>
            <p className="break-all text-sm text-[#4b5b68]">{doc.number}</p>
          </div>
        </header>

        {doc.test_banner && <p className="rounded-md bg-[#faf0da] px-4 py-2.5 text-sm font-bold text-[#6b4400]">{doc.test_banner}</p>}

        <div className="grid gap-6 border-b border-[#dde3e8] pb-6 sm:grid-cols-2">
          <Party label="SUPPLIER" {...doc.supplier} />
          <div>
            <h2 className={LABEL}>INVOICE DETAILS</h2>
            <dl className="mt-1">
              {doc.details.map(([label, value]) => (
                <div key={label} className="flex justify-between gap-4 text-sm leading-7">
                  <dt className="text-[#4b5b68]">{label}</dt><dd className="break-words text-right font-bold">{value}</dd>
                </div>
              ))}
            </dl>
          </div>
        </div>

        <div className="grid items-start gap-6 sm:grid-cols-2">
          <Party label="BILL TO" {...doc.bill_to} />
          <div className="rounded-lg bg-[#102d44] px-5 py-4 text-white">
            <p className="text-xs font-bold">{doc.balance.label}</p>
            <p className="break-words text-3xl font-extrabold">{doc.balance.amount}</p>
            <p className="text-sm">{doc.balance.note}</p>
          </div>
        </div>

        <section aria-label="Lines">
          {doc.service_period && <p className="mb-3 text-sm font-bold">Service period: {doc.service_period}</p>}
          <table className="hidden w-full border-collapse text-sm md:table print:table">
            <thead>
              <tr className="bg-[#102d44] text-xs text-white">
                {doc.columns.map((c, i) => (
                  <th key={c} scope="col" className={`px-2 py-2.5 font-bold ${i ? "text-right" : "rounded-tl-md pl-4 text-left"} ${i === doc.columns.length - 1 ? "rounded-tr-md pr-4" : ""}`}>{c}</th>
                ))}
              </tr>
            </thead>
            <tbody className="border-b border-[#dde3e8]">
              {doc.lines.map((line, n) => (
                <tr key={n} className={n % 2 ? "bg-[#f2f5f9]" : ""}>
                  <td className="py-3 pl-4 pr-2 align-middle"><LineText line={line} /></td>
                  {CELLS.map((k) => <td key={k} className={`px-2 py-3 text-right ${k === "rate" ? "" : "whitespace-nowrap"} ${k === "gross" ? "pr-4 font-bold" : ""}`}>{line[k]}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
          {/* Phones: one block per line, nothing to swipe sideways. */}
          <ul className="overflow-hidden rounded-md border border-[#dde3e8] md:hidden print:hidden">
            {doc.lines.map((line, n) => (
              <li key={n} className={`px-4 py-3 text-sm ${n % 2 ? "bg-[#f2f5f9]" : ""}`}>
                <LineText line={line} />
                <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1">
                  {CELLS.map((k, i) => (
                    <div key={k} className={`flex justify-between gap-2 ${k === "gross" ? "col-span-2 font-bold" : ""}`}>
                      <dt className={k === "gross" ? "" : "text-[#4b5b68]"}>{doc.columns[i + 1]}</dt><dd className="text-right">{line[k]}</dd>
                    </div>
                  ))}
                </dl>
              </li>
            ))}
          </ul>
          {doc.statements.map((t) => <p key={t} className="mt-3 text-xs text-[#4b5b68]">{t}</p>)}
        </section>

        <div className="grid items-start gap-8 sm:grid-cols-2">
          <section>
            <h2 className={HEADING}>{doc.summary.title}</h2>
            <table className="mt-2 w-full text-sm">
              <thead>
                <tr className="bg-[#f2f5f9] text-xs text-[#4b5b68]">
                  {doc.summary.columns.map((c, i) => <th key={c} scope="col" className={`px-3 py-2 font-bold ${i ? "text-right" : "text-left"}`}>{c}</th>)}
                </tr>
              </thead>
              <tbody>
                {doc.summary.rows.map((row) => (
                  <tr key={row[0]} className="border-b border-[#dde3e8]">
                    {row.map((c, i) => <td key={i} className={`px-3 py-2.5 ${i ? "text-right" : ""} ${i === 1 ? "" : "font-bold"}`}>{c}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
          <section>
            <h2 className={HEADING}>INVOICE TOTALS</h2>
            <dl className="mt-2">
              {doc.totals.map((t) => (
                <div key={t.label} className={`flex items-center justify-between gap-4 ${t.kind === "total" ? "border-t border-[#dde3e8] py-2.5 text-lg font-bold" : "py-1.5 text-sm"}`}>
                  <dt className={t.kind === "total" ? "text-sm" : "text-[#4b5b68]"}>{t.label}</dt>
                  <dd className="whitespace-nowrap text-right font-bold">{t.value}</dd>
                </div>
              ))}
              <div className="mt-2 flex items-center justify-between gap-4 rounded-md bg-[#e6f3f1] px-4 py-3 font-bold text-[#08685e]">
                <dt>Balance payable</dt><dd className="whitespace-nowrap text-xl">{doc.balance_payable}</dd>
              </div>
            </dl>
          </section>
        </div>

        <section className="border-t border-[#dde3e8] pt-5 text-sm leading-6 text-[#4b5b68]">
          <h2 className={HEADING}>PAYMENT &amp; BILLING SUPPORT</h2>
          <p className="text-[#102d44]">{doc.payment.quote}</p>
          {[...doc.payment.instructions, doc.payment.support].filter(Boolean).map((t) => <p key={t} className="break-words">{t}</p>)}
        </section>
        <footer className="border-t border-[#dde3e8] pt-4 text-xs text-[#4b5b68]">{doc.footer} • Powered by Zoiko Billing</footer>
      </div>
    </article>
  );
}
