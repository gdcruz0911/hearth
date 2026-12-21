// The Notes view: the keeper's Markdown notes in ~/Hearth, listed by folder, edited in a textarea with a Markdown preview.
// Nothing reaches disk until the keeper presses Save; a note an agent offers arrives as an unsaved draft (Trust Boundary #2).
// Text is set with textContent only, so nothing a note says can become markup.
// Page contract: #notes-path is an <input> holding the open note's path; editing it and pressing Rename moves the note,
// and a draft is saved to whatever path it holds. Every element is optional until the view is in dashboard.html.
(() => {
  // Served by web.py, which routes each to hearth.workbench.notes.
  const ROUTES = {
    list: "notes",
    read: (path) => `notes/read?path=${encodeURIComponent(path)}`,
    save: "notes/save", // { path, content }
    rename: "notes/rename", // { from, to }
    remove: "notes/delete", // { path }
    open: "notes/open", // { path }
  };
  const DRAFT_KEY = "hearth-note-draft";
  const IDS = { view: "notes-view", list: "notes-list", filter: "notes-filter", form: "notes-new-form", newPath: "notes-new-path",
    pad: "notes-pad", path: "notes-path", dirty: "notes-dirty", save: "notes-save", open: "notes-open", remove: "notes-delete", status: "notes-status" };

  const H = () => window.Hearth;
  const el = (...args) => H().el(...args);
  const icon = (...args) => H().icon(...args);
  const els = {};
  // path: the file the editor holds (null for a draft never saved); saved: its text on disk; draft: unsaved since opening.
  const state = { root: "~/Hearth", folders: [], notes: [], path: null, saved: "", sha256: null, draft: false, open: false, seq: 0, openReq: 0 };

  function pathChanged() {
    const typed = (els.path?.value || "").trim();
    return Boolean(!state.draft && state.path && typed && typed !== state.path);
  }

  function isDirty() {
    return state.open && (state.draft || els.text.value !== state.saved || pathChanged());
  }

  // Keeps an unsaved note in this window's storage so quitting never loses it; it is never written to ~/Hearth.
  function flushDraft() {
    try {
      if (isDirty()) localStorage.setItem(DRAFT_KEY, JSON.stringify({ path: els.path?.value || state.path, content: els.text.value }));
      else localStorage.removeItem(DRAFT_KEY);
    } catch { /* storage may be blocked */ }
    return true;
  }

  window.HearthNotes = { isDirty: () => Boolean(els.text) && isDirty(), flushDraft: () => !els.text || flushDraft() };

  function say(message, kind) {
    if (!els.status) return;
    els.status.textContent = message || "";
    els.status.className = kind === "error" ? "status error" : "status";
    els.status.hidden = !message;
  }

  async function attempt(work, control) {
    if (control?.disabled) return;
    if (control) control.disabled = true;
    try { await work(); }
    catch (error) { say(error.message, "error"); }
    finally { if (control) control.disabled = false; buttons(); }
  }

  function keepChanges() {
    return !isDirty() || window.confirm("Discard unsaved changes?");
  }

  function buttons() {
    const dirty = Boolean(els.text) && isDirty();
    if (els.dirty) els.dirty.hidden = !dirty;
    if (els.save) els.save.disabled = !state.open;
    if (els.open) els.open.disabled = !state.open || state.draft || !state.path;
    if (els.remove) els.remove.disabled = !state.open || state.draft || !state.path;
  }

  function preview() {
    els.preview.replaceChildren(...H().rich(els.text.value));
  }

  function mode(name) {
    const editing = name === "edit";
    els.text.hidden = !editing;
    els.preview.hidden = editing;
    els.toggle.replaceChildren(icon(editing ? "eye" : "edit"), el("span", "", editing ? "Preview" : "Edit"));
    els.toggle.setAttribute("aria-pressed", String(!editing));
    if (!editing) preview();
    else if (!els.view.hidden) els.text.focus();
  }

  // Puts a note in the editor; a draft is anything not yet on disk as shown.
  function hold(path, content, draft, sha256 = null) {
    Object.assign(state, { path, saved: draft ? "" : content, sha256: draft ? null : sha256, draft, open: true, seq: state.seq + 1 });
    els.text.value = content;
    if (els.path) els.path.value = path || "";
    if (!els.preview.hidden) preview();
    buttons();
    draw();
  }

  function clear() {
    Object.assign(state, { path: null, saved: "", sha256: null, draft: false, open: false, seq: state.seq + 1 });
    els.text.value = "";
    if (els.path) els.path.value = "";
    preview();
    buttons();
    draw();
  }

  async function load() {
    await attempt(async () => {
      const found = await H().api(ROUTES.list);
      Object.assign(state, { root: found.root, folders: found.folders, notes: found.notes });
      draw();
    });
  }

  function draw() {
    if (!els.list) return;
    const term = (els.filter?.value || "").trim().toLowerCase();
    const notes = state.notes.filter((note) => !term || `${note.path} ${note.title}`.toLowerCase().includes(term));
    const groups = [];
    for (const folder of ["", ...state.folders]) {
      const inside = notes.filter((note) => note.folder === folder);
      if (!inside.length) continue;
      const group = el("section", "notes-group");
      const items = el("ul", "plain");
      for (const note of inside) {
        const open = el("button", `notes-item${note.path === state.path ? " current" : ""}`);
        open.type = "button";
        open.append(el("span", "goal", note.title), el("span", "meta", note.name));
        if (note.path === state.path) open.setAttribute("aria-current", "true");
        open.addEventListener("click", () => openNote(note.path));
        const row = el("li");
        row.append(open);
        items.append(row);
      }
      const heading = el("h3", "group");
      heading.append(icon("folder"), el("span", "", folder ? `${folder}/` : state.root));
      group.append(heading, items);
      groups.push(group);
    }
    els.list.replaceChildren(...(groups.length ? groups : [el("p", "meta", term ? "No note matches." : "No notes yet.")]));
  }

  function openNote(path) {
    if (path === state.path && !state.draft) return;
    if (!keepChanges()) return;
    const req = ++state.openReq;
    return attempt(async () => {
      const { note } = await H().api(ROUTES.read(path));
      if (req !== state.openReq) return;
      hold(note.path, note.content, false, note.sha256 || null);
      say("");
    });
  }

  async function exists(path) {
    try { await H().api(ROUTES.read(path)); return true; } catch { return false; }
  }

  function save(event) {
    return attempt(async () => {
      const seq = state.seq;
      const typed = (els.path?.value || "").trim() || state.path;
      if (!typed) throw new Error("Name the note first, like notes/idea.md.");
      const content = els.text.value;
      const moved = !state.draft && state.path && typed !== state.path;
      let target = typed;
      let expected = state.draft ? null : state.sha256;
      if (moved) {
        const { note } = await H().api(ROUTES.rename, { from: state.path, to: typed });
        target = note.path;
        expected = note.sha256 || null;
        if (state.seq === seq) Object.assign(state, { path: note.path, saved: note.content, sha256: expected });
      }
      // A draft may be named after a note that exists, even one the list has not loaded yet, so ask before replacing it.
      if (state.draft && await exists(target) && !window.confirm(`Replace ${target}?`)) return;
      const result = await H().api(ROUTES.save, { path: target, content, ...(expected ? { expected_sha256: expected } : {}) });
      if (state.seq === seq) {
        // Update only the saved baseline so typing that arrived during the save request stays intact and dirty.
        Object.assign(state, { path: result.note.path, saved: content, sha256: result.note.sha256 || null, draft: false, open: true });
        if (els.path) els.path.value = result.note.path;
        if (!els.preview.hidden) preview();
        buttons();
        draw();
        flushDraft();
        say(moved ? `Moved to ${result.note.path} and saved.` : result.indexed ? "Saved." : "Saved. Blank notes are left out of search.");
      }
      await load();
    }, event.currentTarget);
  }

  function openExternal(event) {
    if (!state.path || state.draft) return;
    return attempt(async () => {
      await H().api(ROUTES.open, { path: state.path });
    }, event.currentTarget);
  }

  function remove(event) {
    if (!state.path || !window.confirm(`Delete ${state.path}?`)) return;
    return attempt(async () => {
      const { deleted } = await H().api(ROUTES.remove, { path: state.path });
      clear();
      flushDraft();
      say(`Deleted ${deleted}.`);
      await load();
    }, event.currentTarget);
  }

  // A new note starts as an empty draft; the file appears only when the keeper saves it.
  function create(event) {
    event.preventDefault();
    let path = (els.newPath?.value || "").trim();
    if (!path) return;
    if (!path.endsWith(".md")) path += ".md";
    if (!path.includes("/")) path = `notes/${path}`;
    if (state.notes.some((note) => note.path === path)) return openNote(path);
    if (!keepChanges()) return;
    hold(path, "", true);
    if (els.newPath) els.newPath.value = "";
    els.text.focus();
  }

  function slug(title) {
    return String(title || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60);
  }

  // An agent's note: shown for the keeper to read, edit, and save, never written by itself.
  function offered(event) {
    const { path, content, title } = event.detail || {};
    if (!keepChanges()) return;
    const named = typeof path === "string" && path ? path : slug(title) ? `notes/${slug(title)}.md` : null;
    hold(named, typeof content === "string" ? content : "", true);
    const replaces = state.notes.some((note) => note.path === named);
    say(replaces ? `Unsaved draft. Saving replaces ${named}.` : "Unsaved draft.");
  }

  function editor() {
    const bar = el("div", "pad-bar");
    els.toggle = el("button", "btn small ghost");
    els.toggle.type = "button";
    els.toggle.setAttribute("aria-pressed", "false");
    els.toggle.addEventListener("click", () => mode(els.text.hidden ? "edit" : "preview"));
    bar.append(els.toggle);
    els.text = el("textarea", "notes-text pad-text mono");
    els.text.spellcheck = false;
    els.text.setAttribute("aria-label", "Note");
    els.text.placeholder = "Select a note on the left, or create a new one to start typing…";
    els.text.addEventListener("input", buttons);
    els.text.addEventListener("keydown", (event) => {
      if (event.key === "Tab" && !event.shiftKey && !event.metaKey && !event.ctrlKey && !event.altKey) {
        event.preventDefault();
        const start = els.text.selectionStart, end = els.text.selectionEnd;
        els.text.value = `${els.text.value.slice(0, start)}  ${els.text.value.slice(end)}`;
        els.text.selectionStart = els.text.selectionEnd = start + 2;
        buttons();
      } else if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        els.save?.click();
      }
    });
    els.preview = el("div", "notes-preview pad-preview reply-text md");
    els.pad.replaceChildren(bar, els.text, els.preview);
    mode("edit");
  }

  function restore() {
    let kept = null;
    try { kept = JSON.parse(localStorage.getItem(DRAFT_KEY) || "null"); } catch { /* storage may be blocked or hold junk */ }
    if (kept && typeof kept.content === "string") {
      hold(typeof kept.path === "string" && kept.path ? kept.path : null, kept.content, true);
      say("Unsaved draft.");
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    for (const [key, id] of Object.entries(IDS)) els[key] = document.getElementById(id);
    if (!els.view || !els.pad) return;
    editor();
    els.filter?.addEventListener("input", draw);
    els.form?.addEventListener("submit", create);
    els.path?.addEventListener("input", buttons);
    els.path?.addEventListener("keydown", (event) => {
      if (event.key === "Enter") { event.preventDefault(); els.save?.click(); }
    });
    els.save?.addEventListener("click", save);
    els.open?.addEventListener("click", openExternal);
    els.remove?.addEventListener("click", remove);
    document.addEventListener("hearth:view", (event) => { if (event.detail === "notes") load(); });
    document.addEventListener("hearth:note-draft", offered);
    window.addEventListener("pagehide", flushDraft);
    restore();
    buttons();
    if (!els.view.hidden) load();
  });
})();
