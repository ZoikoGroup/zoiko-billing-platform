import { ageText } from "../approvals/approvalsUi";

/** "2d ago" as how long it has waited: "2 days". */
export function waitText(iso, now) {
  const text = ageText(iso, now).replace(/ ago$/, "");
  const m = text.match(/^(\d+)([mhd])$/);
  return m ? `${m[1]} ${{ m: "minute", h: "hour", d: "day" }[m[2]]}${m[1] === "1" ? "" : "s"}` : text === "just now" ? "a moment" : `since ${text}`;
}
