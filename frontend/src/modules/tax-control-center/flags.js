/* Country flags as SVG images bundled with the app (flag-icons, MIT; served from our own build, never a CDN). Windows
 * does not draw flag emojis (it prints the two letters), so every country cell uses these instead. Only the 4:3 set is
 * included; Vite emits each file as a small asset and this map holds their URLs. */
const FILES = import.meta.glob("../../../node_modules/flag-icons/flags/4x3/*.svg", { eager: true, query: "?url", import: "default" });

const BY_CODE = Object.fromEntries(Object.entries(FILES).map(([path, url]) => [
  path.slice(path.lastIndexOf("/") + 1, -4).toUpperCase(), url,
]));

/** The bundled SVG for an ISO country code ("GB"), "EU" for the European Union; null when there is none. */
export function flagUrl(code) {
  return BY_CODE[String(code || "").trim().toUpperCase()] || null;
}

export const FLAG_COUNT = Object.keys(BY_CODE).length;
