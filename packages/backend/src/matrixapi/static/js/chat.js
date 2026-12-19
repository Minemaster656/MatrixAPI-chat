(() => {
  "use strict";

  const md = window.markdownit({ html: false, linkify: true, breaks: true });

  const els = {
    status: document.getElementById("status"),
    messages: document.getElementById("messages"),
    form: document.getElementById("chat-form"),
    input: document.getElementById("chat-input"),
    occupants: document.getElementById("occupants"),
    exits: document.getElementById("exits"),
    turn: document.getElementById("turn-info"),
    locName: document.getElementById("loc-name"),
    locIcon: document.getElementById("loc-icon"),
    loadMore: document.getElementById("load-more"),
    skip: document.getElementById("skip-turn"),
  };

  if (!els.messages) return;

  /** @type {Map<number, object>} */
  const messageById = new Map();
  /** Ключи (id первого сообщения) раскрытых групп системных сообщений. */
  const expandedSystemGroups = new Set();
  let currentLocation = null;
  let self = null;
  let hasMore = false;
  let ws = null;
  let pingTimer = null;
  let currentTurn = null;
  let turnDeadline = null;
  let turnTicker = null;

  // --- утилиты ---

  function setStatus(text, state) {
    els.status.textContent = text;
    els.status.className = `status status-${state}`;
  }

  function formatTime(iso) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    return date.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  }

  function makeAvatar(account, size = "sm") {
    if (account.avatar_url) {
      const img = document.createElement("img");
      img.className = `avatar avatar-${size}`;
      img.src = account.avatar_url;
      img.alt = "";
      img.loading = "lazy";
      return img;
    }
    const span = document.createElement("span");
    span.className = `avatar avatar-${size} avatar-fallback`;
    span.style.setProperty("--avatar-bg", account.accent_color);
    span.textContent = (account.display_name || "?").slice(0, 1).toUpperCase();
    span.setAttribute("aria-hidden", "true");
    return span;
  }

  function isImageIcon(icon) {
    if (typeof icon !== "string") return false;
    const value = icon.trim();
    return (
      value.toLowerCase().startsWith("data:image/") ||
      /^https?:\/\//i.test(value) ||
      value.startsWith("/") ||
      /^iVBORw0KGgo[A-Za-z0-9+/]*={0,2}$/.test(value)
    );
  }

  function iconSrc(icon) {
    const value = typeof icon === "string" ? icon.trim() : "";
    if (/^iVBORw0KGgo[A-Za-z0-9+/]*={0,2}$/.test(value)) {
      return `data:image/png;base64,${value}`;
    }
    return value;
  }

  function makeLocationIcon(icon, fallback = "") {
    if (isImageIcon(icon)) {
      const img = document.createElement("img");
      img.className = "loc-icon-img";
      img.src = iconSrc(icon);
      img.alt = "";
      img.loading = "lazy";
      return img;
    }
    return document.createTextNode(icon || fallback);
  }

  function profileLink(account, className) {
    const link = document.createElement("a");
    link.href = `/profile/${encodeURIComponent(account.handle)}`;
    link.className = className || "";
    return link;
  }

  function isSystemMessage(message) {
    return message.kind === "system" || !message.author;
  }

  function pluralRu(value, one, few, many) {
    const mod10 = value % 10;
    const mod100 = value % 100;
    if (mod10 === 1 && mod100 !== 11) return one;
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few;
    return many;
  }

  // --- мобильная клавиатура ---

  const visualViewport = window.visualViewport || null;

  function syncViewport() {
    const height = visualViewport ? visualViewport.height : window.innerHeight;
    const inset = visualViewport
      ? Math.max(
          0,
          window.innerHeight - visualViewport.height - visualViewport.offsetTop,
        )
      : 0;
    const root = document.documentElement;
    root.style.setProperty("--vvh", `${Math.round(height)}px`);
    root.style.setProperty("--keyboard-inset", `${Math.round(inset)}px`);
  }

  function ensureInputVisible() {
    if (document.activeElement !== els.input) return;
    const viewTop = visualViewport ? visualViewport.offsetTop : 0;
    const viewBottom = visualViewport
      ? visualViewport.offsetTop + visualViewport.height
      : window.innerHeight;
    const rect = els.form.getBoundingClientRect();
    const margin = 8;
    if (rect.bottom > viewBottom - margin) {
      window.scrollBy(0, rect.bottom - viewBottom + margin);
    } else if (rect.top < viewTop + margin) {
      window.scrollBy(0, rect.top - viewTop - margin);
    }
  }

  function handleViewportChange() {
    syncViewport();
    window.requestAnimationFrame(ensureInputVisible);
  }

  // --- отрисовка ---

  function renderOccupants(occupants) {
    els.occupants.replaceChildren();
    for (const account of occupants) {
      const li = document.createElement("li");
      const link = profileLink(account, "occupant");
      link.append(makeAvatar(account, "sm"));

      const name = document.createElement("span");
      name.textContent = account.display_name;
      name.style.color = account.accent_color;
      link.append(name);

      if (account.kind === "bot") {
        const badge = document.createElement("span");
        badge.className = "badge";
        badge.textContent = "бот";
        link.append(badge);
      }
      if (self && account.id === self.id) {
        const me = document.createElement("span");
        me.className = "muted";
        me.textContent = "(вы)";
        link.append(me);
      }
      li.append(link);
      els.occupants.append(li);
    }
  }

  function renderExits(exits) {
    els.exits.replaceChildren();
    for (const exit of exits) {
      const li = document.createElement("li");
      li.className = "exit";

      const button = document.createElement("button");
      button.type = "button";
      button.className = "exit-button";
      button.title = `Перейти: /go ${exit.slug}`;

      const icon = document.createElement("span");
      icon.className = "exit-icon";
      icon.append(makeLocationIcon(exit.icon, "→"));

      const name = document.createElement("span");
      name.textContent = exit.name;

      button.append(icon, name);

      if (exit.label) {
        const label = document.createElement("span");
        label.className = "muted";
        label.textContent = `· ${exit.label}`;
        button.append(label);
      }
      button.addEventListener("click", () => sendCommand(`/go ${exit.slug}`));
      li.append(button);
      els.exits.append(li);
    }
    if (exits.length === 0) {
      const li = document.createElement("li");
      li.className = "muted";
      li.textContent = "Выходов нет";
      els.exits.append(li);
    }
  }

  function applyLocation(location) {
    currentLocation = location;
    const root = document.documentElement;
    root.style.setProperty("--accent", location.accent_color);
    root.style.setProperty("--accent-hover", location.accent_color);
    root.style.setProperty("--text-primary", location.text_color);
    document.body.style.background = `linear-gradient(160deg, ${location.gradient_from}, ${location.gradient_to}) fixed`;
    els.locName.textContent = location.name;
    els.locIcon.replaceChildren();
    if (location.icon) {
      els.locIcon.append(makeLocationIcon(location.icon));
    }
    document.title = `${location.name} — MatrixAPI`;
  }

  function renderSystemMessage(message, tagName = "li") {
    const el = document.createElement(tagName);
    el.dataset.id = String(message.id);
    el.className = "msg msg-system";
    el.textContent = message.text;
    return el;
  }

  function renderMessage(message) {
    if (isSystemMessage(message)) {
      return renderSystemMessage(message, "li");
    }

    const li = document.createElement("li");
    li.dataset.id = String(message.id);

    if (message.kind === "comment") {
      li.className = "msg msg-comment";
      const time = document.createElement("span");
      time.className = "msg-time";
      time.textContent = formatTime(message.created_at);

      const author = profileLink(message.author, "msg-author");
      author.textContent = message.author.display_name;
      author.style.color = message.author.accent_color;

      const body = document.createElement("div");
      body.className = "msg-body";
      body.textContent = `// ${message.text}`;

      li.append(time, author, body);
      return li;
    }

    li.className = message.kind === "emote" ? "msg msg-emote" : "msg";

    const time = document.createElement("span");
    time.className = "msg-time";
    time.textContent = formatTime(message.created_at);

    const author = profileLink(message.author, "msg-author");
    author.textContent = message.author.display_name;
    author.style.color = message.author.accent_color;

    if (message.author.kind === "bot") {
      const badge = document.createElement("span");
      badge.className = "badge";
      badge.textContent = "бот";
      author.append(" ", badge);
    }

    const body = document.createElement("div");
    body.className = "msg-body";
    const html = md.render(message.text);
    body.innerHTML = window.DOMPurify.sanitize(html);
    if (message.kind === "emote") {
      body.classList.add("emote");
    }

    li.append(time, author, body);
    return li;
  }

  function renderSystemGroup(messages) {
    const key = String(messages[0].id);
    const collapsedMessages = messages.slice(0, -1);
    const last = messages[messages.length - 1];

    const li = document.createElement("li");
    li.className = "msg-group msg-system-group";
    li.dataset.groupKey = key;

    const details = document.createElement("details");
    details.className = "system-group-details";
    details.open = expandedSystemGroups.has(key);

    const summary = document.createElement("summary");
    summary.className = "system-group-summary";
    const count = collapsedMessages.length;
    summary.textContent = `Ещё ${count} ${pluralRu(count, "системное сообщение", "системных сообщения", "системных сообщений")}`;

    const collapsed = document.createElement("div");
    collapsed.className = "system-group-collapsed";
    for (const message of collapsedMessages) {
      collapsed.append(renderSystemMessage(message, "div"));
    }

    details.append(summary, collapsed);
    details.addEventListener("toggle", () => {
      if (details.open) expandedSystemGroups.add(key);
      else expandedSystemGroups.delete(key);
    });

    li.append(details, renderSystemMessage(last, "div"));
    return li;
  }

  function renderAllMessages() {
    const sorted = [...messageById.values()].sort((a, b) => a.id - b.id);
    const fragment = document.createDocumentFragment();
    let index = 0;
    while (index < sorted.length) {
      if (!isSystemMessage(sorted[index])) {
        fragment.append(renderMessage(sorted[index]));
        index += 1;
        continue;
      }
      let end = index + 1;
      while (end < sorted.length && isSystemMessage(sorted[end])) end += 1;
      const group = sorted.slice(index, end);
      if (group.length > 1) {
        fragment.append(renderSystemGroup(group));
      } else {
        fragment.append(renderMessage(group[0]));
      }
      index = end;
    }
    els.messages.replaceChildren(fragment);
    els.messages.scrollTop = els.messages.scrollHeight;
  }

  function addMessage(message) {
    if (messageById.has(message.id)) return;
    messageById.set(message.id, message);
    renderAllMessages();
  }

  function showEphemeral(text, variant) {
    const li = document.createElement("li");
    li.className = `msg msg-${variant}`;
    li.textContent = text;
    els.messages.append(li);
    els.messages.scrollTop = els.messages.scrollHeight;
  }

  function showEphemeralError(text) {
    showEphemeral(text, "error");
  }

  function showNotice(text) {
    showEphemeral(text, "notice");
  }

  // --- очерёдность ходов ---

  function formatCountdown(seconds) {
    const minutes = Math.floor(seconds / 60);
    const rest = seconds % 60;
    return `${minutes}:${String(rest).padStart(2, "0")}`;
  }

  let skipVisible = false;

  function setSkipVisible(visible) {
    if (!els.skip || skipVisible === visible) return;
    skipVisible = visible;
    els.skip.hidden = !visible;
    els.skip.disabled = false;
  }

  function updateTurnLabel() {
    if (!els.turn) return;
    const turn = currentTurn;
    if (!turn || !turn.order || turn.order.length === 0) {
      els.turn.textContent = "—";
      els.turn.classList.remove("turn-mine");
      setSkipVisible(false);
      return;
    }
    if (turn.free) {
      els.turn.textContent = "Свободный ход — может начать любой";
      els.turn.classList.remove("turn-mine");
      setSkipVisible(false);
      return;
    }
    const current = turn.current;
    if (!current) {
      els.turn.textContent = "—";
      els.turn.classList.remove("turn-mine");
      setSkipVisible(false);
      return;
    }
    const mine = Boolean(self && current.id === self.id);
    let text = mine ? "Ваш ход" : `Ходит ${current.display_name}`;
    if (turnDeadline) {
      const left = Math.max(0, Math.round((turnDeadline - Date.now()) / 1000));
      text += ` · ${formatCountdown(left)}`;
    }
    els.turn.textContent = text;
    els.turn.classList.toggle("turn-mine", mine);
    setSkipVisible(mine);
  }

  function renderTurn(turn) {
    currentTurn = turn || null;
    turnDeadline =
      currentTurn && currentTurn.deadline ? Date.parse(currentTurn.deadline) : null;
    updateTurnLabel();
    if (!turnTicker) {
      turnTicker = setInterval(updateTurnLabel, 1000);
    }
  }

  // --- история ---

  async function fetchHistory(before = null) {
    if (!currentLocation) return;
    const slug = currentLocation.slug;
    const params = new URLSearchParams({ limit: "50" });
    if (before != null) params.set("before", String(before));

    let response;
    try {
      response = await fetch(`/api/locations/${encodeURIComponent(slug)}/messages?${params}`);
    } catch {
      return;
    }
    if (!response.ok) return;
    const data = await response.json();
    if (!currentLocation || currentLocation.slug !== slug) return;

    hasMore = Boolean(data.has_more);
    els.loadMore.hidden = !hasMore;
    for (const message of data.messages) {
      if (!messageById.has(message.id)) messageById.set(message.id, message);
    }
    renderAllMessages();
  }

  function oldestMessageId() {
    let oldest = null;
    for (const id of messageById.keys()) {
      if (oldest === null || id < oldest) oldest = id;
    }
    return oldest;
  }

  els.loadMore.addEventListener("click", () => {
    const oldest = oldestMessageId();
    if (oldest !== null) fetchHistory(oldest);
  });

  // --- WebSocket ---

  function handleEvent(event) {
    switch (event.type) {
      case "hello": {
        self = event.self;
        const previousSlug = currentLocation ? currentLocation.slug : null;
        applyLocation(event.location);
        if (previousSlug !== event.location.slug) {
          messageById.clear();
          expandedSystemGroups.clear();
          hasMore = false;
          els.loadMore.hidden = true;
        }
        renderOccupants(event.occupants);
        renderExits(event.exits);
        renderTurn(event.turn || null);
        fetchHistory(null);
        break;
      }
      case "presence": {
        if (currentLocation && event.location === currentLocation.slug) {
          renderOccupants(event.occupants);
        }
        break;
      }
      case "message": {
        if (currentLocation && event.message.location === currentLocation.slug) {
          addMessage(event.message);
        }
        break;
      }
      case "moved": {
        applyLocation(event.location);
        renderOccupants(event.occupants);
        renderExits(event.exits);
        renderTurn(event.turn || null);
        messageById.clear();
        expandedSystemGroups.clear();
        hasMore = false;
        els.loadMore.hidden = true;
        fetchHistory(null);
        break;
      }
      case "turn": {
        renderTurn(event.turn || null);
        break;
      }
      case "notice": {
        showNotice(event.text || "");
        break;
      }
      case "error": {
        if (els.skip && !els.skip.hidden) els.skip.disabled = false;
        showEphemeralError(event.message || event.code);
        break;
      }
      default:
        break;
    }
  }

  function connect() {
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${window.location.host}/ws`);

    ws.addEventListener("open", () => {
      setStatus("онлайн", "ok");
      clearInterval(pingTimer);
      pingTimer = setInterval(() => {
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ type: "ping" }));
        }
      }, 25000);
    });

    ws.addEventListener("close", () => {
      clearInterval(pingTimer);
      setStatus("офлайн (переподключение…)", "bad");
      setTimeout(connect, 1500);
    });

    ws.addEventListener("message", (event) => {
      let data;
      try {
        data = JSON.parse(event.data);
      } catch {
        return;
      }
      if (data && typeof data === "object") handleEvent(data);
    });

    ws.addEventListener("error", () => {
      ws.close();
    });
  }

  // --- отправка ---

  function sendCommand(text) {
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      showEphemeralError("Нет соединения — команда не отправлена");
      return false;
    }
    ws.send(JSON.stringify({ type: "say", text }));
    return true;
  }

  els.form.addEventListener("submit", (event) => {
    event.preventDefault();
    const text = els.input.value.trim();
    if (!text) return;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      showEphemeralError("Нет соединения — сообщение не отправлено");
      return;
    }
    const isComment = text.startsWith("//");
    if (
      !isComment &&
      currentTurn &&
      !currentTurn.free &&
      currentTurn.current &&
      self &&
      currentTurn.current.id !== self.id
    ) {
      showEphemeralError(`Сейчас не ваш ход. Ходит ${currentTurn.current.display_name}.`);
      return;
    }
    ws.send(JSON.stringify({ type: "say", text }));
    els.input.value = "";
    els.input.focus();
  });

  if (els.skip) {
    els.skip.addEventListener("click", () => {
      if (!ws || ws.readyState !== WebSocket.OPEN) {
        showEphemeralError("Нет соединения — ход не пропущен");
        return;
      }
      els.skip.disabled = true;
      ws.send(JSON.stringify({ type: "skip" }));
    });
  }

  // --- мобильная клавиатура ---

  syncViewport();
  if (visualViewport) {
    visualViewport.addEventListener("resize", handleViewportChange);
    visualViewport.addEventListener("scroll", handleViewportChange);
  }
  window.addEventListener("resize", handleViewportChange);
  els.input.addEventListener("focus", () => {
    handleViewportChange();
    window.setTimeout(ensureInputVisible, 300);
  });
  els.input.addEventListener("blur", () => {
    window.setTimeout(syncViewport, 100);
  });

  connect();
})();
