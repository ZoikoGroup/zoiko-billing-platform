import { useId } from "react";

/* Item 329a: small flags drawn here, bundled with the app (no image service). Always next to the country's name, never alone. */

const NAMES = { GB: "United Kingdom", AU: "Australia", IN: "India", US: "United States", CA: "Canada", IE: "Ireland" };

function star(cx, cy, r, points) {
  return Array.from({ length: points * 2 }, (_, i) => {
    const a = (Math.PI * i) / points - Math.PI / 2;
    const d = i % 2 ? r * 0.45 : r;
    return `${(cx + d * Math.cos(a)).toFixed(2)},${(cy + d * Math.sin(a)).toFixed(2)}`;
  }).join(" ");
}

function UnionJack({ red = "#C8102E" }) {
  const clip = useId();
  return (
    <>
      <clipPath id={clip}><path d="M30,15h30v15zv15h-30zh-30v-15zv-15h30z" /></clipPath>
      <path d="M0,0v30h60v-30z" fill="#012169" />
      <path d="M0,0L60,30M60,0L0,30" stroke="#fff" strokeWidth="6" />
      <path d="M0,0L60,30M60,0L0,30" clipPath={`url(#${clip})`} stroke={red} strokeWidth="4" />
      <path d="M30,0v30M0,15h60" stroke="#fff" strokeWidth="10" />
      <path d="M30,0v30M0,15h60" stroke={red} strokeWidth="6" />
    </>
  );
}

const FLAGS = {
  GB: () => <UnionJack />,
  AU: () => (
    <>
      <path d="M0,0h60v30h-60z" fill="#012169" />
      <svg x="0" y="0" width="30" height="15" viewBox="0 0 60 30"><UnionJack red="#E4002B" /></svg>
      <polygon points={star(15, 22.5, 4.6, 7)} fill="#fff" />
      {[[45, 25, 2.3], [37.5, 13.1, 2.3], [45, 5, 2.3], [51.7, 11.1, 2.3]].map(([x, y, r]) => <polygon key={`${x}-${y}`} points={star(x, y, r, 7)} fill="#fff" />)}
      <polygon points={star(48, 16.25, 1.4, 5)} fill="#fff" />
    </>
  ),
  IN: () => (
    <>
      <path d="M0,0h60v10h-60z" fill="#FF9933" /><path d="M0,10h60v10h-60z" fill="#fff" /><path d="M0,20h60v10h-60z" fill="#138808" />
      <circle cx="30" cy="15" r="4" fill="none" stroke="#000080" strokeWidth="0.8" />
      {Array.from({ length: 12 }, (_, i) => <path key={i} d="M30,11v8" stroke="#000080" strokeWidth="0.35" transform={`rotate(${i * 15} 30 15)`} />)}
    </>
  ),
  US: () => (
    <>
      <path d="M0,0h60v30h-60z" fill="#fff" />
      {[0, 2, 4, 6, 8, 10, 12].map((i) => <path key={i} d={`M0,${(i * 30) / 13}h60v${30 / 13}h-60z`} fill="#B22234" />)}
      <path d={`M0,0h24v${(30 * 7) / 13}h-24z`} fill="#3C3B6E" />
      {[3, 8, 13].flatMap((y) => [3, 7.5, 12, 16.5, 21].map((x) => <circle key={`${x}-${y}`} cx={x} cy={y} r="1" fill="#fff" />))}
    </>
  ),
  CA: () => (
    <>
      <path d="M0,0h60v30h-60z" fill="#D80621" /><path d="M15,0h30v30h-30z" fill="#fff" />
      <path fill="#D80621" transform="scale(0.00625)" d="m4890 4430-45-863a95 95 0 0 1 111-98l859 151-116-320a65 65 0 0 1 20-73l941-762-212-99a65 65 0 0 1-34-79l186-572-542 115a65 65 0 0 1-73-38l-105-247-423 454a65 65 0 0 1-111-57l204-1052-327 189a65 65 0 0 1-91-27l-332-652-332 652a65 65 0 0 1-91 27l-327-189 204 1052a65 65 0 0 1-111 57l-423-454-105 247a65 65 0 0 1-73 38l-542-115 186 572a65 65 0 0 1-34 79l-212 99 941 762a65 65 0 0 1 20 73l-116 320 859-151a95 95 0 0 1 111 98l-45 863z" />
    </>
  ),
  IE: () => <><path d="M0,0h20v30h-20z" fill="#169B62" /><path d="M20,0h20v30h-20z" fill="#fff" /><path d="M40,0h20v30h-20z" fill="#FF883E" /></>,
};
export const hasFlag = (code) => Boolean(FLAGS[String(code || "").toUpperCase()]);

/** The flag of a country the app knows; nothing for any other (its name is shown anyway). */
export default function CountryFlag({ code, name, width = 24, className = "" }) {
  const key = String(code || "").toUpperCase();
  const Drawing = FLAGS[key];
  if (!Drawing) return null;
  return (
    <svg role="img" aria-label={`${name || NAMES[key]} flag`} viewBox="0 0 60 30" width={width} height={width / 2} data-testid={`flag-${key}`}
      className={`shrink-0 overflow-hidden rounded-[2px] ring-1 ring-slate-300 dark:ring-slate-500 ${className}`}>
      <Drawing />
    </svg>
  );
}
