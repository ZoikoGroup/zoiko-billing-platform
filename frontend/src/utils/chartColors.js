// Chart colours (item 374), all from the tokens in index.css, so light and dark follow by themselves.
// Brand blue, cyan and navy first, then the calmer domain accents. Status colours are only for a status.
export const CHART_SERIES = [1, 2, 3, 4, 5, 6, 7, 8].map((n) => `var(--color-chart-${n})`);
export const CHART_GRID = "var(--color-chart-grid)";
export const STATUS_INK = {
  ready: "var(--color-status-ready)",
  watch: "var(--color-status-watch)",
  action: "var(--color-status-action)",
  late: "var(--color-status-late)",
  overdue: "var(--color-status-overdue)",
  idle: "var(--color-status-idle)",
  muted: "var(--color-status-muted)",
};
