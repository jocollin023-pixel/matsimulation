// Narrow screens: the "Menu" button opens and closes the folded menu (.msp-sidebar.is-open, assets/10-app.css);
// following a menu link closes it again.
document.addEventListener("click", function (event) {
  if (!event.target.closest) { return; }
  var button = event.target.closest(".msp-nav-button");
  if (button) {
    var side = button.closest(".msp-sidebar");
    if (side) {
      var open = side.classList.toggle("is-open");
      button.setAttribute("aria-expanded", open ? "true" : "false");
    }
    return;
  }
  var link = event.target.closest(".msp-sidebar a");
  if (link) {
    var sidebar = link.closest(".msp-sidebar");
    if (sidebar) { sidebar.classList.remove("is-open"); }
  }
});
