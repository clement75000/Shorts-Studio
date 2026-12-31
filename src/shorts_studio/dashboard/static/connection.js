// The connection in the bar at the top: is the app running, and is Claude signed in?
const connection = document.getElementById("connection");
const STOPPED = { state: "problem", label: "App stopped", detail: "The app does not answer. Start it again, and this page goes on by itself." };

async function checkConnection() {
  if (document.hidden || !connection.isConnected) return;
  let news = STOPPED;
  try {
    const answer = await fetch("/connection", { signal: AbortSignal.timeout(5000) });
    if (answer.ok) news = await answer.json();
  } catch {
    // The app was stopped.
  }
  connection.dataset.state = news.state;
  document.getElementById("connection-label").textContent = news.label;
  document.getElementById("connection-detail").textContent = news.detail;
}

checkConnection();
setInterval(checkConnection, 3000);
document.addEventListener("visibilitychange", checkConnection);
