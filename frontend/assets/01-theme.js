/* Light/dark theme (design system in 10-app.css).
 * Runs before Dash renders: applies the saved theme (localStorage "msp-theme") or, if none,
 * the operating system's preference, so pages never flash in the wrong theme. The navbar's
 * toggle button calls window.mspToggleTheme() through a clientside callback (layouts/shell.py). */
(function () {
  var KEY = "msp-theme";
  function preferred() {
    try {
      var saved = window.localStorage.getItem(KEY);
      if (saved === "light" || saved === "dark") { return saved; }
    } catch (e) { /* storage blocked */ }
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  function apply(theme) {
    document.documentElement.setAttribute("data-bs-theme", theme);
  }
  apply(preferred());
  window.mspToggleTheme = function () {
    var next = document.documentElement.getAttribute("data-bs-theme") === "dark" ? "light" : "dark";
    apply(next);
    try { window.localStorage.setItem(KEY, next); } catch (e) { /* storage blocked */ }
    return next;
  };
})();
