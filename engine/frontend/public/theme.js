// Sets the saved theme before the first paint. A file of its own, because the content policy of the
// engine allows no inline script.
try { var t = localStorage.getItem("mas.theme"); if (t === "light" || t === "dark") document.documentElement.dataset.theme = t; } catch (e) { /* storage blocked: the default stays */ }
