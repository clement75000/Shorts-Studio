// The form for a new video asks something else when the owner wants a new concept: a wish for the
// series, which may stay empty. The page is drawn again often, so nothing is kept from it.
function askForConcept() {
  const menu = document.getElementById("concept");
  if (!menu) return;
  const isNew = "isNew" in menu.selectedOptions[0].dataset;
  const theme = document.getElementById("theme");
  theme.required = !isNew;
  swap(theme, "placeholder", isNew);
  swap(document.getElementById("question"), "textContent", isNew);
  swap(document.getElementById("start"), "textContent", isNew);
}

function swap(part, what, isNew) {
  part.dataset.usual ??= part[what];
  part[what] = isNew ? part.dataset.new : part.dataset.usual;
}

document.addEventListener("change", (event) => {
  if (event.target.id === "concept") askForConcept();
});
// The browser may remember the choice when the owner comes back to the page.
addEventListener("pageshow", askForConcept);
