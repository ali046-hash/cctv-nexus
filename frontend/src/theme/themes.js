// The two interface themes: "Açık" (light, the default) and "Gece Modu". The choice is stored on the
// user account (server) and, for the first paint before sign-in completes, in this browser.
export const THEMES = [
  { id: "light-pro", name: "Açık", hint: "Aydınlık ekran (varsayılan)" },
  { id: "night", name: "Gece Modu", hint: "Kömür grisi, karanlık ortam için" },
];
export const DEFAULT_THEME = "light-pro";
export const NIGHT_THEME = "night";
const KEY = "cctv_theme";

// An unknown id (e.g. one of the earlier dark themes kept in a browser) falls back to the default
export function applyTheme(id) {
  const theme = THEMES.some((t) => t.id === id) ? id : DEFAULT_THEME;
  document.documentElement.dataset.theme = theme;
  try { localStorage.setItem(KEY, theme); } catch { /* private mode */ }
  return theme;
}

export function storedTheme() {
  try { return localStorage.getItem(KEY); } catch { return null; }
}

// Chart colours of the active theme (recharts takes plain colour strings)
export function chartColors() {
  const css = getComputedStyle(document.documentElement);
  const v = (name) => `rgb(${css.getPropertyValue(name).trim()})`;
  return {
    gold: v("--nx-gold"), focus: v("--nx-focus"), text: v("--nx-text"), muted: v("--nx-muted"),
    grid: v("--nx-border"), surface: v("--nx-surface"),
    series: [v("--nx-gold"), v("--c-sky-500"), v("--c-emerald-500"), v("--c-rose-500"), v("--c-violet-500"), v("--c-orange-500")],
  };
}
