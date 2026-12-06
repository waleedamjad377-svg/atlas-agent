// Atlas web UI: React without a build step.
// `htm` gives JSX-like templates in plain JavaScript: html`<div>${x}</div>`.
import React, { useEffect, useRef, useState } from "https://esm.sh/react@18.3.1";
import { createRoot } from "https://esm.sh/react-dom@18.3.1/client?deps=react@18.3.1";
import htm from "https://esm.sh/htm@3.1.1";

const html = htm.bind(React.createElement);

// --- talking to the FastAPI backend ------------------------------------------

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}

// --- small helpers -------------------------------------------------------------

function isoDate(d) {
  // Local date as YYYY-MM-DD (toISOString would use UTC and can be off by a day).
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
const TODAY = isoDate(new Date());

function daysFromToday(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  const today = new Date(); today.setHours(0, 0, 0, 0);
  return Math.round((new Date(y, m - 1, d) - today) / 86400000);
}

function dueLabel(iso) {
  const n = daysFromToday(iso);
  if (n < 0) return { text: n === -1 ? "1 day overdue" : `${-n} days overdue`, cls: "late" };
  if (n === 0) return { text: "due today", cls: "soon" };
  if (n === 1) return { text: "due tomorrow", cls: "soon" };
  const [y, m, d] = iso.split("-").map(Number);
  const date = new Date(y, m - 1, d);
  if (n < 7) return { text: `due ${date.toLocaleDateString(undefined, { weekday: "long" })}`, cls: n <= 2 ? "soon" : "" };
  return { text: `due ${date.toLocaleDateString(undefined, { month: "short", day: "numeric" })}`, cls: "" };
}

// What each tool call means, in plain words, for the little "step" chips.
const STEPS = {
  get_week_overview: ["📅", "Checked your week"],
  search_messages: ["🔎", "Searched messages"],
  read_message: ["✉️", "Read a message"],
  add_task: ["➕", "Added a task"],
  list_tasks: ["📋", "Looked at tasks"],
  complete_task: ["✅", "Completed a task"],
  save_plan: ["🗓️", "Proposed a plan"],
  save_reply_draft: ["✍️", "Drafted a reply"],
  list_drafts: ["📝", "Checked drafts"],
  remember_preference: ["💡", "Suggested a preference"],
  list_preferences: ["💡", "Checked your preferences"],
};

// Turn the plan text ("2026-12-07 Monday:\n- Start [#3]") into day objects.
function parsePlan(text) {
  const days = [];
  const summary = [];
  for (const raw of (text || "").split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const m = line.match(/^\W*(\d{4}-\d{2}-\d{2})\W*([A-Za-z]+)?\W*:?\**\s*(.*)$/);
    if (m) {
      days.push({ date: m[1], items: [] });
      const rest = m[3].replace(/^[-•*]\s*/, "").trim();
      if (rest) days[days.length - 1].items.push(rest);
    } else if (/^[-•*]\s+/.test(line) && days.length) {
      days[days.length - 1].items.push(line.replace(/^[-•*]\s+/, ""));
    } else {
      summary.push(line.replace(/^\**|\**$/g, ""));
    }
  }
  return { days, summary: summary.join(" ") };
}

// --- components ----------------------------------------------------------------

function TaskRefs({ text, titles }) {
  // "Draft intro for [#3]" -> "Draft intro for" + a pill showing task 3's title.
  // If the sentence already names the task, the pill just shows "#3" so the title isn't repeated.
  const plain = text.toLowerCase();
  return text.split(/(\[#\d+\])/).map((part, i) => {
    const m = part.match(/^\[#(\d+)\]$/);
    if (!m) return part;
    const title = titles[m[1]];
    const named = title && plain.includes(title.toLowerCase());
    return html`<span key=${i} class=${named ? "ref short" : "ref"} title=${title || ""}>${named || !title ? `#${m[1]}` : title}</span>`;
  });
}

function PlanView({ text, titles }) {
  const { days, summary } = parsePlan(text);
  if (!days.length) return html`<pre>${text}</pre>`;
  return html`<div class="plan">
    ${days.map((day) => {
      const [y, m, d] = day.date.split("-").map(Number);
      const date = new Date(y, m - 1, d);
      const restful = day.items.every((i) => /rest|free|recharge|relax|no tasks/i.test(i) && !/\[#/.test(i));
      return html`<div key=${day.date} class=${`day${day.date === TODAY ? " today" : ""}${restful ? " rest" : ""}`}>
        <div class="day-date">
          <div class="wd">${date.toLocaleDateString(undefined, { weekday: "short" })}</div>
          <div class="num">${d}</div>
        </div>
        <ul>${day.items.map((item, i) => html`<li key=${i}><${TaskRefs} text=${item} titles=${titles} /></li>`)}</ul>
      </div>`;
    })}
    ${summary && html`<div class="plan-summary">${summary}</div>`}
  </div>`;
}

function EmailView({ to, subject, body, children }) {
  return html`<div class="email">
    <div class="email-meta"><div>To <b>${to}</b></div><div>Subject <b>${subject}</b></div></div>
    <pre>${body}</pre>
    ${children}
  </div>`;
}

function Steps({ tools }) {
  if (!tools?.length) return null;
  return html`<div class="steps">
    ${tools.map((t, i) => {
      const [icon, label] = STEPS[t.name] || ["⚙️", t.name];
      return html`<span key=${i} class="step" title=${`${t.name}(${JSON.stringify(t.args)})`}>${icon} ${label}</span>`;
    })}
  </div>`;
}

function ApprovalCard({ approval, onAnswer, busy, titles }) {
  const [rejecting, setRejecting] = useState(false);
  const [feedback, setFeedback] = useState("");
  const { tool, args } = approval;

  let title, body;
  if (tool === "save_plan") {
    title = "Save this plan for your week?";
    body = html`<${PlanView} text=${args.plan} titles=${titles} />`;
  } else if (tool === "save_reply_draft") {
    title = "Save this reply draft?";
    body = html`<${EmailView} to=${args.to} subject=${args.subject} body=${args.body} />`;
  } else if (tool === "remember_preference") {
    title = "Remember this about you?";
    body = html`<div class="pref-proposal">💡 ${args.text}</div>
      <div class="approval-note">Atlas will follow this in every future plan. You can delete it any time in the "You" tab.</div>`;
  } else {
    title = `Run ${tool}?`;
    body = html`<pre>${JSON.stringify(args, null, 2)}</pre>`;
  }

  return html`<div class="approval">
    <div class="approval-head">
      <span class="badge">Needs your approval</span>
      <span class="approval-title">${title}</span>
    </div>
    ${body}
    ${tool === "save_reply_draft" && html`<div class="approval-note">Atlas never sends email. Approved drafts are saved for you to send.</div>`}
    ${rejecting && html`<textarea autoFocus placeholder="What should Atlas change? (optional)"
      value=${feedback} onInput=${(e) => setFeedback(e.target.value)} />`}
    <div class="buttons">
      ${rejecting
        ? html`
          <button class="btn ghost" disabled=${busy} onClick=${() => setRejecting(false)}>Back</button>
          <button class="btn" disabled=${busy} onClick=${() => onAnswer(false, feedback)}>Send feedback</button>`
        : html`
          <button class="btn ghost" disabled=${busy} onClick=${() => setRejecting(true)}>Reject</button>
          <button class="btn success" disabled=${busy} onClick=${() => onAnswer(true, "")}>Approve</button>`}
    </div>
  </div>`;
}

const SUGGESTIONS = [
  ["Plan my week", "A day-by-day plan from your tasks"],
  ["Any deadlines in my email?", "Find due dates and add them as tasks"],
  ["Draft a reply to Hamza saying Wednesday 4pm works", "You approve it before it's saved"],
];

function Welcome({ onPick, name }) {
  return html`<div class="welcome">
    <div class="logo">A</div>
    <h3>${name ? `Hi ${name}, what's on this week?` : "What's on this week?"}</h3>
    <p>Atlas reads your messages, keeps your tasks and plans your week. It always asks before saving anything.</p>
    <div class="suggestions">
      ${SUGGESTIONS.map(([text, hint]) => html`<button key=${text} class="suggestion" onClick=${() => onPick(text)}>
        ${text}<small>${hint}</small>
      </button>`)}
    </div>
  </div>`;
}

function Chat({ onChange, titles, name }) {
  const [messages, setMessages] = useState([]);   // {role: "user"|"atlas"|"error", text, tools}
  const [approval, setApproval] = useState(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const bottom = useRef(null);

  useEffect(() => {
    // A fresh page starts a fresh conversation, so the server never holds an
    // approval the page can't show. Anything unapproved is simply not saved.
    api("/api/reset", {}).catch(() => {});
  }, []);

  useEffect(() => {
    // A block body matters here: scrollIntoView() returns a Promise in new
    // browsers, and React would try to call a returned value as cleanup.
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, approval, busy]);

  // Both /api/chat and /api/approve answer the same way: done, or needs_approval.
  async function handle(request) {
    setBusy(true);
    try {
      const res = await request;
      if (res.status === "done") {
        setMessages((m) => [...m, { role: "atlas", text: res.reply, tools: res.tools }]);
        setApproval(null);
      } else {
        if (res.tools.length) setMessages((m) => [...m, { role: "atlas", text: "", tools: res.tools }]);
        setApproval(res.approval);
      }
    } catch (e) {
      setMessages((m) => [...m, { role: "error", text: e.message }]);
      setApproval(null);
    } finally {
      setBusy(false);
      onChange();  // tasks, plan or drafts may have changed
    }
  }

  function sendText(text) {
    text = text.trim();
    if (!text || busy || approval) return;
    setMessages((m) => [...m, { role: "user", text }]);
    setInput("");
    handle(api("/api/chat", { message: text }));
  }

  function answer(approved, feedback) {
    setMessages((m) => [...m, { role: "user", text: approved ? "✓ Approved" : `✗ Rejected${feedback ? `: ${feedback}` : ""}` }]);
    setApproval(null);
    handle(api("/api/approve", { approved, feedback }));
  }

  async function newChat() {
    await api("/api/reset", {});
    setMessages([]);
    setApproval(null);
  }

  return html`<section class="card chat">
    <div class="card-head">
      <h2>Chat</h2>
      <button class="btn ghost sm" onClick=${newChat} disabled=${busy || !messages.length}>New chat</button>
    </div>
    <div class="messages">
      ${messages.length === 0 && !busy && html`<${Welcome} onPick=${sendText} name=${name} />`}
      ${messages.map((m, i) => html`<div key=${i} class=${`row ${m.role}`}>
        <div class="avatar">${m.role === "user" ? (name || "You")[0].toUpperCase() : "A"}</div>
        <div class="stack">
          <${Steps} tools=${m.tools} />
          ${m.text && html`<div class="bubble">${m.text}</div>`}
        </div>
      </div>`)}
      ${approval && html`<${ApprovalCard} approval=${approval} onAnswer=${answer} busy=${busy} titles=${titles} />`}
      ${busy && html`<div class="row atlas"><div class="avatar">A</div>
        <div class="bubble typing"><span></span><span></span><span></span></div></div>`}
      <div ref=${bottom}></div>
    </div>
    <form class="composer" onSubmit=${(e) => { e.preventDefault(); sendText(input); }}>
      <input value=${input} onInput=${(e) => setInput(e.target.value)}
        placeholder=${approval ? "Approve or reject the card above first" : "Ask Atlas anything about your week…"}
        disabled=${busy || !!approval} />
      <button class="btn" disabled=${busy || !!approval || !input.trim()}>Send</button>
    </form>
  </section>`;
}

function Tasks({ tasks, onChange }) {
  const [leaving, setLeaving] = useState(null);

  async function complete(id) {
    setLeaving(id);  // fade it out, then actually complete it
    await new Promise((r) => setTimeout(r, 220));
    await api(`/api/tasks/${id}/complete`, {});
    setLeaving(null);
    onChange();
  }

  if (!tasks.length) return html`<div class="empty"><span class="big">🎉</span>No open tasks.<br/>Ask Atlas to check your email for deadlines.</div>`;
  return html`<ul class="tasks">
    ${tasks.map((t) => {
      const due = t.due_date && dueLabel(t.due_date);
      return html`<li key=${t.id} class=${`task${leaving === t.id ? " leaving" : ""}`}>
        <button class="check" title="Mark as done" onClick=${() => complete(t.id)}></button>
        <div>
          <div class="task-title">${t.title}</div>
          <div class="task-meta">
            ${due && html`<span class=${`due ${due.cls}`}>${due.text}</span>`}
            <span>#${t.id}</span>
          </div>
        </div>
      </li>`;
    })}
  </ul>`;
}

function Drafts({ drafts }) {
  const [copied, setCopied] = useState(null);

  async function copy(d) {
    await navigator.clipboard.writeText(d.body);
    setCopied(d.id);
    setTimeout(() => setCopied(null), 1500);
  }

  if (!drafts.length) return html`<div class="empty"><span class="big">✍️</span>No drafts yet.<br/>Approved reply drafts appear here for you to send.</div>`;
  return drafts.map((d) => html`<div key=${d.id} class="draft">
    <${EmailView} to=${d.to_addr} subject=${d.subject} body=${d.body}>
      <div class="actions">
        <button class="btn ghost sm" onClick=${() => copy(d)}>${copied === d.id ? "✓ Copied" : "Copy text"}</button>
      </div>
    <//>
  </div>`);
}

const PREF_EXAMPLES = ["No work on Sundays", "I study best in the mornings", "Max 3 hours of work on Fridays"];

function Preferences({ preferences, onChange }) {
  // Things you type here are your own words, so they're saved straight away.
  // When Atlas suggests one in chat, it goes through the approval card instead.
  const [text, setText] = useState("");
  const [error, setError] = useState("");

  async function add(value) {
    if (!value.trim()) return;
    try {
      await api("/api/preferences", { text: value });
      setText(""); setError("");
      onChange();
    } catch (e) {
      setError(e.message);
    }
  }

  async function remove(id) {
    await fetch(`/api/preferences/${id}`, { method: "DELETE" });
    onChange();
  }

  return html`<div class="prefs">
    <p class="prefs-intro">Atlas follows these every time it plans your week.</p>
    <form class="pref-add" onSubmit=${(e) => { e.preventDefault(); add(text); }}>
      <input value=${text} placeholder="e.g. No work on Sundays" onInput=${(e) => setText(e.target.value)} />
      <button class="btn sm" disabled=${!text.trim()}>Add</button>
    </form>
    ${error && html`<div class="pref-error">${error}</div>`}
    ${preferences.length
      ? preferences.map((p) => html`<div key=${p.id} class="pref">
          <span>💡 ${p.text}</span>
          <button class="icon-btn sm" title="Forget this" aria-label=${`Forget: ${p.text}`} onClick=${() => remove(p.id)}>✕</button>
        </div>`)
      : html`<div class="empty small">
          Nothing yet. Try one of these, or just tell Atlas in chat:
          <div class="pref-examples">
            ${PREF_EXAMPLES.map((ex) => html`<button key=${ex} class="chip" onClick=${() => add(ex)}>+ ${ex}</button>`)}
          </div>
        </div>`}
  </div>`;
}

function Sidebar({ data, onChange, titles }) {
  const [tab, setTab] = useState("tasks");
  const overdue = data.tasks.filter((t) => t.due_date && daysFromToday(t.due_date) < 0).length;
  const thisWeek = data.tasks.filter((t) => t.due_date && daysFromToday(t.due_date) >= 0 && daysFromToday(t.due_date) < 7).length;
  const tabs = [["tasks", "Tasks", data.tasks.length], ["plan", "Plan", null], ["drafts", "Drafts", data.drafts.length], ["you", "You", data.preferences.length]];

  return html`<aside class="card side">
    <div class="stats">
      <div class="stat"><div class="n">${data.tasks.length}</div><div class="l">open tasks</div></div>
      <div class="stat"><div class="n">${thisWeek}</div><div class="l">due this week</div></div>
      <div class=${`stat${overdue ? " alert" : ""}`}><div class="n">${overdue}</div><div class="l">overdue</div></div>
    </div>
    <div class="tabs">
      ${tabs.map(([key, label, count]) => html`<button key=${key}
        class=${tab === key ? "tab active" : "tab"} onClick=${() => setTab(key)}>
        ${label}${count ? html`<span class="count">${count}</span>` : ""}
      </button>`)}
    </div>
    <div class="tab-body">
      ${tab === "tasks" && html`<${Tasks} tasks=${data.tasks} onChange=${onChange} />`}
      ${tab === "plan" && (data.plan
        ? html`<${PlanView} text=${data.plan.content} titles=${titles} />`
        : html`<div class="empty"><span class="big">🗓️</span>No saved plan yet.<br/>Ask Atlas to plan your week.</div>`)}
      ${tab === "drafts" && html`<${Drafts} drafts=${data.drafts} />`}
      ${tab === "you" && html`<${Preferences} preferences=${data.preferences} onChange=${onChange} />`}
    </div>
  </aside>`;
}

function ThemeToggle() {
  const [theme, setTheme] = useState(document.documentElement.dataset.theme);
  function toggle() {
    const next = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("atlas-theme", next);
    setTheme(next);
  }
  return html`<button class="icon-btn" onClick=${toggle} title="Switch theme" aria-label="Switch theme">
    ${theme === "dark" ? "☀️" : "🌙"}
  </button>`;
}

function App() {
  const [status, setStatus] = useState(null);
  const [data, setData] = useState({ tasks: [], plan: null, drafts: [], preferences: [] });
  const [allTasks, setAllTasks] = useState([]);

  async function refresh() {
    const [tasks, all, plan, drafts, preferences] = await Promise.all([
      api("/api/tasks"), api("/api/tasks?include_done=true"), api("/api/plan"), api("/api/drafts"),
      api("/api/preferences"),
    ]);
    setData({ tasks, plan, drafts, preferences });
    setAllTasks(all);
  }

  useEffect(() => {
    api("/api/status").then(setStatus);
    refresh();
  }, []);

  // Task id -> title, so plans can show "OS Assignment 3" instead of "[#3]".
  const titles = Object.fromEntries(allTasks.map((t) => [String(t.id), t.title]));
  const name = status?.user_name || "";

  return html`<div class="app">
    <header>
      <div class="logo">A</div>
      <div class="brand"><h1>Atlas</h1><p>Your weekly planning agent</p></div>
      <div class="header-right">
        ${status && html`
          <span class="pill hide-sm"><span class="dot"></span>${status.provider}</span>
          <span class="pill" title="Where Atlas reads your messages from">
            <span class=${status.sources.length ? "dot" : "dot off"}></span>
            ${status.sources.length ? status.sources.join(" · ") : "no message sources"}
          </span>`}
        <${ThemeToggle} />
      </div>
    </header>
    <main>
      <${Chat} onChange=${refresh} titles=${titles} name=${name} />
      <${Sidebar} data=${data} onChange=${refresh} titles=${titles} />
    </main>
  </div>`;
}

createRoot(document.getElementById("root")).render(html`<${App} />`);
