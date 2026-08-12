const $ = (id) => document.getElementById(id);

const state = {
  events: [],
  issues: [],
  maxEventId: 0,
  lastReadEventId: Number(localStorage.getItem("jiraMonitorLastReadEventId") || 0),
  initializedReadMarker: localStorage.getItem("jiraMonitorReadMarkerInitialized") === "1",
  lastAckAt: localStorage.getItem("jiraMonitorLastAckAt") || null,
  jiraBaseUrl: "https://ytlaicloud.atlassian.net",
  soundEnabled: localStorage.getItem("jiraMonitorSound") === "1",
  notifyEnabled: localStorage.getItem("jiraMonitorNotify") === "1",
  audioCtx: null,
};

const $id = (id) => document.getElementById(id);

function esc(s) {
  return String(s ?? "")
    .replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;")
    .replaceAll('"',"&quot;").replaceAll("'","&#039;");
}

function fmtTime(v) {
  if (!v) return "-";
  try { return new Date(v).toLocaleString(); } catch { return v; }
}

function issueUrl(key) {
  return `${state.jiraBaseUrl}/browse/${encodeURIComponent(key)}`;
}

function eventLabel(e) {
  if (e.event_type === "COMMENT") return e.public ? "CUSTOMER/PUBLIC REPLY" : "INTERNAL COMMENT";
  if (e.event_type === "NEW") return "NEW TICKET";
  if (e.event_type === "REMOVED") return "REMOVED";
  if (e.event_type === "SLA_BREACHED") return "SLA BREACHED";
  return e.event_type;
}

function eventText(e) {
  if (e.event_type === "COMMENT") {
    return `${e.public ? "Customer/Public reply" : "Internal comment"} by ${e.author ?? "-"}\n${e.body ?? ""}`;
  }
  if (e.event_type === "NEW") return `New ticket entered queue\n${e.new_value ?? ""}`;
  if (e.event_type === "REMOVED") return "Ticket left monitored queue";
  if (e.event_type === "SLA_BREACHED") return "SLA breached";
  if (["STATUS","ASSIGNEE","PRIORITY"].includes(e.event_type)) {
    return `${e.field}: ${e.old_value ?? "-"} → ${e.new_value ?? "-"}\nChanged by: ${e.author ?? "-"}`;
  }
  return `${e.old_value ?? ""} → ${e.new_value ?? ""}`;
}

function eventClass(e) {
  if (e.event_type === "COMMENT" && e.public) return "event-customer";
  if (e.event_type === "COMMENT") return "event-comment";
  if (e.event_type === "STATUS") return "event-status";
  if (e.event_type === "ASSIGNEE") return "event-assignee";
  if (e.event_type === "PRIORITY") return "event-priority";
  if (e.event_type === "NEW") return "event-new";
  if (e.event_type === "REMOVED") return "event-removed";
  if (e.event_type === "SLA_BREACHED") return "event-sla";
  return "";
}

function isUnread(e) {
  return Number(e.id || 0) > state.lastReadEventId;
}

function unreadEvents() {
  return state.events.filter(isUnread);
}

function changedIssueCounts() {
  const counts = new Map();
  for (const e of unreadEvents()) {
    if (e.event_type === "REMOVED") continue;
    counts.set(e.issue_key, (counts.get(e.issue_key) || 0) + 1);
  }
  return counts;
}

function updateUnreadUI() {
  const count = unreadEvents().length;
  const ack = $("lastAck");
  if (ack) ack.textContent = state.lastAckAt ? fmtTime(state.lastAckAt) : "Monitoring started";
  $("unreadCount").textContent = count;
  $("feedUnread").textContent = `${count} NEW`;
  $("feedUnread").classList.toggle("hidden", count === 0);
  document.title = count > 0 ? `(${count}) Jira NCP Live Monitor` : "Jira NCP Live Monitor";
  renderIssues();
}

