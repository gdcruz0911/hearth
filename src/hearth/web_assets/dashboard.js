// Hearth's app shell: the helpers sessions.js, shell.js, notes.js, and skills.js share (window.Hearth) and routing between
// the Conversations, Inbox, Notes, and Skills views.
// Every value is written with textContent, so text agents wrote can never become markup.
const root = new URL(".", window.location.href).pathname;
// ADR-0037: the session token arrives once in the URL fragment, is cleared from the address bar, and lives only in this
// page's memory; every API call sends it in a header beside the cookie. A reload or another page needs it passed again.
const sessionToken = window.location.hash.startsWith("#session=") ? window.location.hash.slice("#session=".length) : "";
if (sessionToken) history.replaceState(null, "", window.location.pathname);
const SESSION_LOST = "This dashboard session ended. Quit and reopen the Hearth app, or run hearth web in your terminal.";
const KNOWN = new Set(["running", "queued", "waiting", "done", "failed", "cancelled", "interrupted"]);
const VIEWS = ["sessions", "attention", "notes", "skills"];

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function shown(value) {
  return value === null || value === undefined ? "" : String(value); // UI-8: a missing value is left out, never labelled
}

function safeLink(url) {
  // Only an absolute https URL may become a link, so script, data, and relative URLs never navigate or run.
  if (typeof url !== "string") return null;
  try {
    return new URL(url).protocol === "https:" ? url : null;
  } catch {
    return null;
  }
}

function badge(status) {
  const known = KNOWN.has(status);
  return el("span", `badge ${known ? status : "other"}`, shown(status));
}

function time(value) {
  // Task records write offsets as -0400; Date wants -04:00.
  const parsed = value ? new Date(String(value).replace(/([+-]\d\d)(\d\d)$/, "$1:$2")) : null;
  return parsed && !Number.isNaN(parsed.getTime()) ? parsed : null;
}

function ago(value) {
  const then = time(value);
  if (!then) return "";
  const minutes = Math.max(0, Math.round((Date.now() - then.getTime()) / 60000));
  if (minutes < 60) return `${minutes}m`;
  if (minutes < 60 * 24) return `${Math.round(minutes / 60)}h`;
  return `${Math.round(minutes / 1440)}d`;
}

function span(start, end) {
  const from = time(start), to = end ? time(end) : new Date();
  if (!from || !to) return null;
  const seconds = Math.max(0, Math.round((to - from) / 1000));
  if (seconds >= 172800) return `${Math.floor(seconds / 86400)}d ${Math.floor(seconds / 3600) % 24}h`;
  return seconds < 60 ? `${seconds}s` : seconds < 3600 ? `${Math.floor(seconds / 60)}m ${seconds % 60}s` : `${Math.floor(seconds / 3600)}h ${Math.floor(seconds / 60) % 60}m`;
}

function fill(list, tasks, render, emptyText) {
  list.replaceChildren(...(tasks.length ? tasks.map(render) : [el("li", "empty", emptyText)]));
}

