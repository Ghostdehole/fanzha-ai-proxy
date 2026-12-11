(() => {
  const key = "fanzha.theme";
  const system = matchMedia("(prefers-color-scheme: dark)");
  let mode = "auto", control;

  function load() {
    try {
      const saved = localStorage.getItem(key);
      mode = saved === "dark" || saved === "light" ? saved : "auto";
    } catch { /* In private contexts the current page can still choose a theme. */ }
    apply();
  }
  function apply() {
    const effective = mode === "auto" ? (system.matches ? "dark" : "light") : mode;
    document.documentElement.dataset.theme = effective;
    if (control) control.value = mode;
  }

  load(); // Runs in the head so the first paint already uses the selected palette.
  document.addEventListener("DOMContentLoaded", () => {
    control = document.getElementById("theme-mode");
    control.value = mode;
    control.addEventListener("change", () => {
      mode = control.value;
      apply();
      try { localStorage.setItem(key, mode); } catch {}
    });
  }, {once:true});
  system.addEventListener("change", () => { if (mode === "auto") apply(); });
  window.addEventListener("storage", event => { if (event.key === key || event.key === null) load(); });
  window.addEventListener("pageshow", event => { if (event.persisted) load(); });
})();
