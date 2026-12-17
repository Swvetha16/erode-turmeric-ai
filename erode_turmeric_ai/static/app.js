const form = document.getElementById("chat-form");
if (form) {
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("chat-input");
    const log = document.getElementById("chat-log");
    const message = input.value.trim();
    if (!message) return;
    const user = document.createElement("div"); user.className = "user"; user.textContent = message; log.appendChild(user);
    input.value = "";
    const pending = document.createElement("div"); pending.className = "bot"; pending.textContent = "Thinking…"; log.appendChild(pending);
    try {
      const response = await fetch("/api/chat", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({message})});
      const data = await response.json(); pending.textContent = data.reply || "No response.";
    } catch { pending.textContent = "Could not connect. Please try again."; }
    log.scrollTop = log.scrollHeight;
  });
}
