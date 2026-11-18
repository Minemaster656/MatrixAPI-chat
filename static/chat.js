const statusEl = document.getElementById("status");
const messagesEl = document.getElementById("messages");
const form = document.getElementById("form");
const textEl = document.getElementById("text");
const usernameEl = document.getElementById("username");

let ws = null;

function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws`);

  ws.addEventListener("open", () => {
    statusEl.textContent = "онлайн";
    statusEl.className = "status ok";
  });

  ws.addEventListener("close", () => {
    statusEl.textContent = "офлайн (переподключение…)";
    statusEl.className = "status bad";
    setTimeout(connect, 1500);
  });

  ws.addEventListener("message", (event) => {
    const msg = JSON.parse(event.data);
    const li = document.createElement("li");

    const time = document.createElement("span");
    time.className = "time";
    time.textContent = msg.time;

    const name = document.createElement("b");
    name.textContent = msg.username + ":";

    const text = document.createElement("span");
    text.textContent = " " + msg.text;

    li.append(time, name, text);
    messagesEl.appendChild(li);
    messagesEl.scrollTop = messagesEl.scrollHeight;
  });
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  const text = textEl.value.trim();
  if (!text || !ws || ws.readyState !== WebSocket.OPEN) return;

  ws.send(
    JSON.stringify({
      username: usernameEl.value.trim() || "Гость",
      text,
    }),
  );

  textEl.value = "";
  textEl.focus();
});

connect();
