/** Inline email error, with a one-click fix when the domain looks misspelled. */
export default function EmailFieldError({ id, problem, onUse }) {
  if (!problem) return null;
  return (
    <p id={id} role="alert" className="mt-1 text-xs font-medium text-red-600">
      {problem.message}
      {problem.suggestion && (
        <>
          {" "}Did you mean{" "}
          {/* Keeps focus in the field, so its blur can't move the button before the click lands. */}
          <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => onUse(problem.suggestion)}
            className="font-semibold underline">
            {problem.suggestion}
          </button>
          ?
        </>
      )}
    </p>
  );
}
