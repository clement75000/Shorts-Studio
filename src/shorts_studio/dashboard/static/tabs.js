// Tabs. The address remembers the choice, such as #step-voice. Without a choice, the page of a video
// shows the step where it is now, and goes on to the next one with it.
const chosenIn = (list) => list.querySelector('[aria-selected="true"]');

function arrange(root) {
  const wanted = location.hash.slice(1);
  for (const list of root.querySelectorAll('[role="tablist"]')) {
    const tabs = [...list.querySelectorAll('[role="tab"]')];
    const panelOf = (tab) => root.querySelector(tab.getAttribute("href"));
    const inside = (tab) => wanted && (panelOf(tab).id === wanted || panelOf(tab).querySelector(`#${CSS.escape(wanted)}`));
    const chosen = tabs.find(inside) ?? tabs.find((tab) => "first" in tab.dataset) ?? tabs[0];
    for (const tab of tabs) {
      tab.setAttribute("aria-selected", tab === chosen);
      tab.tabIndex = tab === chosen ? 0 : -1;
      panelOf(tab).hidden = tab !== chosen;
      if (tab !== chosen) for (const media of panelOf(tab).querySelectorAll("audio, video")) media.pause();
    }
  }
}

// Puts the chosen tab in the middle of a row that is too long for the screen.
function center(list) {
  const tab = chosenIn(list);
  const before = tab.previousElementSibling; // the tab itself may stick to an edge, away from its place
  const start = before ? before.offsetLeft + before.offsetWidth : 0;
  list.scrollLeft = start - (list.clientWidth - tab.offsetWidth) / 2;
}

function follow() {
  arrange(document);
  document.querySelectorAll('[role="tablist"]').forEach(center);
}

document.addEventListener("click", (event) => {
  const tab = event.target.closest?.('[role="tab"]');
  if (!tab || event.ctrlKey || event.shiftKey || event.metaKey) return;
  event.preventDefault(); // the browser would scroll to the panel
  const hash = "follow" in tab.dataset ? "" : tab.hash;
  if (hash !== location.hash) history.pushState(null, "", hash || location.pathname);
  follow();
  // From far down one panel, the next one starts at its top.
  const hidden = tab.parentElement.getBoundingClientRect().bottom - document.querySelector(tab.hash).getBoundingClientRect().top;
  if (hidden > 1) scrollBy(0, -hidden);
});

document.addEventListener("keydown", (event) => {
  const tab = event.target.closest?.('[role="tab"]');
  if (!tab) return;
  const tabs = [...tab.parentElement.querySelectorAll('[role="tab"]')];
  const at = tabs.indexOf(tab);
  const next = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: -1, " ": at }[event.key];
  if (next === undefined) return;
  event.preventDefault();
  const chosen = tabs.at(next % tabs.length);
  chosen.click();
  chosen.focus({ preventScroll: true });
});

addEventListener("popstate", follow);
follow();
