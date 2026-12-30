import { useEffect, useId, useRef, useState } from "react";
import { ImageUp, Trash2 } from "lucide-react";
import { pictureLoads } from "../../../utils/logoLoads";
import { getLogo, isUploadedLogo, looksLikeLogo, removeLogo, uploadLogo } from "../../../service/logoService";

const MAX = 1024 * 1024;
const BTN = "inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-800 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 disabled:opacity-60 md:min-h-9";

/** A logo by file or by link (item 312). `children` is the page's own link field: it shows until a file is uploaded. An upload or a
 *  removal is saved at once, so `onSaved(url)` gets the new address and the page must not count it as an unsaved change. */
export default function LogoField({ kind, value, onSaved, disabled = false, children }) {
  const input = useRef(null);
  const id = useId();
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState(null);
  const [error, setError] = useState(null);
  const [confirmed, setConfirmed] = useState(null);          // an address the server says is our picture
  const uploaded = isUploadedLogo(value) || (Boolean(value) && value === confirmed);
  // The API may live on a domain this page cannot know (item 330): then the server says whether it is our picture.
  const ask = looksLikeLogo(value) && !uploaded;
  useEffect(() => {
    if (!ask) return undefined;
    let live = true;
    getLogo(kind).then((r) => { if (live && r?.uploaded) setConfirmed(r.url); }, () => {});
    return () => { live = false; };
  }, [ask, kind, value]);
  const run = async (work) => {
    setBusy(true); setError(null); setNote(null);
    try { await work(); } catch (e) { setError(e?.message || "That didn't work. Try again."); } finally { setBusy(false); }
  };
  const choose = (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";                                    // the same file can be chosen again
    if (!file) return;
    if (file.size > MAX) { setNote(null); setError("The file is larger than 1 MB. Choose a smaller picture."); return; }
    run(async () => {
      const r = await uploadLogo(kind, file);
      setConfirmed(r.url);
      onSaved(r.url);
      const saved = r.trimmed ? "Logo saved. We cut off the empty space around it." : "Logo saved.";
      // Item 345: saved is not the same as shown. The picture is loaded from the address customers will use.
      if (await pictureLoads(r.url)) setNote(saved); else setError("Saved, but the picture can't be shown right now. Tell Zoiko support.");
    });
  };
  const remove = () => run(async () => { await removeLogo(kind); onSaved(""); setNote("Logo removed."); });
  const what = kind === "invoice" ? "invoice logo" : "logo";
  return (
    <div className="space-y-2" data-testid={`logo-${kind}`}>
      {uploaded ? (
        <div className="flex h-24 items-center justify-center rounded-lg border border-slate-200 bg-white p-2">
          <img src={value} alt={kind === "invoice" ? "Your invoice logo" : "Your logo"} className="max-h-full max-w-full object-contain" />
        </div>
      ) : children}
      <div className="flex flex-wrap items-center gap-2">
        <input ref={input} id={id} type="file" accept="image/png,image/jpeg" onChange={choose} disabled={disabled || busy} className="sr-only" tabIndex={-1} aria-label={`Choose a ${what} file`} />
        <button type="button" className={BTN} disabled={disabled || busy} onClick={() => input.current?.click()}><ImageUp size={16} aria-hidden="true" /> {busy ? "Saving…" : uploaded ? "Replace" : "Upload logo"}</button>
        {uploaded ? <button type="button" className={BTN} disabled={disabled || busy} onClick={remove}><Trash2 size={16} aria-hidden="true" /> Remove</button> : null}
        <span className="text-xs text-slate-600">PNG or JPG, up to 1 MB.</span>
      </div>
      {error ? <p role="alert" className="text-sm text-red-700">{error}</p> : null}
      {note ? <p role="status" className="text-sm text-emerald-800">{note}</p> : null}
    </div>
  );
}
