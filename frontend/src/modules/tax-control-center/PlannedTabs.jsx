import { MUTED, PANEL, STRONG } from "./shared";

/* Tabs reserved by decision D6 that later backlog items fill (P1-1 statutory FX
 * policy, P1-9 / P2-3 verification services, P2-1 / P2-2 source licences).
 * Empty-state stubs for now: no data, no actions. */

function Planned({ title, text }) {
  return (
    <section className={PANEL} aria-labelledby={`planned-${title}`}>
      <h2 id={`planned-${title}`} className={`text-lg font-bold ${STRONG}`}>{title}</h2>
      <p className={`py-6 text-center text-sm ${MUTED}`}>{text}</p>
    </section>
  );
}
