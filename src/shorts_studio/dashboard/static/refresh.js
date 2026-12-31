// Keeps the page up to date while the worker runs, without disturbing the owner.
const page = document.getElementById("page");

// Only what the owner changed counts, not what the page filled in.
function isChanged() {
  return (
    [...page.querySelectorAll("input:not([type=hidden]), textarea")].some((i) => i.value !== i.defaultValue || i.checked !== i.defaultChecked) ||
    [...page.querySelectorAll("select")].some((menu) => {
      const usual = [...menu.options].findIndex((option) => option.defaultSelected);
      return menu.selectedIndex !== Math.max(usual, 0);
    })
  );
}

function isBusy() {
  const typed = isChanged();
  const typing = ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName);
  const selecting = !document.getSelection().isCollapsed;
  const listening = [...page.querySelectorAll("audio, video")].some((a) => !a.paused);
  return listening || typed || typing || selecting || document.hidden;
}

async function refresh() {
  if (!page.isConnected || isBusy()) return; // fullscreen.js can end this page
  try {
    const answer = await fetch(location.href);
    if (!answer.ok) return;
    const text = await answer.text();
    const fresh = new DOMParser().parseFromString(text, "text/html").getElementById("page");
    if (!fresh || isBusy()) return;
    // What the owner opened or closed stays so.
    for (const old of page.querySelectorAll("details[id]")) {
      fresh.querySelector(`#${CSS.escape(old.id)}`)?.toggleAttribute("open", old.open);
    }
    arrange(fresh);
    if (fresh.innerHTML === page.innerHTML) return;
    const focused = document.activeElement;
    const place = page.contains(focused) && (focused.id || focused.closest("details")?.id);
    const rows = () => [...page.querySelectorAll('[role="tablist"]')];
    const before = rows().map((row) => [chosenIn(row).id, row.scrollLeft]);
    page.innerHTML = fresh.innerHTML;
    // A long row of tabs stays where it was, unless the video went on to its next step.
    rows().forEach((row, i) => {
      if (chosenIn(row).id === before[i]?.[0]) row.scrollLeft = before[i][1];
      else center(row);
    });
    // Keyboard users keep their place in the tabs and in the steps.
    if (place) page.querySelector(`#${CSS.escape(place)}:is(a, button), #${CSS.escape(place)} > summary`)?.focus();
  } catch {
    // The app was stopped. The next refresh works again when it restarts.
  }
}

// Another button, such as Approve, would lose what was written under the shots and not sent.
page.addEventListener("submit", (event) => {
  const wishes = [...page.querySelectorAll("textarea[form=decision]")].some((wish) => wish.value);
  if (!wishes || event.submitter?.matches(".ask")) return;
  if (!confirm("You wrote changes for Claude and did not send them. Go on without them?")) event.preventDefault();
});

setInterval(refresh, 2000);
