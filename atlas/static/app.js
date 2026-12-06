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

// --- components ----------------------------------------------------------------

function ToolChips({ tools }) {
  if (!tools?.length) return null;
  return html`<div class="tools">
    ${tools.map((t, i) => html`<span key=${i} class="chip" title=${JSON.stringify(t.args)}>${t.name}</span>`)}
  </div>`;
}

function ApprovalCard({ approval, onAnswer, busy }) {
  const [rejecting, setRejecting] = useState(false);
  const [feedback, setFeedback] = useState("");
  const { tool, args } = approval;
  const isDraft = tool === "save_reply_draft";

  return html`<div class="approval">
    <div class="approval-title">
      ${isDraft ? "Atlas wants to save this reply draft (it will NOT be sent)"
                : tool === "save_plan" ? `Atlas wants to save this plan (week of ${args.week_start})`
                : `Atlas wants to run ${tool}`}
    </div>
    ${isDraft && html`<div class="meta">To: ${args.to}<br/>Subject: ${args.subject}</div>`}
    <pre>${isDraft ? args.body : tool === "save_plan" ? args.plan : JSON.stringify(args, null, 2)}</pre>
    ${rejecting
      ? html`<div class="feedback">
          <textarea placeholder="What should change? (optional)" value=${feedback}
            onInput=${(e) => setFeedback(e.target.value)} />
          <div class="buttons">
            <button class="secondary" disabled=${busy} onClick=${() => setRejecting(false)}>Back</button>
            <button disabled=${busy} onClick=${() => onAnswer(false, feedback)}>Send to Atlas</button>
          </div>
        </div>`
      : html`<div class="buttons">
          <button class="secondary" disabled=${busy} onClick=${() => setRejecting(true)}>Reject</button>
          <button class="approve" disabled=${busy} onClick=${() => onAnswer(true, "")}>Approve</button>
        </div>`}
  </div>`;
}

function Chat({ onChange }) {
  const [messages, setMessages] = useState([]);   // {role: "user"|"atlas"|"error", text, tools}
  const [approval, setApproval] = useState(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const bottom = useRef(null);

  useEffect(() => {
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

  function send(e) {
    e.preventDefault();
    const text = input.trim();
    if (!text || busy || approval) return;
    setMessages((m) => [...m, { role: "user", text }]);
    setInput("");
    handle(api("/api/chat", { message: text }));
  }

  function answer(approved, feedback) {
    setMessages((m) => [...m, { role: "user", text: approved ? "Approved" : `Rejected${feedback ? `: ${feedback}` : ""}` }]);
    setApproval(null);
    handle(api("/api/approve", { approved, feedback }));
  }

  async function newChat() {
    await api("/api/reset", {});
    setMessages([]);
    setApproval(null);
  }

  return html`<section class="chat">
    <div class="chat-head">
      <h2>Chat</h2>
      <button class="secondary small" onClick=${newChat} disabled=${busy}>New chat</button>
    </div>
    <div class="messages">
      ${messages.length === 0 && html`<div class="hint">
        Try <em>"plan my week"</em>, <em>"any deadlines in my email?"</em> or
        <em>"draft a reply to Hamza saying Wednesday 4pm works"</em>.
      </div>`}
      ${messages.map((m, i) => html`<div key=${i} class=${`msg ${m.role}`}>
        <${ToolChips} tools=${m.tools} />
        ${m.text && html`<div class="bubble">${m.text}</div>`}
      </div>`)}
      ${approval && html`<${ApprovalCard} approval=${approval} onAnswer=${answer} busy=${busy} />`}
      ${busy && html`<div class="msg atlas"><div class="bubble thinking">Atlas is thinking…</div></div>`}
      <div ref=${bottom}></div>
    </div>
    <form class="composer" onSubmit=${send}>
      <input value=${input} onInput=${(e) => setInput(e.target.value)}
        placeholder=${approval ? "Approve or reject above first" : "Message Atlas"}
        disabled=${busy || !!approval} />
      <button disabled=${busy || !!approval || !input.trim()}>Send</button>
    </form>
  </section>`;
}

function Tasks({ tasks, onChange }) {
  async function complete(id) {
    await api(`/api/tasks/${id}/complete`, {});
    onChange();
  }
  if (!tasks.length) return html`<p class="empty">No open tasks.</p>`;
  return html`<ul class="tasks">
    ${tasks.map((t) => html`<li key=${t.id}>
      <input type="checkbox" onChange=${() => complete(t.id)} title="Mark done" />
      <div><div>${t.title} <span class="id">#${t.id}</span></div>
        ${t.due_date && html`<div class="due">due ${t.due_date}</div>`}</div>
    </li>`)}
  </ul>`;
}

function Drafts({ drafts }) {
  if (!drafts.length) return html`<p class="empty">No drafts yet. Approved reply drafts appear here for you to send.</p>`;
  return drafts.map((d) => html`<div key=${d.id} class="draft">
    <div class="meta">To: ${d.to_addr}<br/>Subject: ${d.subject}</div>
    <pre>${d.body}</pre>
    <button class="secondary small" onClick=${() => navigator.clipboard.writeText(d.body)}>Copy text</button>
  </div>`);
}

function SidePanel({ data, onChange }) {
  const [tab, setTab] = useState("tasks");
  return html`<aside class="side">
    <div class="tabs">
      ${["tasks", "plan", "drafts"].map((t) => html`<button key=${t}
        class=${tab === t ? "tab active" : "tab"} onClick=${() => setTab(t)}>${t[0].toUpperCase() + t.slice(1)}</button>`)}
    </div>
    <div class="tab-body">
      ${tab === "tasks" && html`<${Tasks} tasks=${data.tasks} onChange=${onChange} />`}
      ${tab === "plan" && (data.plan
        ? html`<div><div class="meta">Week of ${data.plan.week_start}</div><pre>${data.plan.content}</pre></div>`
        : html`<p class="empty">No saved plan yet. Ask Atlas to plan your week.</p>`)}
      ${tab === "drafts" && html`<${Drafts} drafts=${data.drafts} />`}
    </div>
  </aside>`;
}

function App() {
  const [status, setStatus] = useState(null);
  const [data, setData] = useState({ tasks: [], plan: null, drafts: [] });

  async function refresh() {
    const [tasks, plan, drafts] = await Promise.all([api("/api/tasks"), api("/api/plan"), api("/api/drafts")]);
    setData({ tasks, plan, drafts });
  }

  useEffect(() => {
    api("/api/status").then(setStatus);
    refresh();
  }, []);

  return html`<div class="app">
    <header>
      <h1>Atlas</h1>
      ${status && html`<span class="status">
        ${status.provider} · sources: ${status.sources.join(", ") || "none"}
      </span>`}
    </header>
    <main>
      <${Chat} onChange=${refresh} />
      <${SidePanel} data=${data} onChange=${refresh} />
    </main>
  </div>`;
}

createRoot(document.getElementById("root")).render(html`<${App} />`);
