import { MUTED, STRONG, formatDateTime } from "./shared";

/** Who did each step of a move to automatic tax (item 391). The server sends names and emails to Zoiko's reviewers only; an
 * organization gets the role. `waiting` is the text after a step that nobody has done yet. */
export default function MoveSteps({ steps, waiting = "waiting", label }) {
  return (
    <ol className={`text-xs ${MUTED}`} aria-label={label}>
      {steps.map((c, i) => (
        <li key={i} className="wrap-anywhere">
          <span className="font-semibold">{c.step}</span> by {c.person ? `${c.person}, ${c.by}` : c.by}{c.at ? ` on ${formatDateTime(c.at)}` : c.waiting ? ` (${waiting})` : ""}
          {c.same_person_as && <span className={`ml-1 font-semibold ${STRONG}`}>Same person as “{c.same_person_as}”</span>}
        </li>
      ))}
    </ol>
  );
}