function renderEvent(e, prepend=false, pulse=false) {
  const div = document.createElement("div");
  div.dataset.eventId = e.id;
  div.className = `event ${eventClass(e)} ${isUnread(e) ? "unread" : ""} ${pulse ? "event-pulse" : ""}`;
  div.innerHTML = `
    <div class="event-top">
      <span class="event-key"><a href="${esc(issueUrl(e.issue_key))}" target="_blank" rel="noopener">${esc(e.issue_key)}</a></span>
      <span class="event-badges">
        ${isUnread(e) ? '<span class="event-new-badge">NEW</span>' : ''}
        <span class="event-type">${esc(eventLabel(e))}</span>
      </span>
    </div>
    <div class="event-time">${esc(fmtTime(e.event_time))}</div>
    <div class="event-body">${esc(eventText(e))}</div>
  `;
  const box = $("events");
  if (prepend) box.prepend(div); else box.appendChild(div);
}

function renderAllEvents() {
  $("events").innerHTML = "";
  state.events.forEach(e => renderEvent(e, false));
}

function renderIssues() {
  const counts = changedIssueCounts();
  $("pendingCount").textContent = state.issues.length;
  $("slaCount").textContent = state.issues.filter(x => x.sla_breached).length;
  $("issuesBody").innerHTML = state.issues.map(i => {
    const n = counts.get(i.issue_key) || 0;
    return `
      <tr class="${n ? "changed-row" : ""}">
        <td class="issue-key"><a href="${esc(issueUrl(i.issue_key))}" target="_blank" rel="noopener">${esc(i.issue_key)}</a></td>
        <td>${n ? `<span class="change-badge">● ${n} NEW</span>` : ""}</td>
        <td class="summary">${esc(i.summary)}</td>
        <td><span class="badge">${esc(i.status ?? "-")}</span></td>
        <td>${esc(i.assignee ?? "Unassigned")}</td>
        <td>${i.sla_breached ? '<span class="badge badge-bad">BREACHED</span>' : '<span class="badge">OK</span>'}</td>
      </tr>`;
  }).join("");
}

async function loadHealth() {
  const h = await fetch("/api/health").then(r => r.json());
  $("lastSuccess").textContent = fmtTime(h.last_success_at);
  state.jiraBaseUrl = h.jira_site_url || state.jiraBaseUrl;
  const c = $("connection");
  if (h.ok && !h.last_error) {
    c.textContent = "LIVE";
    c.className = "pill pill-ok";
  } else {
    c.textContent = h.last_error ? "ERROR" : "WAITING";
    c.className = h.last_error ? "pill pill-bad" : "pill pill-warn";
  }
}

async function loadIssues() {
  state.issues = await fetch("/api/issues").then(r => r.json());
  renderIssues();
}

async function loadEvents() {
  state.events = await fetch("/api/events?limit=100").then(r => r.json());
  state.maxEventId = Math.max(0, ...state.events.map(e => Number(e.id || 0)));

  // First visit on this browser establishes a clean baseline.
  // Existing database events are not treated as new alerts. From this moment on,
  // only events arriving after the baseline remain unread until explicitly acknowledged.
  if (!state.initializedReadMarker) {
    state.lastReadEventId = state.maxEventId;
    state.lastAckAt = new Date().toISOString();
    localStorage.setItem("jiraMonitorLastReadEventId", String(state.lastReadEventId));
    localStorage.setItem("jiraMonitorLastAckAt", state.lastAckAt);
    localStorage.setItem("jiraMonitorReadMarkerInitialized", "1");
    state.initializedReadMarker = true;
  }

  renderAllEvents();
  updateUnreadUI();
}

async function refresh() {
  try {
    await Promise.all([loadHealth(), loadIssues()]);
  } catch (e) {
    const c = $("connection");
    c.textContent = "ERROR";
    c.className = "pill pill-bad";
  }
}

function markAllRead() {
  state.lastReadEventId = Math.max(state.lastReadEventId, state.maxEventId);
  state.lastAckAt = new Date().toISOString();
  localStorage.setItem("jiraMonitorLastReadEventId", String(state.lastReadEventId));
  localStorage.setItem("jiraMonitorLastAckAt", state.lastAckAt);
  renderAllEvents();
  updateUnreadUI();
}

