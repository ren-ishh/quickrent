// Respect explicit user preferences; new visitors see dark mode.
function getQuickRentTheme() {
  try {
    return localStorage.getItem('qr-theme') === 'light' ? 'light' : 'dark';
  } catch (_) {
    return 'dark';
  }
}

function saveQuickRentTheme(theme) {
  try { localStorage.setItem('qr-theme', theme); } catch (_) {
    // The current page remains usable when storage is blocked.
  }
}

function applyQuickRentTheme(theme) {
  const html = document.documentElement;
  const isDark = theme === 'dark';
  html.classList.toggle('dark', isDark);
  html.classList.toggle('light', !isDark);
  const sun = document.getElementById('iconSun');
  const moon = document.getElementById('iconMoon');
  if (sun) sun.classList.toggle('hidden', !isDark);
  if (moon) moon.classList.toggle('hidden', isDark);
  document.querySelectorAll('[data-theme-switch]').forEach(button => {
    button.setAttribute('aria-pressed', String(isDark));
    button.textContent = isDark ? 'Light theme' : 'Dark theme';
  });
}

function toggleTheme() {
  const theme = document.documentElement.classList.contains('dark') ? 'light' : 'dark';
  saveQuickRentTheme(theme);
  applyQuickRentTheme(theme);
}

// Runs in the document head before rendering the page.
applyQuickRentTheme(getQuickRentTheme());
window.addEventListener('DOMContentLoaded', () => {
  applyQuickRentTheme(document.documentElement.classList.contains('dark') ? 'dark' : 'light');
  document.querySelectorAll('[data-theme-switch]').forEach(button => button.addEventListener('click', toggleTheme));
});
