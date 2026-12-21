// Dark by default; a previously selected light or dark theme still wins.
const QUICKRENT_THEME_KEY = 'qr-theme';

function getQuickRentTheme() {
  return document.documentElement.classList.contains('light') ? 'light' : 'dark';
}

function syncQuickRentThemeControls() {
  const dark = getQuickRentTheme() === 'dark';
  const sun = document.getElementById('iconSun');
  const moon = document.getElementById('iconMoon');
  const toggle = document.getElementById('themeToggle');
  if (sun) sun.classList.toggle('hidden', !dark);
  if (moon) moon.classList.toggle('hidden', dark);
  if (toggle) toggle.setAttribute('aria-label', dark ? 'Switch to light mode' : 'Switch to dark mode');
  for (const mode of ['light', 'dark']) {
    const control = document.getElementById(mode === 'light' ? 'themeLight' : 'themeDark');
    if (!control) continue;
    const selected = mode === getQuickRentTheme();
    control.setAttribute('aria-pressed', String(selected));
    control.style.borderColor = selected ? 'var(--text-primary)' : 'var(--border)';
  }
}

function applyQuickRentTheme(theme, remember = false) {
  const mode = theme === 'light' ? 'light' : 'dark';
  const classes = document.documentElement.classList;
  classes.toggle('dark', mode === 'dark');
  classes.toggle('light', mode === 'light');
  if (remember) {
    try { localStorage.setItem(QUICKRENT_THEME_KEY, mode); } catch (_) {}
  }
  syncQuickRentThemeControls();
}

function toggleTheme() {
  applyQuickRentTheme(getQuickRentTheme() === 'dark' ? 'light' : 'dark', true);
}

(() => {
  let saved;
  try { saved = localStorage.getItem(QUICKRENT_THEME_KEY); } catch (_) {}
  applyQuickRentTheme(saved);
  document.addEventListener('DOMContentLoaded', syncQuickRentThemeControls);
})();