function shouldAlert(e) {
  return ["NEW", "COMMENT", "STATUS", "SLA_BREACHED"].includes(e.event_type);
}

function playBeep(e) {
  if (!state.soundEnabled || !shouldAlert(e)) return;
  try {
    state.audioCtx ||= new (window.AudioContext || window.webkitAudioContext)();
    const osc = state.audioCtx.createOscillator();
    const gain = state.audioCtx.createGain();
    osc.connect(gain);
    gain.connect(state.audioCtx.destination);
    osc.frequency.value = e.event_type === "SLA_BREACHED" ? 880 : 660;
    gain.gain.setValueAtTime(0.0001, state.audioCtx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.08, state.audioCtx.currentTime + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, state.audioCtx.currentTime + 0.22);
    osc.start();
    osc.stop(state.audioCtx.currentTime + 0.24);
  } catch (_) {}
}

function sendNotification(e) {
  if (!state.notifyEnabled || !shouldAlert(e) || Notification.permission !== "granted") return;
  const n = new Notification(`${e.issue_key} · ${eventLabel(e)}`, {
    body: eventText(e).slice(0, 220),
    tag: `jira-${e.id}`,
  });
  n.onclick = () => {
    window.open(issueUrl(e.issue_key), "_blank", "noopener");
    n.close();
  };
}

function updateActionButtons() {
  $("soundBtn").textContent = `Sound: ${state.soundEnabled ? "ON" : "OFF"}`;
  $("soundBtn").classList.toggle("active", state.soundEnabled);
  const notifyOn = state.notifyEnabled && Notification.permission === "granted";
  $("notifyBtn").textContent = `Desktop Notify: ${notifyOn ? "ON" : "OFF"}`;
  $("notifyBtn").classList.toggle("active", notifyOn);
}

async function toggleNotifications() {
  if (!("Notification" in window)) return;
  if (Notification.permission !== "granted") {
    const permission = await Notification.requestPermission();
    state.notifyEnabled = permission === "granted";
  } else {
    state.notifyEnabled = !state.notifyEnabled;
  }
  localStorage.setItem("jiraMonitorNotify", state.notifyEnabled ? "1" : "0");
  updateActionButtons();
}

async function toggleSound() {
  state.soundEnabled = !state.soundEnabled;
  localStorage.setItem("jiraMonitorSound", state.soundEnabled ? "1" : "0");
  if (state.soundEnabled) {
    try {
      state.audioCtx ||= new (window.AudioContext || window.webkitAudioContext)();
      await state.audioCtx.resume();
    } catch (_) {}
  }
  updateActionButtons();
}

function connectSSE() {
  const es = new EventSource("/api/stream");
  es.onopen = () => {
    const c = $("connection");
    c.textContent = "LIVE";
    c.className = "pill pill-ok";
  };
  es.onmessage = (msg) => {
    const e = JSON.parse(msg.data);
    e.id = Number(e.id || 0);
    state.maxEventId = Math.max(state.maxEventId, e.id);
    state.events.unshift(e);
    state.events = state.events.slice(0, 100);
    renderEvent(e, true, true);
    while ($("events").children.length > 100) {
      $("events").removeChild($("events").lastElementChild);
    }
    updateUnreadUI();
    playBeep(e);
    sendNotification(e);
    refresh();
  };
  es.onerror = () => {
    const c = $("connection");
    c.textContent = "RECONNECTING";
    c.className = "pill pill-warn";
  };
}

(async function main() {
  $("markReadBtn").addEventListener("click", markAllRead);
  $("notifyBtn").addEventListener("click", toggleNotifications);
  $("soundBtn").addEventListener("click", toggleSound);
  updateActionButtons();
  await loadEvents();
  await refresh();
  connectSSE();
  setInterval(refresh, 20000);
})();
