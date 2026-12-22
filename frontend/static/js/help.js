(() => {
  "use strict";
  const byId = id => document.getElementById(id);
  const chat = byId("help-chat");
  const input = chat.elements.question;
  const submit = chat.querySelector('button[type="submit"]');
  const prompts = document.querySelectorAll("[data-prompt]");
  const status = byId("help-status");
  const thread = byId("help-thread");
  let active;
  function busy(state) {
    input.readOnly = state;
    for (const button of [submit, ...prompts]) button.disabled = state;
  }
  function clear() {
    active?.abort();
    active = null;
    thread.replaceChildren();
    input.value = status.textContent = "";
    busy(false);
  }
  function cite(item, source) {
    if (!/^\/help#[a-z]+$/.test(source.url)) return;
    const passage = byId(source.url.slice(6));
    if (!passage?.classList.contains("guide-passage")) return;
    const link = document.createElement("a");
    link.href = source.url;
    link.textContent = source.title;
    link.addEventListener("click", () => { passage.open = true; });
    item.append(link);
  }
  function openGuide() {
    const passage = byId(location.hash.slice(1));
    if (passage?.classList.contains("guide-passage")) passage.open = true;
  }
  openGuide();
  window.addEventListener("hashchange", openGuide);
  window.addEventListener("pagehide", clear);
  byId("help-clear").addEventListener("click", () => { clear(); input.focus(); });
  for (const button of prompts) button.addEventListener("click", () => {
    if (active) return;
    input.value = button.textContent;
    chat.requestSubmit();
  });
  chat.addEventListener("submit", async event => {
    event.preventDefault();
    const question = input.value.trim();
    if (!question || active) return;
    const controller = new AbortController();
    active = controller;
    const timer = setTimeout(() => controller.abort(), 20000);
    busy(true);
    status.textContent = "Checking the project guide…";
    try {
      const response = await fetch("/api/chat", {
        method: "POST", headers: {"Content-Type":"application/json","X-CSRF-Token":chat.elements.csrf.value},
        credentials:"same-origin", redirect:"error", signal:controller.signal,
        body:JSON.stringify({question})
      });
      if (active !== controller) return;
      if (response.status === 429) {
        const delay = Number(response.headers.get("Retry-After")) || 60;
        status.textContent = "Chat limit reached. Try again in " + delay + " seconds or browse the guide.";
        return;
      }
      if (response.status === 401 || response.status === 403) {
        thread.replaceChildren();
        status.textContent = "Refresh the page and sign in again to use project help.";
        return;
      }
      const data = await response.json();
      if (active !== controller) return;
      if (!response.ok || typeof data.answer !== "string") throw Error();
      const item = document.createElement("article");
      if (data.sources?.length) {
        const asked = document.createElement("p");
        asked.className = "asked";
        asked.textContent = question;
        item.append(asked);
      }
      const label = document.createElement("strong");
      const answer = document.createElement("p");
      label.textContent = data.mode || "Project guide";
      answer.textContent = data.answer;
      item.append(label,answer);
      for (const source of (data.sources || [])) cite(item, source);
      thread.append(item);
      if (thread.childElementCount > 5) thread.firstElementChild.remove();
      thread.scrollTop = thread.scrollHeight;
      input.value = status.textContent = "";
    } catch {
      if (active === controller) status.textContent = "Chat is unavailable. Browse the project guide or try again.";
    } finally {
      clearTimeout(timer);
      if (active === controller) {
        active = null;
        busy(false);
        input.focus();
      }
    }
  });
})();
