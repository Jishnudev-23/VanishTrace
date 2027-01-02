// Runs before the page is drawn, so the saved theme does not flash.
document.documentElement.dataset.theme =
  localStorage.getItem("vt-theme") === "light" ? "light" : "dark";
