// Keeps the page up to date while the worker runs, without disturbing the owner.
const page = document.getElementById("page");

function isBusy() {
  const typed = [...page.querySelectorAll("input:not([type=hidden]), textarea")].some((i) => i.value);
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

setInterval(refresh, 2000);
