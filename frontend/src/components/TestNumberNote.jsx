import { TEST_NOTE } from "../utils/companyNumbers";

/** Item 381: under a number box, when a test organisation types one of our made-up numbers. `check` comes from companyNumbers.js. */
export default function TestNumberNote({ check }) {
  if (!check?.test || check.problem) return null;
  // Its own background: some of these forms have no dark version, so the text can't follow the page's colours.
  return <p role="status" className="mt-1.5 w-fit rounded-md bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-900">{TEST_NOTE}</p>;
}
