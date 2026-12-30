import { useEffect, useState } from "react";

/** Does this picture really load from its public address? (item 345). The browser asks for it the way a customer's would; nothing is
 *  sent along. `ms`: after that long it counts as not loading. A changing ending keeps an older copy from answering. */
export const pictureLoads = (url, ms = 10_000) => new Promise((resolve) => {
  const picture = new Image();
  const done = (yes) => { clearTimeout(timer); picture.onload = null; picture.onerror = null; resolve(yes); };
  const timer = setTimeout(() => done(false), ms);
  picture.onload = () => done(picture.naturalWidth > 0);
  picture.onerror = () => done(false);
  picture.referrerPolicy = "no-referrer";
  picture.src = `${url}${url.includes("?") ? "&" : "?"}check=${Date.now()}`;
});

/** "checking" | "yes" | "no"; null without an address. */
export function useLogoLoads(url) {
  const [state, setState] = useState(null);
  useEffect(() => {
    if (!url) { setState(null); return undefined; }
    let on = true;
    setState("checking");
    Promise.resolve().then(() => pictureLoads(url)).then((yes) => { if (on) setState(yes ? "yes" : "no"); });
    return () => { on = false; };
  }, [url]);
  return state;
}
