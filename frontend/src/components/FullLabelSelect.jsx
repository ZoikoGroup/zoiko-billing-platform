import { Children, forwardRef, isValidElement } from "react";
import { ChevronDown } from "lucide-react";

/* A native <select> that never cuts its chosen label (28 Dec 2026, item 80). It takes the same props and <option> children as
 * <select>, so a screen keeps its own classes and handlers. A long label is drawn, wrapped, behind the select (as CSS content,
 * so it is not read out twice) and the box grows with it; the full label is also the title. New screens use `Select` from
 * billing-ui, which does the same for an options list. */

const LONG_LABEL = 20;

const textOf = (node) => Children.toArray(node).map((c) => (isValidElement(c) ? textOf(c.props.children) : String(c))).join("");

function optionsOf(children) {
  return Children.toArray(children).flatMap((c) => {
    if (!isValidElement(c)) return [];
    if (c.type === "option") return [{ value: String(c.props.value ?? textOf(c.props.children)), label: textOf(c.props.children) }];
    return optionsOf(c.props.children);                      // optgroup or fragment
  });
}

const FullLabelSelect = forwardRef(function FullLabelSelect({ className: given = "", value, children, ...rest }, ref) {
  // a top margin belongs to the whole box: on the select it would push its frame out of line with the drawn label's
  const above = given.match(/(?:^|\s)(mt-\S+)/)?.[1] || "";
  const className = above ? given.replace(above, "").trim() : given;
  const options = optionsOf(children);
  const label = (options.find((o) => o.value === String(value ?? "")) || options[0])?.label || "";
  const long = label.length > LONG_LABEL;
  const fills = /(^|\s)(w-full|flex-1)(\s|$)/.test(className);
  return (
    <span className={`relative min-w-0 max-w-full ${above} ${fills ? "grid w-full" : "inline-grid"} ${/(^|\s)flex-1(\s|$)/.test(className) ? "flex-1" : ""}`}>
      {long && (
        <span aria-hidden="true" data-label={label}
          className={`${className} pointer-events-none !h-auto whitespace-normal wrap-anywhere !pr-8 text-left text-slate-800 [grid-area:1/1] before:content-[attr(data-label)]`} />
      )}
      <select ref={ref} title={label || undefined} value={value} {...rest}
        className={`${className} min-w-0 [grid-area:1/1] ${long ? "relative !h-full !bg-transparent !text-transparent [&>option]:text-slate-800" : ""}`}>
        {children}
      </select>
      {/* The browser draws its arrow in the text colour, which is transparent here. */}
      {long && <ChevronDown aria-hidden="true" size={14} className="pointer-events-none mr-2 self-center justify-self-end text-slate-700 [grid-area:1/1]" />}
    </span>
  );
});

export default FullLabelSelect;
