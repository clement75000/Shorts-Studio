// A clip of the timeline opens its step in the list below.
function openStep() {
  const step = location.hash.startsWith("#step-") && document.getElementById(location.hash.slice(1));
  if (!step) return;
  step.open = true;
  step.scrollIntoView();
}

document.addEventListener("click", (event) => {
  // The same clip again: the address does not change, so there is no "hashchange".
  if (event.target.closest?.(".track a")?.hash === location.hash) openStep();
});
addEventListener("hashchange", openStep);
openStep();
