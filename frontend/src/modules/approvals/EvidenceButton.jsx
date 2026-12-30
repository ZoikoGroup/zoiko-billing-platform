import { useState } from "react";
import { Download } from "lucide-react";

import { api } from "../../service/api";

const EXTENSION = { "application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg" };

/** The document behind a request (item 234): the approver reads it from the same panel in which they decide. */
export default function EvidenceButton({ url, name }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const download = async () => {
    setBusy(true);
    setError(null);
    try {
      const blob = await api.get(url, { responseType: "blob" });
      const href = URL.createObjectURL(blob);
      const a = Object.assign(document.createElement("a"), { href, download: `${name}.${EXTENSION[blob.type] || "bin"}` });
      a.click();
      setTimeout(() => URL.revokeObjectURL(href), 1000);
    } catch (e) {
      setError(e?.message || "The document could not be downloaded.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div>
      <button type="button" onClick={download} disabled={busy}
        className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-slate-300 px-3 text-sm font-semibold text-slate-900 hover:bg-slate-50 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 md:min-h-10">
        <Download size={16} aria-hidden="true" /> {busy ? "Downloading…" : "Download the evidence document"}
      </button>
      {error ? <p role="alert" className="mt-1 text-sm text-red-700">{error}</p> : null}
    </div>
  );
}
