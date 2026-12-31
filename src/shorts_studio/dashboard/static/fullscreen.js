// The full screen button. A browser leaves the full screen when it opens another page, so there the
// next pages open in a frame that fills this one. The frame stays when the full screen ends, so
// that nothing the owner typed is lost, and the next link opens normally again.
const outer = window.top.document;
const isFrame = window.top !== window;
const fullButton = document.getElementById("fullscreen");
const NEXT_PAGES = "next-pages"; // the name of the frame

function showFullscreen() {
  const label = outer.fullscreenElement ? "Leave full screen" : "Full screen";
  fullButton.setAttribute("aria-label", label);
  fullButton.title = label;
  fullButton.classList.toggle("on", Boolean(outer.fullscreenElement));
}

fullButton.hidden = !outer.fullscreenEnabled;
fullButton.addEventListener("click", () => {
  const change = outer.fullscreenElement ? outer.exitFullscreen() : outer.documentElement.requestFullscreen();
  change.catch(() => {}); // the browser refused, and the button still says so
});
const leaving = new AbortController(); // the outer page outlives the pages of the frame
outer.addEventListener("fullscreenchange", showFullscreen, { signal: leaving.signal });
addEventListener("pagehide", (event) => event.persisted || leaving.abort());
showFullscreen();

function frame() {
  const made = document.createElement("iframe");
  made.name = NEXT_PAGES;
  made.title = "Shorts Studio";
  made.addEventListener("load", () => {
    const inside = made.contentDocument;
    if (!inside || inside.URL === "about:blank") return;
    // The frame is the page now: its address and title are shown, and the old page ends.
    for (const part of [...document.body.children]) if (part !== made) part.remove();
    history.replaceState(null, "", inside.URL);
    document.title = inside.title;
    made.contentWindow.focus();
  });
  document.body.append(made);
}

// Where the next page opens: undefined means as usual.
function place() {
  if (isFrame) return outer.fullscreenElement ? undefined : "_top";
  if (!document.fullscreenElement) return undefined;
  if (!document.querySelector(`iframe[name=${NEXT_PAGES}]`)) frame();
  return NEXT_PAGES;
}

function send(part) {
  const target = place();
  if (target) part.target = target;
  else part.removeAttribute("target");
}

document.addEventListener("click", (event) => {
  const link = event.target.closest?.("a[href]");
  if (!link || event.defaultPrevented || event.ctrlKey || event.shiftKey || event.metaKey) return;
  const samePage = link.hash && link.href.split("#")[0] === location.href.split("#")[0];
  const elsewhere = link.origin !== location.origin || link.target === "_blank";
  if (!samePage && !elsewhere && !link.hasAttribute("download")) send(link);
});
document.addEventListener("submit", (event) => {
  if (!event.defaultPrevented) send(event.target);
});
