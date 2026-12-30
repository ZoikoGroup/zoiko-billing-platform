/* Item 329a: the colours of each country's flag, in one place. A new country adds one line here and its flag in CountryFlag.jsx.
 * Decoration only: a status always shows in words and an icon, and its own colour (green done, amber waiting) wins. */

export const COUNTRY_THEMES = {
  GB: { main: "#012169", colours: ["#012169", "#FFFFFF", "#C8102E"] },
  AU: { main: "#012169", colours: ["#012169", "#FFFFFF", "#E4002B"] },
  IN: { main: "#FF9933", colours: ["#FF9933", "#FFFFFF", "#138808", "#000080"] },
  US: { main: "#3C3B6E", colours: ["#3C3B6E", "#FFFFFF", "#B22234"] },
  CA: { main: "#D80621", colours: ["#D80621", "#FFFFFF", "#D80621"] },
  IE: { main: "#169B62", colours: ["#169B62", "#FFFFFF", "#FF883E"] },
};
/** How much of the main colour lies behind a selected chip (the text on it keeps its own colour). */
export const TINT_PERCENT = 7;

const NEUTRAL = { main: "#475569", colours: ["#475569", "#94A3B8"] };
export const themeOf = (code) => COUNTRY_THEMES[String(code || "").toUpperCase()] || NEUTRAL;
export const flagBand = (code) => `linear-gradient(90deg, ${themeOf(code).colours.join(", ")})`;
/** The CSS variables `.flag-accent` (index.css) draws the bar and the tint from. */
export const flagVars = (code) => ({ "--flag-band": flagBand(code), "--flag-main": themeOf(code).main, "--flag-tint": `${TINT_PERCENT}%` });
