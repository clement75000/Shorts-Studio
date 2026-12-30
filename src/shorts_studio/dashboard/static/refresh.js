// Keeps the page up to date while the worker runs, without disturbing the owner.
const page = document.getElementById("page");

// Only what the owner changed counts, not what the page filled in.
function isChanged(place) {
  return (
    [...place.querySelectorAll("input:not([type=hidden]), textarea")].some((i) => i.value !== i.defaultValue) ||
    [...place.querySelectorAll("select")].some((menu) => {
      const usual = [...menu.options].findIndex((option) => option.defaultSelected);
      return menu.selectedIndex !== Math.max(usual, 0);
    })
  );
}

function isBusy() {
  const typed = isChanged(page);
  const typing = ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName);
  const selecting = !document.getSelection().isCollapsed;
  const listening = [...page.querySelectorAll("audio, video")].some((a) => !a.paused);
  return listening || typed || typing || selecting || document.hidden;
}

async function refresh() {
  if (isBusy()) return;
  try {
    const answer = await fetch(location.href);
    if (!answer.ok) return;
    const text = await answer.text();
    const fresh = new DOMParser().parseFromString(text, "text/html").getElementById("page");
    if (!fresh || isBusy()) return;
    for (const open of page.querySelectorAll("details[open]")) {
      fresh.querySelector(`#${open.id}`)?.setAttribute("open", "");
    }
    if (fresh.innerHTML === page.innerHTML) return;
    const step = document.activeElement?.closest("details")?.id;
    page.innerHTML = fresh.innerHTML;
    // Keyboard users keep their place in the list of steps.
    if (step) page.querySelector(`#${step} summary`)?.focus();
  } catch {
    // The app was stopped. The next refresh works again when it restarts.
  }
}

// Another button, such as Approve, would lose the shots that were changed and not saved.
page.addEventListener("submit", (event) => {
  const shots = page.querySelector("form.shots");
  if (!shots || event.target === shots || !isChanged(shots)) return;
  if (!confirm("You changed shots and did not save them. Go on, and lose these changes?")) event.preventDefault();
});

setInterval(refresh, 2000);