function markdown(text) {
  // Agent text as blocks of plain-text runs for el() to build: a small Markdown subset, and no HTML is ever parsed (ADR-0037).
  const inline = (line) => {
    const runs = [];
    let last = 0;
    for (const match of line.matchAll(/`([^`\n]+)`|\*\*([^*\n]+)\*\*/g)) {
      if (match.index > last) runs.push({ text: line.slice(last, match.index) });
      runs.push(match[1] !== undefined ? { code: match[1] } : { strong: match[2] });
      last = match.index + match[0].length;
    }
    if (last < line.length) runs.push({ text: line.slice(last) });
    return runs;
  };
  const blocks = [];
  const lines = String(text).split("\n");
  let open = null; // The paragraph or list the next line may continue; a blank line closes it.
  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index];
    if (/^\s*```/.test(line)) {
      const code = [];
      for (index += 1; index < lines.length && !/^\s*```/.test(lines[index]); index += 1) code.push(lines[index]);
      blocks.push({ kind: "code", text: code.join("\n") });
      open = null;
      continue;
    }
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    const item = line.match(/^\s*(?:[-*+]|(\d{1,9})[.)])\s+(.*)$/);
    if (!line.trim()) open = null;
    else if (heading) {
      blocks.push({ kind: "heading", runs: inline(heading[1]) });
      open = null;
    } else if (item) {
      const ordered = item[1] !== undefined;
      if (!open || open.kind !== "list" || open.ordered !== ordered) {
        open = { kind: "list", ordered, start: ordered ? Number(item[1]) : 1, items: [] };
        blocks.push(open);
      }
      open.items.push(inline(item[2]));
    } else if (open && open.kind === "paragraph") {
      open.text += `\n${line}`;
      open.runs = inline(open.text);
    } else {
      open = { kind: "paragraph", text: line, runs: inline(line) };
      blocks.push(open);
    }
  }
  return blocks;
}

function rich(text) {
  const fill = (node, runs) => {
    runs.forEach((run) => node.append(run.code !== undefined ? el("code", "", run.code) : run.strong !== undefined ? el("strong", "", run.strong) : run.text));
    return node;
  };
  return markdown(text).map((block) => {
    if (block.kind === "code") return el("pre", "md-code", block.text);
    if (block.kind === "heading") return fill(el("h4", "md-heading"), block.runs);
    if (block.kind === "paragraph") return fill(el("p", "md-p"), block.runs);
    const list = el(block.ordered ? "ol" : "ul", "md-list");
    if (block.ordered && block.start !== 1) list.start = block.start;
    block.items.forEach((runs) => list.append(fill(el("li"), runs)));
    return list;
  });
}

function files(text) {
  // A unified diff as one collapsible block per file, with old and new line numbers and the unchanged lines between hunks counted.
  const blocks = [];
  let body = null, oldLine = 0, newLine = 0, next = 1;
  for (const line of text.split("\n")) {
    if (line.startsWith("diff --git ")) {
      const file = el("details", "diff-file");
      file.open = true;
      file.append(el("summary", "id", line.replace(/^diff --git a\/(.*) b\/.*$/, "$1")));
      body = el("div", "diff-body");
      file.append(body);
      blocks.push(file);
      next = 1;
      continue;
    }
    if (!body || line === "" || /^(index |--- |\+\+\+ |new file|deleted file|similarity|rename |old mode|new mode|\\ )/.test(line)) continue;
    const hunk = line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)/);
    if (hunk) {
      oldLine = Number(hunk[1]);
      newLine = Number(hunk[2]);
      const hidden = newLine - next;
      if (hidden > 0) body.append(el("div", "diff-line hunk", `${hidden} unmodified line${hidden === 1 ? "" : "s"}`));
      continue;
    }
    const kind = line[0] === "+" ? "add" : line[0] === "-" ? "del" : "ctx";
    const row = el("div", `diff-line ${kind}`);
    row.append(el("span", "diff-num", kind === "add" ? "" : String(oldLine)), el("span", "diff-num", kind === "del" ? "" : String(newLine)),
      el("span", "diff-text", line.slice(1) || " "));
    body.append(row);
    if (kind !== "add") oldLine += 1;
    if (kind !== "del") newLine += 1;
    next = newLine;
  }
  return blocks;
}

async function api(path, body) {
  // Every call, including sessions.js's listing poll every few seconds, keeps the status bar's Live mark current.
  const status = document.getElementById("status");
  let response, data;
  try {
    response = await fetch(`${root}api/${path}`, body === undefined ? { cache: "no-store", headers: { "X-Hearth-Session": sessionToken } } : {
      method: "POST", headers: { "Content-Type": "application/json", "X-Hearth-Session": sessionToken }, body: JSON.stringify(body),
    });
    data = await response.json();
  } catch (error) {
    live(false, "Offline");
    throw error;
  }
  if (response.status === 401) {
    live(false, "Offline");
    status.hidden = false;
    status.className = "status error";
    status.textContent = SESSION_LOST;
    throw new Error(SESSION_LOST);
  }
  status.hidden = true;
  live(true, `Live · ${new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`);
  if (!response.ok) throw Object.assign(new Error(data.error || "Hearth could not complete that."), { status: response.status });
  return data;
}

function icon(name, className) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  if (className) svg.setAttribute("class", className);
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

const _pads = new Map();

function insertTab(textarea) {
  const start = textarea.selectionStart, end = textarea.selectionEnd;
  textarea.value = `${textarea.value.slice(0, start)}  ${textarea.value.slice(end)}`;
  textarea.selectionStart = textarea.selectionEnd = start + 2;
  textarea.dispatchEvent(new Event("input", { bubbles: true }));
}

function padDirty() {
  for (const [container, check] of _pads) {
    if (!container.isConnected || !container.contains(check.text)) _pads.delete(container);
    else if (check.isDirty()) return true;
  }
  return false;
}

// Reusable VS Code-style Markdown editor: opens straight into full-height Edit mode, with Tab indentation, ⌘S save,
// an unsaved dot, and an optional Preview toggle rendered safely via rich().
function pad(container, { content = "", onSave = null, onChange = null, label = "Markdown", showSave = true } = {}) {
  let saved = String(content), editing = true;
  const bar = el("div", "pad-bar");
  const dirty = el("span", "dirty-dot");
  dirty.title = "Unsaved changes";
  dirty.hidden = true;
  const toggle = el("button", "btn small ghost");
  toggle.type = "button";
  toggle.setAttribute("aria-pressed", "false");
  let saveBtn = null;
  if (showSave && onSave) {
    saveBtn = el("button", "btn small primary");
    saveBtn.type = "button";
    saveBtn.disabled = true;
    saveBtn.append(icon("check"), el("span", "", "Save"));
  }
  const text = el("textarea", "pad-text mono");
  text.spellcheck = false;
  text.setAttribute("aria-label", label);
  text.value = saved;
  const preview = el("div", "pad-preview reply-text md");
  preview.hidden = true;

  const isDirty = () => text.value !== saved;
  const sync = () => {
    const changed = isDirty();
    dirty.hidden = !changed;
    if (saveBtn) saveBtn.disabled = !changed;
  };
  const setMode = (edit) => {
    editing = edit;
    text.hidden = !editing;
    preview.hidden = editing;
    toggle.replaceChildren(icon(editing ? "eye" : "edit"), el("span", "", editing ? "Preview" : "Edit"));
    toggle.setAttribute("aria-pressed", String(!editing));
    if (editing) text.focus();
    else preview.replaceChildren(...rich(text.value));
  };
  toggle.append(icon("eye"), el("span", "", "Preview"));
  const save = async () => {
    if (!onSave || !isDirty()) return;
    const value = text.value;
    text.readOnly = true;
    if (saveBtn) saveBtn.disabled = true;
    try {
      await onSave(value);
      saved = value;
    } catch {
      // Caller surfaces the error; keep saved unchanged so retry and quit guard stay active.
    } finally {
      text.readOnly = false;
      sync();
    }
  };
  toggle.addEventListener("click", () => setMode(!editing));
  saveBtn?.addEventListener("click", save);
  text.addEventListener("input", () => {
    sync();
    onChange?.(text.value);
  });
  text.addEventListener("keydown", (event) => {
    if (event.key === "Tab" && !event.shiftKey && !event.metaKey && !event.ctrlKey && !event.altKey) {
      event.preventDefault();
      insertTab(text);
    } else if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      save();
    }
  });
  const sep = saveBtn ? [el("span", "action-sep")] : [];
  if (sep[0]) sep[0].setAttribute("aria-hidden", "true");
  bar.append(...(saveBtn ? [dirty, saveBtn, ...sep] : [dirty]), toggle);
  container.replaceChildren(bar, text, preview);
  _pads.set(container, { text, isDirty });
  return { text, preview, isDirty, setMode };
}

function live(ok, text) {
  document.getElementById("live").classList.toggle("offline", !ok);
  document.getElementById("live-text").textContent = text;
}

function stored(key, fallback) {
  try { return localStorage.getItem(key) || fallback; } catch { return fallback; } // storage may be blocked
}

function store(key, value) {
  try { localStorage.setItem(key, value); } catch { /* storage may be blocked */ }
}

function route() {
  // UI-6: one shell; the hash names the view, and an empty hash opens the person's default view.
  const [raw] = window.location.hash.replace(/^#\//, "").split("/").map(decodeURIComponent);
  const asked = raw === "knowledge" ? "notes" : raw;
  // ADR-0041: the first launch opens on Sessions; later ones on the chosen view, or by default the last one used.
  const normalize = (name) => (name === "knowledge" ? "notes" : name);
  const opening = normalize(stored("hearth-default-view", "last"));
  // An older saved choice of Tasks or Hub, views that are gone, falls back to Conversations; Knowledge moves to Notes.
  const start = [opening, normalize(stored("hearth-last-view", "sessions"))].find((name) => VIEWS.includes(name)) || "sessions";
  const view = VIEWS.includes(asked) ? asked : start;
  store("hearth-last-view", view);
  document.querySelectorAll(".view").forEach((node) => {
    const show = node.dataset.view === view;
    if (show && node.hidden) {
      node.classList.remove("entering");
      void node.offsetWidth; // restart the crossfade when switching back to a view
      node.classList.add("entering");
    }
    node.hidden = !show;
  });
  document.dispatchEvent(new CustomEvent("hearth:view", { detail: view }));
  document.querySelectorAll(".nav-item").forEach((link) => {
    const current = link.dataset.view === view;
    link.classList.toggle("current", current);
    if (current) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
  });
}

function defaultView() {
  const select = document.getElementById("default-view");
  const saved = stored("hearth-default-view", "last");
  select.value = saved === "knowledge" ? "notes" : saved;
  if (select.selectedIndex < 0) select.value = "last"; // An older saved choice of Tasks or Hub, which are no longer offered.
  select.addEventListener("change", () => store("hearth-default-view", select.value));
}

function theme() {
  const button = document.getElementById("theme");
  const system = window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  let light = stored("hearth-theme", system) === "light";
  const apply = () => {
    document.documentElement.classList.toggle("light", light);
    button.setAttribute("aria-label", light ? "Switch to dark theme" : "Switch to light theme");
    button.title = button.getAttribute("aria-label");
  };
  button.addEventListener("click", () => {
    light = !light;
    store("hearth-theme", light ? "light" : "dark");
    apply();
  });
  apply();
}

window.Hearth = { el, icon, shown, badge, safeLink, api, root, ago, time, span, files, rich, pad, padDirty };

theme();
defaultView();
route();
window.addEventListener("hashchange", route);
