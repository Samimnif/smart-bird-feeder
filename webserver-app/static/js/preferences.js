// Applies the display settings. Runs before the page is drawn.
window.preferences = (() => {
  const defaults = { theme: 'auto', text: 'normal', contrast: 'auto', motion: 'auto', font: 'normal' };
  const device = {
    theme: [matchMedia('(prefers-color-scheme: dark)'), 'dark', 'light'],
    contrast: [matchMedia('(prefers-contrast: more)'), 'high', 'normal'],
    motion: [matchMedia('(prefers-reduced-motion: reduce)'), 'off', 'on'],
  };

  let saved = {};
  try { saved = JSON.parse(localStorage.getItem('preferences')) || {}; } catch { /* private mode */ }
  const current = { ...defaults, ...saved };

  function apply() {
    for (const [key, value] of Object.entries(current)) {
      const [query, yes, no] = device[key] || [];
      document.documentElement.dataset[key] = value === 'auto' ? (query.matches ? yes : no) : value;
    }
    document.documentElement.dataset.bsTheme = document.documentElement.dataset.theme;
  }
  function set(changes) {
    Object.assign(current, changes);
    try { localStorage.setItem('preferences', JSON.stringify(current)); } catch { /* private mode */ }
    apply();
  }

  for (const [query] of Object.values(device)) query.addEventListener('change', apply);
  apply();
  return { current, set, reset: () => set(defaults) };
})();
