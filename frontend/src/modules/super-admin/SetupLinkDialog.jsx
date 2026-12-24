import React, { useEffect, useState } from "react";

import { Button, Modal } from "../../components/billing-ui";

/* Zoiko staff setup / invite link (24 Dec 2026). The link is a normal single-use token link (24 h). It is held only while this
 * dialog is open: closing it drops it, and the server cannot show it again. It never contains or sets a password. */
export const SEND_PRIVATELY = "Send this link privately (not in a group). It works once and expires in 24 hours.";

export default function SetupLinkDialog({ data, onClose }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => { setCopied(false); }, [data]);
  if (!data) return null;
  const isInvite = data.kind === "invite";
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(data.link);
      setCopied(true);
    } catch {
      const field = document.getElementById("staff-setup-link");
      if (field) { field.focus(); field.select(); }                 // clipboard blocked: select it so Ctrl+C works
      setCopied(false);
    }
  };
  return (
    <Modal open onClose={onClose} size="md" title={isInvite ? "Invitation link" : "Password setup link"}
           description={data.email}
           footer={<div className="flex justify-end"><Button variant="secondary" onClick={onClose}>Done</Button></div>}>
      <p data-testid="setup-link-warning" className="rounded-lg bg-amber-50 p-3 text-sm font-medium text-amber-900">{SEND_PRIVATELY}</p>
      <label htmlFor="staff-setup-link" className="mt-3 block text-sm font-medium text-slate-700">{isInvite ? "Link to send" : "Setup link"}</label>
      <div className="mt-1 flex gap-2">
        <input id="staff-setup-link" readOnly value={data.link} onFocus={(e) => e.target.select()}
               className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-slate-50 p-2 text-sm" />
        <Button variant="primary" onClick={copy}>Copy</Button>
      </div>
      <p role="status" className="mt-2 min-h-[1.25rem] text-sm text-emerald-700">{copied ? "Link copied." : ""}</p>
      <p className="mt-1 text-xs text-slate-600">
        {isInvite ? "Any earlier unused invitation link no longer works. " : "Any earlier unused reset link no longer works. "}
        {!isInvite && (data.emailed ? "The same link was also emailed to this address. " : "The email could not be sent, so copy this link. ")}
        It will not be shown again, and no password is shown or set.
      </p>
    </Modal>
  );
}
