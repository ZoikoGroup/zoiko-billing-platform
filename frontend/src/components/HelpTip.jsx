import { useState } from "react";
import { HelpCircle } from "lucide-react";

/** A "?" button that shows one sentence under the label. It works by mouse, touch and keyboard. */
export default function HelpTip({ label, text, id }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" title={text} aria-expanded={open} aria-controls={id} onClick={() => setOpen((v) => !v)}
        className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-slate-600 hover:bg-slate-100 hover:text-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 dark:text-slate-300 dark:hover:bg-white/10 dark:hover:text-white">
        <HelpCircle size={15} aria-hidden="true" /><span className="sr-only">What does {label} mean?</span>
      </button>
      <p id={id} hidden={!open} className="w-full basis-full text-xs font-normal normal-case text-slate-900 dark:text-slate-100">{text}</p>
    </>
  );
}
