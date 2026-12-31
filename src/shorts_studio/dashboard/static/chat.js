// The conversations with Claude, beside the page. It only shows them, and never sends anything.
const panel = document.getElementById("chat");
const button = document.getElementById("chat-button");
const list = document.getElementById("chat-list");
const menu = document.getElementById("chat-menu");
const note = document.getElementById("chat-note");
const NAMES = { question: "The app asks", text: "Claude", thinking: "Claude thinks", answer: "Claude's answer", stopped: "Stopped", result: "Result" };
const CLOSED = ["question", "thinking", "answer", "result"]; // long, so opened with a click
const MOST_SHOWN = 1500;
let shown = null; // the conversation on the screen, such as script/2
let next = null;
let loading = false;

function add(name, text, className) {
  const made = document.createElement(name);
  made.textContent = text; // never HTML: Claude and web pages wrote it
  if (className) made.className = className;
  return made;
}

function draw(message) {
  const item = add("li", "", message.kind);
  if (message.kind === "start") {
    item.append(add("h3", message.text || "Claude"), add("time", new Date(message.at).toLocaleTimeString()));
  } else if (message.kind === "tool") {
    item.append(add("strong", message.name), add("code", message.text));
  } else if (CLOSED.includes(message.kind)) {
    const box = document.createElement("details");
    box.append(add("summary", `${NAMES[message.kind]} (${message.text.length.toLocaleString()} characters)`), add("pre", message.text));
    item.append(box);
  } else {
    item.append(add("strong", NAMES[message.kind] ?? message.kind), add("p", message.text));
  }
  return item;
}

function fillMenu(chats, at) {
  const wanted = JSON.stringify(chats);
  if (menu.dataset.chats !== wanted) {
    menu.dataset.chats = wanted;
    const chosen = menu.value;
    menu.replaceChildren(new Option("Follow what runs now", ""), ...chats.map((chat) => new Option(chat.label, chat.at)));
    menu.value = chats.some((chat) => chat.at === chosen) ? chosen : "";
  }
  menu.hidden = !chats.length;
  menu.options[0].text = at && !menu.value ? `Newest: ${chats.find((chat) => chat.at === at)?.label ?? ""}` : "Follow the newest";
}

async function load() {
  if (loading || !panel.isConnected || panel.hidden || document.hidden || !document.getSelection().isCollapsed) return;
  loading = true;
  try {
    const wanted = menu.value;
    const ask = new URLSearchParams();
    if (wanted) ask.set("at", wanted);
    if (shown && (!wanted || wanted === shown)) {
      ask.set("seen", shown);
      ask.set("after", next);
    }
    const answer = await fetch(`${panel.dataset.address}?${ask}`);
    if (!answer.ok) return;
    const news = await answer.json();
    if (wanted !== menu.value) return; // another one was chosen while this was loading
    fillMenu(news.chats, news.at);
    const atEnd = list.scrollHeight - list.scrollTop - list.clientHeight < 60;
    const isNew = news.at !== shown;
    if (isNew) {
      list.replaceChildren();
      if (news.skipped) list.append(add("li", `${news.skipped.toLocaleString()} older messages are not shown.`, "when"));
    }
    list.append(...news.messages.map(draw));
    while (list.children.length > MOST_SHOWN) list.firstChild.remove();
    [shown, next] = [news.at, news.next];
    note.textContent = !news.at
      ? "Claude has not said anything for this video yet. Conversations are kept from this version of the app on."
      : news.running ? "Claude is working. New messages appear by themselves." : "This conversation is finished.";
    if (isNew || atEnd) list.scrollTop = list.scrollHeight;
  } catch {
    // The app was stopped. The next try works again when it restarts.
  } finally {
    loading = false;
  }
}

function show(open) {
  panel.hidden = !open;
  document.body.classList.toggle("with-chat", open);
  button.setAttribute("aria-expanded", open);
  localStorage.setItem("chat", open ? "open" : "hidden");
  if (open) load();
}

button.addEventListener("click", () => show(panel.hidden));
document.getElementById("chat-close").addEventListener("click", () => {
  show(false);
  button.focus();
});
menu.addEventListener("change", load);
show(localStorage.getItem("chat") === "open");
setInterval(load, 2000);
