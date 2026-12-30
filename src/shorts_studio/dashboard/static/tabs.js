// Tabs, and links that open a step. The address remembers the choice: #steps, or #step-voice.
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

function follow() {
  arrange(document);
  const step = location.hash.startsWith("#step-") && document.getElementById(location.hash.slice(1));
  if (!step) return;
  step.open = true;
  step.scrollIntoView();
}

document.addEventListener("click", (event) => {
  const link = event.target.closest?.('[role="tab"], .track a');
  if (!link?.hash || event.ctrlKey || event.shiftKey) return;
  event.preventDefault(); // the browser would scroll to the panel
  if (link.hash !== location.hash) history.pushState(null, "", link.hash);
  follow();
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
  chosen.focus();
});

addEventListener("popstate", follow);
follow();
