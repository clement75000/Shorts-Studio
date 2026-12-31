// The dots in the bar at the top: is the app running, and is Claude signed in?
const server = document.getElementById("server");
const claude = document.querySelector(".claude-button");
const chatProblem = document.getElementById("chat-problem"); // only on the page of a video
const RUNNING = { state: "connected", label: "Server connected", detail: "The app is running and answers this page." };
const STOPPED = { state: "problem", label: "Server not connected", detail: "The app does not answer. Start it again, and this page goes on by itself." };
const UNKNOWN = { state: "problem", label: "Claude not connected", detail: "The app does not answer, so Claude cannot work. Start the app again." };

function showState(button, name, news) {
  button.dataset.state = news.state;
  button.title = news.label;
  document.getElementById(`${name}-label`).textContent = news.label;
  document.getElementById(`${name}-detail`).textContent = news.detail;
}

async function checkConnection() {
  if (document.hidden || !server.isConnected) return;
  let news = null;
  try {
    const answer = await fetch("/connection", { signal: AbortSignal.timeout(5000) });
    if (answer.ok) news = await answer.json();
  } catch {
    // The app was stopped.
  }
  showState(server, "server", news ? RUNNING : STOPPED);
  showState(claude, "claude", news ?? UNKNOWN);
  if (!chatProblem) return;
  chatProblem.hidden = (news ?? UNKNOWN).state !== "problem";
  chatProblem.textContent = (news ?? UNKNOWN).detail;
}

checkConnection();
setInterval(checkConnection, 3000);
document.addEventListener("visibilitychange", checkConnection);
