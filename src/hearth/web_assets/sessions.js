// The Sessions view (ADR-0041): direct conversations with one CLI, from api/sessions, with each turn's events read
// through the same transcript endpoint as tasks. Every value is written with textContent.
(() => {
  const { el, shown, badge, safeLink, api } = window.Hearth;
  const $ = (id) => document.getElementById(id);
  const AGENTS = { claude: "Claude Code", codex: "Codex", antigravity: "Gemini" };
  const METERED = ["claude", "codex"];  // The agents whose usage limits Hearth can read; agy reports none.
  const ATTACHMENT_COUNT = 10;
  const ATTACHMENT_BYTES = 25 * 1024 * 1024;
  const MEMORY_COUNT = 8;
  const state = { visible: false, selected: null, options: null, sessions: [], detail: null, turns: new Map(), sending: null, timer: 0, said: "",
                  drafts: new Map(), saving: new Set(), seq: 0, places: new Map(), place: null, changesKey: "", fresh: null, askKey: "",
                  choice: { model: "", effort: "medium" }, attachments: [], memory: [], memoryHits: [], memoryTimer: 0,
                  archiving: null, archiveConfirm: null, takeawayBusy: false };

  function say(text) {
    // One polite live region for the conversation's state, announced only when it changes.
    if (text && text !== state.said) $("convo-status").textContent = state.said = text;
  }

  function agent(provider) {
    return AGENTS[provider] || shown(provider);
  }

  function icon(name) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
    use.setAttribute("href", `#i-${name}`);
    svg.setAttribute("aria-hidden", "true");
    svg.append(use);
    return svg;
  }

  function dot(status) {
    // One dot per conversation state; the words beside it, or its label, carry the meaning too.
    const node = el("span", `state-dot ${status || "new"}`);
    node.setAttribute("role", "img");
    node.setAttribute("aria-label", status || "no turn yet");
    return node;
  }

  function renderList() {
    // The other conversations in this one's project, as compact tabs; the sidebar (shell.js) lists them all.
    const tabs = $("convo-tabs");
    const project = state.detail ? state.detail.project : freshShown() ? state.fresh.project : null;
    const mine = state.sessions.filter((item) => item.project === project);
    tabs.replaceChildren(...mine.map((item) => {
      const tab = el("a", "convo-tab");
      tab.href = `#/sessions/${encodeURIComponent(item.id)}`;
      if (item.id === state.selected) tab.setAttribute("aria-current", "page");
      tab.title = `${agent(item.provider)} · ${shown(item.title)}`;
      tab.append(dot(item.status), el("span", "", `${agent(item.provider)} · ${shown(item.title)}`));
      return tab;
    }));
    const add = el("a", "convo-tab new", "+ New conversation");
    add.href = `#/sessions/new`;
    tabs.append(add);
  }

  // ---------- a new conversation: the message box, with no form ----------
  // A new conversation is the message box with three choices on it: the project, what the agent may do, and the model, whose
  // menu offers every agent the project allows. The first message creates the conversation and sends, in one step.

  const ACCESS = {
    full: ["Full access", "Runs any command, without asking"],
    edit: ["Guarded", "Claude asks before a command; Codex stays in its sandbox; Gemini runs no command"],
    read: ["Read only", "Reads and answers; changes no file"],
  };

  // What an agent may do in a mode, in plain words: the backend's own wording when it sends one, else Hearth's.
  const GUARDED = { claude: "Asks before commands", codex: "Sandbox; Hearth checks", antigravity: "Edits files; Hearth checks" };
  function capability(id, mode) {
    return state.options?.capabilities?.[id]?.[mode] || (mode === "read" ? "Reads only" : mode === "edit" ? GUARDED[id] || ACCESS.edit[0] : "Full access");
  }

  function capabilityBadge(id, mode) {
    $("convo-capability").replaceChildren(...(id ? [icon("shield"), el("span", "", capability(id, mode))] : []));
  }

  function provider() {
    return state.detail ? state.detail.provider : freshShown() ? state.fresh.provider : null;
  }

  const freshShown = () => Boolean(state.fresh) && $("convo-pane").classList.contains("fresh");

  function freshView(on) {
    // The choices replace the conversation's fixed access label while it is new.
    $("convo-pane").classList.toggle("fresh", on);
    $("convo-mode").hidden = on;
    $("convo-project-pick").hidden = !on;
    $("convo-access-pick").hidden = !on;
  }

  function showFresh() {
    // As in Claude's and Codex's own apps, it starts where the keeper just was: the conversation they were viewing, else the
    // latest. Only on arriving: a second route here keeps the choices shown. What was typed stays until it is sent.
    if (!state.fresh || state.selected) {
      const from = state.sessions.find((item) => item.id === state.selected);
      state.fresh = { project: from ? from.project : null, provider: null, mode: "full", request: requestId(), text: state.fresh?.text || "" };
    }
    select(null);
    $("convo-pane").hidden = false;
    freshView(true);
    $("convo-message").value = state.fresh.text;
    fillFresh();
    $("convo-message").focus();
  }

  function fillFresh() {
    // From the listing's options, which may arrive after the page opens; a choice they no longer allow moves to one they do.
    const fresh = state.fresh;
    const projects = (state.options || {}).projects || {};
    const names = Object.keys(projects);
    if (!names.includes(fresh.project)) fresh.project = names.includes((state.sessions[0] || {}).project) ? state.sessions[0].project : names[0] || null;
    const allowed = fresh.project ? projects[fresh.project].providers : [];
    if (!allowed.includes(fresh.provider)) {
      fresh.provider = allowed[0] || null;
      const model = (fresh.provider && projects[fresh.project].models[fresh.provider]) || "";
      state.choice = { model, effort: fresh.provider ? effortFor(fresh.provider, model) : "" };
    }
    $("convo-project-name").textContent = fresh.project || "";
    $("convo-title").textContent = "New conversation";
    $("convo-badge").replaceChildren();
    $("convo-project-pick").replaceChildren(icon("folder"), el("span", "", fresh.project || "No project"), icon("chevron"));
    $("convo-access-pick").replaceChildren(icon("shield"), el("span", "", fresh.provider ? capability(fresh.provider, fresh.mode) : ACCESS[fresh.mode][0]), icon("chevron"));
    capabilityBadge(fresh.provider, fresh.mode);
    const problem = !state.options ? ""
      : !names.length ? "No projects yet. Next: add one in Project settings."
      : !allowed.length ? `${fresh.project} allows no agent. Next: choose one in Project settings.` : "";
    const error = $("convo-send-error");
    if (problem) Object.assign(error, { hidden: false, textContent: problem });
    else if (fresh.problem && error.textContent === fresh.problem) error.hidden = true;
    fresh.problem = problem;
    renderList();
    renderPick();
    composer();
  }

  function changeFresh(change) {
    // Another choice is another conversation: a new request ID, so a retry never returns one made with the old choices.
    change(state.fresh);
    state.fresh.request = requestId();
    fillFresh();
  }

  async function begin() {
    // Hearth creates the conversation with the choices shown, then the message goes like any other. Both requests carry IDs, so
    // Send after an answer that never arrived makes one conversation and one turn.
    const fresh = state.fresh;
    const message = $("convo-message").value.trim();
    if (!message || state.sending || !fresh.provider) return;
    state.sending = { creating: true };
    composer();
    say(`Starting a conversation with ${agent(fresh.provider)}.`);
    const error = $("convo-send-error");
    try {
      const effort = levelsFor(fresh.provider, state.choice.model).length ? state.choice.effort : "";
      const { session } = await api("sessions", { project: fresh.project, provider: fresh.provider, mode: fresh.mode,
                                                  model: state.choice.model, effort, request: fresh.request });
      state.sending = null;
      // The message waits in the new conversation's draft, so it is never lost if the keeper left while it was created.
      state.drafts.set(session.id, { text: message, at: version(), saved: 0, timer: 0 });
      const here = state.fresh === fresh && freshShown();
      state.fresh = null;
      if (!here) return void saveDraft(session.id);
      select(session.id, true);
      window.location.hash = `#/sessions/${encodeURIComponent(session.id)}`;
      await tick();
      if (state.selected === session.id && state.detail) await send();
    } catch (failure) {
      state.sending = null;
      if (state.fresh === fresh && freshShown()) {
        error.hidden = false;
        error.textContent = failure instanceof TypeError ? "Hearth did not answer. Your message is kept; Send retries it without starting two conversations."
          : failure.message;
      }
      composer();
    }
  }

  // ---------- the menus under the message box ----------
  // The model menu lists a conversation's own agent's models, or every agent a new conversation's project allows, each model
  // with the effort it would run at and a submenu of the efforts it takes. A new conversation also has a project and an access menu.

  function logo(id) {
    const mark = icon(id);
    mark.classList.add("logo", `logo-${id}`);
    return mark;
  }

  function levelsFor(id, model) {
    const info = ((state.options || {}).agents || {})[id] || {};
    const row = (info.models || []).find((item) => item.id === model);
    if (Array.isArray(row?.efforts) && !row.efforts.length) return [];  // A model that takes no effort, such as agy's Orchestrators.
    return (row && row.efforts && row.efforts.length ? row.efforts : info.efforts) || [state.choice.effort];
  }

  function effortFor(id, model) {
    // The effort a model would run at: empty when the model takes no effort (e.g. agy Orchestrators), else current/medium/first.
    const levels = levelsFor(id, model);
    if (!levels.length) return "";
    return levels.includes(state.choice.effort) ? state.choice.effort : levels.includes("medium") ? "medium" : levels[0];
  }

  function modelName(id, model) {
    // The catalog's name; else Claude's aliases and full names read as words ("opus" as Opus, "claude-sonnet-5-5" as Sonnet 5.5).
    if (!model) return "Default";
    const named = catalog(id).find((row) => row.id === model)?.name;
    if (named) return named;
    const claude = id === "claude" && /^(?:claude-)?([a-z]+)(?:-(\d+)-(\d+))?$/.exec(model);
    return claude ? `${claude[1][0].toUpperCase()}${claude[1].slice(1)}${claude[2] ? ` ${claude[2]}.${claude[3]}` : ""}` : model;
  }
  const effortName = (effort) => !effort ? "" : ({ xhigh: "Extra high" })[effort] || effort[0].toUpperCase() + effort.slice(1);

  function choose(id, model, effort) {
    $("convo-pick-menu").hidePopover();
    if (state.detail) state.choice = { model, effort };
    else changeFresh((fresh) => { fresh.provider = id; state.choice = { model, effort }; });
    renderPick();
    composer();
  }

  function renderPick() {
    // The trigger always shows the choice; the menus are built only when they open, so a poll never rebuilds one under the pointer.
    const id = provider();
    $("convo-pick").hidden = !id;
    if (!id) return;
    const { model, effort } = state.choice;
    const levels = levelsFor(id, model).length;
    $("convo-pick").replaceChildren(logo(id), el("span", "", modelName(id, model)), ...(levels ? [el("span", "pick-effort", effortName(effort))] : []), icon("chevron"));
    $("convo-pick").setAttribute("aria-label", `${agent(id)} ${modelName(id, model)}${levels ? `, ${effort} effort` : ""}`);
  }

  function menuItem(className, checked, ...parts) {
    const item = el("button", className);
    Object.assign(item, { type: "button", tabIndex: -1 });
    item.setAttribute("role", "menuitemradio");
    item.setAttribute("aria-checked", String(checked));
    item.append(...parts);
    return item;
  }

  function option(item) {
    const li = el("li", "pick-row");
    li.setAttribute("role", "none");
    li.append(item);
    return li;
  }

  // The model menu shows one list at a time, and each list replaces the last: the agents (a new conversation only), one
  // agent's current models, or its older ones under More models. A model's efforts open beside it on hover or Right.
  const PANEL_NAMES = { claude: "Claude", codex: "GPT", antigravity: "Gemini" };
  let panel = { id: null, more: false };

  const catalog = (id) => (((state.options || {}).agents || {})[id] || {}).models || [];

  function offered() {
    if (state.detail) return [state.detail.provider];
    return state.fresh?.provider ? state.options.projects[state.fresh.project].providers : [];
  }

  function modelRow(id, model) {
    const current = id === provider() && model === state.choice.model;
    const row = catalog(id).find((item) => item.id === model);
    const levels = levelsFor(id, model);
    // A model starts at the effort chosen for it, else at the CLI's own default for it, else at what is chosen now.
    const runs = current ? state.choice.effort : levels.includes(row?.default_effort) ? row.default_effort : effortFor(id, model);
    const item = menuItem("pick-item", current, el("span", "pick-name", modelName(id, model)), icon(current || !levels.length ? "check" : "chevron"));
    item.lastElementChild.classList.add("pick-end", current || !levels.length ? "check" : "more");
    item.addEventListener("click", () => choose(id, model, runs));
    const li = option(item);
    if (!levels.length) {
      li.addEventListener("pointermove", () => {
        li.closest(".pick-menu").querySelectorAll(".pick-row.open").forEach((open) => open.classList.remove("open"));
        item.focus({ preventScroll: true });
      });
      return li;
    }
    item.setAttribute("aria-haspopup", "menu");
    // The pointer and the keyboard share one place, as in a native menu: moving onto a row focuses it and closes the
    // submenu the arrows opened on another row, so only one row is ever highlighted. Moving, not entering: a list swapped in
    // under a resting pointer takes nothing from the keyboard.
    li.addEventListener("pointermove", () => {
      if (li.classList.contains("open")) return;
      li.closest(".pick-menu").querySelectorAll(".pick-row.open").forEach((open) => open.classList.remove("open"));
      li.classList.add("open");  // Pointing at a model shows its efforts, as hovering a native submenu row does.
      item.focus({ preventScroll: true });
    });
    const sub = el("ul", "pick-sub");
    sub.setAttribute("role", "menu");
    sub.setAttribute("aria-label", `${modelName(id, model)} effort`);
    sub.append(...levels.map((level) => {
      const pick = menuItem("pick-level", current && level === state.choice.effort, el("span", "pick-name", effortName(level)));
      if (level === runs) pick.dataset.runs = "";  // The arrows open the submenu here, on the effort the model would run at.
      pick.addEventListener("click", () => choose(id, model, level));
      pick.addEventListener("pointermove", () => pick.focus({ preventScroll: true }));
      const each = el("li");
      each.setAttribute("role", "none");
      each.append(pick);
      return each;
    }));
    li.append(sub);
    return li;
  }

  function drillRow(label, extra, go) {
    // A row that replaces the list: on click, Enter, Right, or once the pointer moved onto it rests there, so passing over it,
    // or a list swapped in under a resting pointer, does nothing.
    const parts = [el("span", "pick-name", label)];
    if (extra?.logo) parts.unshift(extra.logo);
    if (extra?.note) parts.push(el("span", "pick-effort", extra.note));
    const item = menuItem("pick-item", false, ...parts, icon("chevron"));
    item.setAttribute("role", "menuitem");
    item.removeAttribute("aria-checked");
    item.lastElementChild.classList.add("pick-end", "more");
    item.dataset.drill = "";
    let rest = 0;
    item.addEventListener("click", () => { clearTimeout(rest); go(); });
    item.addEventListener("pointermove", () => {
      item.closest(".pick-menu").querySelectorAll(".pick-row.open").forEach((open) => open.classList.remove("open"));
      item.focus({ preventScroll: true });
      clearTimeout(rest);
      rest = setTimeout(() => item.isConnected && go(), 300);  // Nothing once its list was replaced, by a click or the keyboard.
    });
    item.addEventListener("pointerleave", () => clearTimeout(rest));
    return option(item);
  }

  function backRow(label, go) {
    const item = menuItem("pick-item pick-back", false, icon("chevron"), el("span", "pick-name", label));
    item.setAttribute("role", "menuitem");
    item.removeAttribute("aria-checked");
    item.dataset.back = "";
    item.addEventListener("click", go);
    item.addEventListener("pointermove", () => {
      item.closest(".pick-menu").querySelectorAll(".pick-row.open").forEach((open) => open.classList.remove("open"));
      item.focus({ preventScroll: true });
    });
    return option(item);
  }

  function showPanel(keyboard) {
    const menu = $("convo-pick-menu");
    const ids = offered();
    let parts;
    if (!panel.id) {
      parts = ids.map((id) => drillRow(PANEL_NAMES[id] || agent(id),
        { logo: logo(id), note: id === provider() ? modelName(id, state.choice.model) : "" }, () => { panel = { id, more: false }; showPanel(true); }));
    } else {
      const id = panel.id;
      const models = catalog(id);
      // Older models, pinned versions, the project's default, and any other name go under More models, with a field to type one.
      const base = state.detail ? state.detail.model : state.options.projects[state.fresh.project].models[id];
      const older = models.filter((row) => row.current === false).map((row) => row.id);
      for (const extra of [base, id === provider() ? state.choice.model : null]) {
        if (extra && !models.some((row) => row.id === extra) && !older.includes(extra)) older.push(extra);
      }
      if (!base) older.push("");
      parts = [];
      if (panel.more) parts.push(backRow("More models", () => { panel.more = false; showPanel(true); }));
      else if (ids.length > 1) parts.push(backRow(PANEL_NAMES[id] || agent(id), () => { panel = { id: null, more: false }; showPanel(true); }));
      if (panel.more) {
        parts.push(...older.map((model) => modelRow(id, model)), otherRow(id));
      } else {
        parts.push(...models.filter((row) => row.current !== false).map((row) => modelRow(id, row.id)));
        // What is chosen may be one of the older models: named beside More models, so the list still shows it.
        const chosen = id === provider() && older.includes(state.choice.model) ? modelName(id, state.choice.model) : "";
        parts.push(drillRow("More models", { note: chosen }, () => { panel.more = true; showPanel(true); }));
      }
    }
    menu.replaceChildren(...parts);
    // By keyboard the list opens on its first choice; otherwise on what is chosen, so a glance shows it.
    // More models may hold only the field to type a name: then the way back, so the keys still work.
    const first = menu.querySelector(".pick-item:not([data-back])") || menu.querySelector(".pick-item");
    (keyboard ? first : menu.querySelector('.pick-item[aria-checked="true"]') || first)?.focus();
  }

  function otherRow(id) {
    // Any name the CLI takes can still be typed: Hearth checks it when the message is sent.
    const other = el("li", "pick-other");
    other.setAttribute("role", "none");
    const input = el("input");
    Object.assign(input, { type: "text", placeholder: "Other model", autocomplete: "off", spellcheck: false });
    input.setAttribute("aria-label", "Other model");
    input.addEventListener("keydown", (event) => {
      const model = input.value.trim();
      if (event.key !== "Enter" || !model) return;
      event.preventDefault();
      choose(id, model, effortFor(id, model));
    });
    other.append(input);
    return other;
  }

  function buildModels() {
    if (!offered().length) return false;
    // A conversation opens on its own agent's models; a new one on the agents, unless the project allows only one.
    const ids = offered();
    panel = { id: ids.length === 1 ? ids[0] : null, more: false };
    showPanel(false);
  }

  function choices(menu, rows) {
    // A plain menu of choices: [name, note, checked, pick] each.
    $(menu).replaceChildren(...rows.map(([name, note, checked, pick]) => {
      const words = el("span", "pick-words");
      words.append(el("span", "pick-name", name));
      if (note) words.append(el("small", "pick-note", note));
      const item = menuItem("pick-item", checked, words, icon("check"));
      item.lastElementChild.classList.add("pick-end", "check");
      item.addEventListener("pointermove", () => item.focus({ preventScroll: true }));
      item.addEventListener("click", () => {
        $(menu).hidePopover();
        changeFresh(pick);
      });
      return option(item);
    }));
  }

  function buildProjects() {
    if (!freshShown() || !state.options) return false;
    choices("convo-project-menu", Object.keys(state.options.projects).map((name) => [name, "", name === state.fresh.project,
      (fresh) => { fresh.project = name; }]));
  }

  function buildAccess() {
    if (!freshShown()) return false;
    choices("convo-access-menu", Object.entries(ACCESS).map(([mode, [name, note]]) => [name, note, mode === state.fresh.mode,
      (fresh) => { fresh.mode = mode; }]));
  }

  function menuKeys(event) {
    // Arrows move through the choices, right opens a model's efforts and left closes them, Enter picks.
    const menu = event.currentTarget;
    const inSub = event.target.closest(".pick-sub");
    const row = event.target.closest(".pick-row");
    const items = inSub ? [...inSub.querySelectorAll(".pick-level")] : [...menu.querySelectorAll(".pick-item, .pick-other input")];
    const at = items.indexOf(event.target);
    const move = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (move && at >= 0) {
      if (!inSub) menu.querySelectorAll(".pick-row.open").forEach((open) => open.classList.remove("open"));
      items[(at + move + items.length) % items.length].focus();
    }
    else if (event.key === "ArrowRight" && event.target.dataset.drill !== undefined) event.target.click();
    else if (event.key === "ArrowLeft" && !inSub && menu.querySelector("[data-back]")) menu.querySelector("[data-back]").click();
    else if (event.key === "ArrowRight" && row && !inSub && row.querySelector(".pick-sub")) {
      row.classList.add("open");
      (row.querySelector(".pick-level[data-runs]") || row.querySelector(".pick-level")).focus();
    } else if ((event.key === "ArrowLeft" || event.key === "Escape") && inSub) {
      row.classList.remove("open");
      row.querySelector(".pick-item").focus();
    } else return;
    event.preventDefault();
    event.stopPropagation(); // Escape here closes a submenu only: never the menu, and never the running reply.
  }

  function requestId() {
    return (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`).replace(/[^A-Za-z0-9_-]/g, "");
  }

  // ---------- the conversation ----------

  function select(id, keepAttachments = false) {
    if (id === state.selected) return;
    if (state.selected) {
      saveDraft(state.selected); // Saved on every switch, not only after the pause.
    } // The reading position is kept by the scroll listener: here the view may have just been unhidden, with its offset lost.
    state.selected = id;
    state.place = id ? state.places.get(id) || { bottom: true } : null;
    state.changesKey = "";
    state.archiveConfirm = null;
    $("convo-archive-confirm").hidden = true;
    $("convo-archive").hidden = !id;
    if ($("convo-takeaway")) $("convo-takeaway").hidden = true;
    clearTimeout(state.memoryTimer);
    closeMemoryMenu();
    if (!keepAttachments) {
      state.attachments = [];
      renderAttachments();
      state.memory = [];
      renderMemoryChips();
    }
    $("convo-changes-count").textContent = "";
    $("convo-changes-card").hidden = true;
    $("convo-changes-body").replaceChildren(el("p", "empty", id ? "Reading this conversation's changes…" : "Open a conversation to see what it changed."));
    $("convo-meta").replaceChildren(el("p", "empty", id ? "" : "Open a conversation to see how it runs."));
    $("convo-commands").replaceChildren();
    $("convo-open").disabled = !id;
    state.detail = null;
    $("convo-pick").replaceChildren(); // Never the last conversation's agent while this one loads.
    state.turns = new Map();
    state.sending = null;
    $("convo-log").replaceChildren();
    freshView(false);
    $("convo-pane").hidden = !id;
    $("convo-message").value = (state.drafts.get(id) || {}).text || "";
    $("convo-send-error").hidden = true;
    renderList();
  }

  // ---------- drafts (ADR-0044) ----------
  // Each draft has a version that only grows. The server keeps the newest it has seen, so a save that arrives late,
  // or after its text was sent, changes nothing. The shell's storage is in memory, so drafts live in the session's folder.

  function version() {
    state.seq = Math.max(Date.now(), state.seq + 1);
    return state.seq;
  }

  function typed(id, text) {
    const draft = state.drafts.get(id) || { saved: 0, timer: 0 };
    Object.assign(draft, { text, at: version(), clearing: false });
    state.drafts.set(id, draft);
    clearTimeout(draft.timer);
    draft.timer = setTimeout(() => saveDraft(id), 400);
  }

  function saveDraft(id) {
    const draft = state.drafts.get(id);
    if (!draft) return Promise.resolve();
    clearTimeout(draft.timer);
    if (draft.at <= draft.saved) return Promise.resolve();
    const { text, at } = draft;
    const saving = api(`sessions/${encodeURIComponent(id)}/draft`, { text, at })
      .then(() => { draft.saved = Math.max(draft.saved, at); draft.failed = false; })
      .catch(() => { draft.failed = true; }) // Kept in the page; the next keystroke, switch, or quit tries again.
      .then(() => { if (id === state.selected) composer(); })
      .finally(() => state.saving.delete(saving));
    state.saving.add(saving);
    return saving;
  }

  async function flushDrafts() {
    // The app calls this before it stops the backend: true only once every draft is saved, so a failed save is never quit past unseen.
    // Text in a new conversation has no folder to be saved in before its first message, so it always counts as unsaved.
    for (const id of state.drafts.keys()) saveDraft(id);
    await Promise.allSettled([...state.saving]);
    window.HearthNotes?.flushDraft?.();
    const cleanEditors = !window.HearthNotes?.isDirty?.() && !window.Hearth.padDirty?.();
    return [...state.drafts.values()].every((draft) => draft.at <= draft.saved) && !state.fresh?.text.trim() && cleanEditors;
  }
  window.Hearth.flushDrafts = flushDrafts;

  function adoptDraft(session) {
    // The saved draft fills the composer only when this page has nothing newer for the conversation.
    const local = state.drafts.get(session.id);
    if (local && local.at >= session.draft.at) return;
    state.drafts.set(session.id, { text: session.draft.text, at: session.draft.at, saved: session.draft.at, timer: 0 });
    state.seq = Math.max(state.seq, session.draft.at);
    if (session.id === state.selected) $("convo-message").value = session.draft.text;
  }

  function running() {
    const turns = (state.detail && state.detail.turns) || [];
    const last = turns[turns.length - 1];
    if (!last) return null;
    if (!last.finished) return last;
    return last.check && !last.check.finished ? last.check : null; // The check Hearth runs after a turn stops like a turn.
  }

  function percent(value) {
    return typeof value === "number" ? `${+value.toFixed(1)}%` : ""; // UI-8: a missing number is left out, never shown as 0%.
  }

  function usageWindow(name, value, reached) {
    if (typeof value !== "number") return ""; // UI-8: a window with no figure is left out.
    const item = el("span", "usage-window");
    const bar = el("meter", reached ? "reached" : "");
    Object.assign(bar, { min: 0, max: 100, value });
    bar.setAttribute("aria-hidden", "true"); // The number beside it says the same.
    item.append(bar, `${name} ${percent(value)}`);
    return item;
  }

  function renderUsage() {
    // Shown only: nothing here, or in the backend's send, stops a message at any level.
    const level = 90;
    const reached = (provider, value) => provider === state.detail?.provider && typeof value === "number" && value >= level;
    $("convo-usage").replaceChildren(...METERED.flatMap((provider) => {
      const row = (state.usage || []).find((item) => item.provider === provider) || {};
      return [el("span", "usage-agent", agent(provider)),
              usageWindow("5-hour", row.five_hour, reached(provider, row.five_hour)), usageWindow("week", row.week, reached(provider, row.week))];
    }));
    const mine = (state.usage || []).find((item) => item.provider === state.detail?.provider) || {};
    const over = [["5-hour", mine.five_hour], ["weekly", mine.week]].filter(([, value]) => reached(mine.provider, value));
    const warning = $("convo-usage-warning");
    const text = over.length ? `${agent(mine.provider)} has used ${over.map(([name, value]) => `${percent(value)} of its ${name} limit`).join(" and ")}.` : "";
    warning.hidden = !over.length;
    if (warning.textContent !== text) warning.textContent = text; // Its own live region: unchanged text is not announced again.
  }

  function renderDetail() {
    const session = state.detail;
    if (!session) return;
    renderUsage();
    $("convo-title").textContent = shown(session.title);
    $("convo-project-name").textContent = session.project;
    const field = (label, value) => {
      const row = el("div", "field");
      row.append(el("span", "field-label", label), el("span", "field-value", shown(value)));
      return row;
    };
    $("convo-meta").replaceChildren(field("Agent", agent(session.provider)), field("Model asked for", session.model || "the CLI's default"),
      field("Effort", session.effort), field("May", session.mode === "full" ? "full access: any command, without asking" : session.mode === "edit" ? `edit, guarded: ${{ claude: "Claude asks before a command", codex: "Codex stays in its sandbox", antigravity: "Gemini edits files and runs no command" }[session.provider] || "guarded"}` : "read only"),
      field("Agent session kept", session.resumable ? "yes, the next message resumes it" : "not yet"), field("Work folder", session.worktree));
    $("convo-meta").lastElementChild.lastElementChild.classList.add("path");
    $("convo-mode").replaceChildren(icon("shield"), el("span", "", capability(session.provider, session.mode)));
    capabilityBadge(session.provider, session.mode);
    if (state.choiceFor !== session.id) {
      // Filled when a conversation opens and after a send, never on a poll: a choice being made is not overwritten.
      state.choiceFor = session.id;
      state.choice = { model: session.model || "", effort: session.effort || "" };
      renderPick();
    }
    renderList();
    const commands = $("convo-commands");
    commands.replaceChildren(el("span", "", session.commands?.description || ""));
    if (session.commands?.check) commands.append(" ", el("code", "", session.commands.check), " may run.");
    if (session.commands?.turn_check) commands.append(" Codex was told to run ", el("code", "", session.commands.turn_check), " for its own checks.");
    if (session.commands?.host_check) commands.append(" After a turn that changes files, Hearth runs ", el("code", "", session.commands.host_check), " outside the sandbox.");
    commands.append(" Hearth cannot approve extra commands here.");
    $("convo-badge").replaceChildren(session.status ? badge(session.status) : el("span", "badge other", "new"));
    $("convo-pr").hidden = !safeLink(session.pr);
    if (safeLink(session.pr)) $("convo-pr").href = safeLink(session.pr);
    else $("convo-pr").removeAttribute("href");
    $("convo-publish").hidden = session.mode === "read";
    const finished = session.turns.filter((turn) => turn.finished).length;
    const key = `${session.id}:${finished}`;
    if (key !== state.changesKey) {
      state.changesKey = key;
      loadChanges(session.id, key);
    }
    const log = $("convo-log");
    if (!session.turns.length && !log.children.length) {
      log.append(el("li", "empty convo-empty", "Starting a conversation runs nothing. Your first message starts the agent; Hearth shows what it does as it happens."));
    }
    for (const turn of session.turns) {
      let view = state.turns.get(turn.dir);
      if (!view) {
        log.querySelector(".convo-empty")?.remove();
        view = turnView(turn);
        state.turns.set(turn.dir, view);
        stick(() => log.append(view.node));
      }
      view.turn = turn;
      footer(view);
    }
    composer();
  }

  function turnView(turn) {
    const node = el("li", "convo-turn");
    const mine = el("div", "message mine");
    const myBody = el("div");
    myBody.append(el("div", "message-head", "You"), el("p", "said-text", turn.message));
    if ((turn.attachments || []).length || (turn.memory || []).length) {
      const strip = el("div", "turn-attachments");
      for (const item of turn.attachments || []) {
        const chip = el("span", "attachment-chip");
        chip.append(el("span", "", item.name || "file"));
        strip.append(chip);
      }
      for (const item of turn.memory || []) {
        const chip = el("span", "attachment-chip memory-chip");
        const location = shown(item.location) || "note";
        chip.title = item.section ? `${location} · ${shown(item.section)}` : location;
        chip.append(el("span", "", location));
        strip.append(chip);
      }
      myBody.append(strip);
    }
    mine.append(myBody);
    const reply = el("div", "message reply");
    const head = el("div", "message-head", agent(state.detail.provider));
    head.append(el("small", "", "agent output"));
    const items = el("ol", "reply-items");
    const foot = el("div", "turn-foot");
    const body = el("div");
    body.append(head, items, foot);
    reply.append(body);
    node.append(mine, reply);
    return { node, items, foot, turn, offset: 0, done: false, draft: null, tool: null, footKey: "", work: null, steps: 0, failed: 0 };
  }

  // ADR-0045: a command Claude asked to run. Decided ones say what was decided, in the turn;
  // a pending one docks above the message box (dock()) and waits for Allow once or Deny.
  function approvalViews(turn) {
    const said = { allowed: "You allowed", denied: "You declined", expired: "Nobody answered in time, so Hearth refused",
      cancelled: "Never answered, because the reply ended:", refused: "Hearth refused without asking:" };
    return (turn.approvals || []).filter((entry) => entry.decision).map((entry) => {
      const note = el("p", "turn-note", `${said[entry.decision] || entry.decision} `);
      note.append(el("code", "", entry.command || entry.reason || entry.tool));
      if (entry.command && entry.reason) note.append(` ${entry.reason}`);
      return note;
    });
  }

  function approvalBox(entry) {
    const box = el("div", "approval");
    box.append(el("p", "approval-title", `${agent(state.detail.provider)} asks to run a command`), el("pre", "approval-command", entry.command));
    if (entry.description) box.append(el("p", "turn-note", entry.description));
    box.append(el("p", "turn-note", `It runs in ${state.detail.worktree}, inside Claude Code's sandbox: no network, none of your `
      + "sign-ins, and no writes outside this folder. Allowing covers this one command. Unanswered, it is refused after 10 minutes."));
    const row = el("div", "approval-actions");
    for (const [label, allow, style] of [["Allow once", true, "btn small primary"], ["Deny", false, "btn small"]]) {
      const button = el("button", style, label);
      button.type = "button";
      button.addEventListener("click", () => answer(entry.request_id, allow, row));
      row.append(button);
    }
    box.append(row);
    return box;
  }

  // Shows the running turn's pending approvals docked on the message box; rebuilt only when they change. Returns how many wait.
  function dock() {
    const turn = running();
    const pending = ((turn && turn.approvals) || []).filter((entry) => !entry.decision);
    const key = `${state.selected}:${pending.map((entry) => entry.request_id).join(",")}`;
    if (key !== state.askKey) {
      state.askKey = key;
      const inner = el("div", "ask-inner");
      inner.append(...pending.map(approvalBox));
      $("convo-ask").replaceChildren(inner);
      $("convo-ask").classList.toggle("open", pending.length > 0);
      $("convo-ask").inert = !pending.length;
    }
    return pending.length;
  }

  async function answer(request, allow, row) {
    const from = state.selected;
    for (const button of row.children) button.disabled = true;
    try {
      await api(`sessions/${encodeURIComponent(from)}/answer`, { request, allow });
      if (state.selected === from) $("convo-send-error").hidden = true;
    } catch (failure) {
      if (state.selected !== from) return; // Shown only with the conversation it is about.
      $("convo-send-error").hidden = false;
      $("convo-send-error").textContent = failure.message;
    }
    await tick();
  }

  function footer(view) {
    const { turn } = view;
    // Whether anything arrived is part of the key: on reopening, the footer is drawn before the transcript is read.
    const key = JSON.stringify([turn.finished, turn.outcome, turn.model_used, turn.warnings, turn.error, Boolean(view.draft),
      view.items.children.length > 0, turn.left_running, turn.left_in_folder, turn.cleanup_unchecked, turn.check, turn.denied, turn.approvals]);
    if (key === view.footKey) return;
    view.footKey = key;
    const parts = [];
    if (!turn.finished) {
      const line = el("p", "turn-live");
      line.append(el("span", "pulse"), el("span", "", view.items.children.length ? "Working…" : "Starting the agent…"));
      parts.push(line, ...approvalViews(turn));
    } else {
      const line = el("p", "turn-meta");
      const took = window.Hearth.span(turn.started, turn.finished);
      line.append(badge(turn.outcome), ...(took ? [el("span", "", took)] : []), el("span", "", `asked for ${turn.model || "the CLI's default"} · ${turn.model_used ? `reported ${shown(turn.model_used)}` : "the CLI named no model"}`));
      if (turn.sandbox_used) line.append(el("span", "", `sandbox ${turn.sandbox_used}`));
      parts.push(line);
      if ((turn.warnings || []).some((warning) => warning.includes("unrecognized_model"))) {
        parts.push(el("p", "turn-note", "Claude Code flagged this model name as unrecognized. Whether a different model answered is not known."));
      }
      if (turn.outcome === "cancelled") {
        // Who stopped it comes only from the record; older records did not keep it, and it is never guessed.
        const who = { keeper: "You stopped this reply.", quit: "Hearth stopped this reply when it quit.",
          timeout: "Hearth stopped this reply because it ran too long." }[turn.stopped_by] || "Stop reason not recorded.";
        const kept = view.draft || view.items.children.length
          ? " Hearth keeps what arrived above; the agent's own session does not, so it will not remember this reply."
          : " No output had arrived.";
        parts.push(el("p", "turn-note", who + kept));
      }
      // What a stop left behind comes only from the record, so a stop is never shown as complete when it was not.
      if ((turn.left_running || []).length) {
        parts.push(el("p", "turn-note failed", `Hearth could not stop ${turn.left_running.length} process(es) this reply started: ${turn.left_running.join(", ")}. Check them with ps.`));
      }
      if ((turn.left_in_folder || []).length) {
        parts.push(el("p", "turn-note failed", `Still running in this conversation's folder, and not stopped by Hearth: ${turn.left_in_folder.join(", ")}. Check them with ps.`));
      }
      if (turn.cleanup_unchecked) {
        parts.push(el("p", "turn-note failed", "Hearth could not list processes when it stopped this reply, so some of its work may still be running."));
      }
      if (turn.outcome === "interrupted") {
        parts.push(el("p", "turn-note failed", "Hearth stopped this reply when it quit or lost its backend. Nothing was resent; send again to continue."));
      }
      if (turn.outcome === "failed") parts.push(el("p", "turn-note failed", shown(turn.error)));
      parts.push(...approvalViews(turn));
      if ((turn.denied || []).length && !(turn.approvals || []).length) {  // With approvals, each refusal is listed above, once.
        parts.push(el("p", "turn-note", `${agent(state.detail.provider)} asked to use ${turn.denied.join(", ")}. Hearth cannot approve that yet, so it was refused.`));
      }
      if (turn.check) parts.push(checkView(turn.check));
    }
    if (view.draft && turn.finished) view.draft.classList.add("partial");
    workLine(view);
    view.foot.replaceChildren(...parts);
  }

  function checkView(check) {
    // ADR-0047: the project's check Hearth ran after this turn, outside the sandbox; its result opens the next message.
    const box = el("div", "turn-foot");
    const line = el("p", check.finished ? "turn-meta" : "turn-live");
    if (!check.finished) {
      line.append(el("span", "pulse"), el("span", "", "Hearth is running "), el("code", "", check.command), el("span", "", " outside the sandbox…"));
      box.append(line);
      return box;
    }
    line.append(badge(check.outcome), el("span", "", "Hearth ran "), el("code", "", check.command),
      el("span", "", check.exit_code === null ? "" : ` · exit code ${check.exit_code}`));
    box.append(line);
    if (check.outcome === "cancelled") {
      box.append(el("p", "turn-note", { keeper: "You stopped the check.", quit: "Hearth stopped the check when it quit." }[check.stopped_by] || "Stop reason not recorded."));
    }
    if (check.outcome === "interrupted") box.append(el("p", "turn-note failed", "Hearth stopped the check when it lost its backend."));
    if (check.error) box.append(el("p", "turn-note failed", check.error));
    if (check.tail) box.append(el("pre", "step-output", check.tail));
    box.append(el("p", "turn-note", "Your next message to the agent starts with this result."));
    return box;
  }

  async function readTurn(view) {
    if (view.reading) return; // A second refresh while one is reading would show the same events twice.
    view.reading = true;
    try {
      await readPages(view);
    } finally {
      view.reading = false;
    }
  }

  async function readPages(view) {
    const id = state.selected;
    for (;;) {
      const page = await api(`workbench/transcript/${encodeURIComponent(id)}/${encodeURIComponent(view.turn.dir)}/${view.offset}`);
      if (id !== state.selected) return;
      const more = page.offset > view.offset;
      view.offset = page.offset;
      stick(() => page.items.forEach((item) => add(view, item)));
      if (page.finished && !more) {
        view.done = true;
        footer(view);
      }
      if (!more) return;
    }
  }

  function add(view, item) {
    // Partial text grows in place and is replaced by the whole message when it lands; a stop keeps what arrived.
    if (item.kind === "delta") {
      if (!view.draft) {
        view.draft = el("li", "reply-text draft");
        view.items.append(view.draft);
      }
      view.draft.textContent += item.text;
      if (item.end) add(view, { kind: "message", text: view.draft.textContent });  // agy's reply is whole only in its pieces.
    } else if (item.kind === "message") {
      if (view.draft) view.draft.remove();
      view.draft = null;
      const text = el("li", "reply-text md");
      text.append(...window.Hearth.rich(item.text));
      view.items.append(text);
    } else if (item.kind === "tool") {
      const step = el("li", "reply-step");
      const details = el("details");
      const summary = el("summary");
      summary.append(el("span", "step-tool", `${item.subagent ? "subagent · " : ""}${item.tool || "tool"}`), el("span", "step-arg", item.text));
      details.append(summary);
      step.append(details);
      steps(view).append(step);
      view.tool = details;
      if (item.id) (view.calls ||= {})[item.id] = details;
      view.steps += 1;
      workLine(view);
    } else if (item.kind === "output") {
      // A result goes to the call it answers: a subagent's own steps run between its start and its report.
      const tool = (item.for && view.calls?.[item.for]) || view.tool;
      const pre = el("pre", `step-output${item.error ? " error" : ""}`, item.text || "(no output)");
      if (tool) tool.append(pre);
      else {  // Output with no tool line before it; append() returns nothing, so it cannot be chained.
        const step = el("li", "reply-step");
        step.append(pre);
        steps(view).append(step);
      }
      if (item.note) return;  // A prompt or loaded text, not a result: it settles nothing.
      if (item.error) {
        tool?.classList.remove("done");
        tool?.classList.add("error");
        if (tool) tool.open = true;
        view.failed += 1;
        view.work.open = true; // Folding never hides a failed step.
        workLine(view);
      } else if (!tool?.classList.contains("error")) tool?.classList.add("done");
    } else if (item.kind === "error" || (item.kind === "result" && item.error)) {
      view.items.append(el("li", "reply-text failed", shown(item.text)));
    }
  }

  function steps(view) {
    // A turn's tool work folds into one line where it began, so the reply reads as text; opening it shows every step.
    if (!view.work) {
      view.work = el("details", "work-steps");
      view.work.append(el("summary"), el("ol", "work-list"));
      const holder = el("li", "reply-work");
      holder.append(view.work);
      view.items.append(holder);
    }
    return view.work.lastElementChild;
  }

  function workLine(view) {
    if (!view.work) return;
    const { turn } = view;
    const took = turn.finished && window.Hearth.span(turn.started, turn.finished);
    const words = [took ? `Worked for ${took}` : turn.finished ? "Worked" : "Working", `${view.steps} step${view.steps === 1 ? "" : "s"}`];
    if (view.failed) words.push(`${view.failed} failed`);
    view.work.firstElementChild.replaceChildren(el("span", "", words.join(" · ")), icon("chevron"));
    view.work.classList.toggle("error", view.failed > 0);
  }

  function restorePlace() {
    // Back where the keeper left this conversation, once its turns are shown; at the bottom if they were there.
    if (!state.place || state.turns.size === 0 || [...state.turns.values()].some((view) => view.reading)) return;
    const scroller = $("convo-scroll");
    scroller.scrollTop = state.place.bottom ? scroller.scrollHeight : state.place.top;
    state.place = null;
  }

  // ---------- changes and the work folder ----------

  async function loadChanges(id, key) {
    try {
      const { changes } = await api(`sessions/${encodeURIComponent(id)}/changes`);
      if (key !== state.changesKey) return;
      const count = changes.files.length + changes.untracked_hidden;
      $("convo-changes-count").textContent = count ? String(count) : "";
      $("convo-changes-card").hidden = !count;
      $("convo-changes-line").replaceChildren(el("strong", "", `${count} changed file${count === 1 ? "" : "s"}`),
        el("span", "diff-count add", `+${changes.added}`), el("span", "diff-count del", `−${changes.removed}`), el("span", "meta", "in this conversation's worktree"));
      const parts = [el("p", "meta", count ? `${count} file${count === 1 ? "" : "s"} · +${changes.added} −${changes.removed} since the conversation began` : "")];
      if (changes.files.length) {
        const list = el("ul", "changed-files");
        const names = { M: "changed", A: "added", D: "deleted", T: "type changed", "?": "new, not committed" };
        changes.files.forEach((file) => {
          const row = el("li");
          row.append(el("span", "id", file.path), el("span", "meta", names[file.status] || file.status));
          list.append(row);
        });
        parts.push(list);
      }
      if (changes.untracked_hidden) parts.push(el("p", "meta", `${changes.untracked_hidden} more new files are not listed. Open the work folder to see them.`));
      if (changes.diff) parts.push(...window.Hearth.files(changes.diff));
      else parts.push(el("p", "empty", "No changes in this conversation's worktree yet."));
      if (changes.truncated) parts.push(el("p", "meta", "This diff is long, so only its beginning is shown. Open the work folder for the rest."));
      $("convo-changes-body").replaceChildren(...parts);
    } catch (failure) {
      if (key !== state.changesKey) return;
      $("convo-changes-count").textContent = "unavailable";
      $("convo-changes-body").replaceChildren(el("p", "status error", failure.message));
    }
  }

  async function openFolder() {
    const from = state.selected;
    try {
      await api(`sessions/${encodeURIComponent(from)}/open`, {});
    } catch (failure) {
      if (state.selected !== from) return; // Shown only with the conversation it is about.
      $("convo-send-error").hidden = false;
      $("convo-send-error").textContent = failure.message;
    }
  }

  async function publish() {
    const from = state.selected;
    state.publishing = from;
    composer();
    try {
      const { session } = await api(`sessions/${encodeURIComponent(from)}/publish`, {});
      if (state.selected === from) {
        state.detail = { ...state.detail, pr: session.pr };
        renderDetail();
        $("convo-send-error").hidden = true;
      }
    } catch (failure) {
      if (state.selected !== from) return; // Shown only with the conversation it is about.
      $("convo-send-error").hidden = false;
      $("convo-send-error").textContent = failure.message;
    } finally {
      state.publishing = null;
      composer();
    }
  }

  function stick(change) {
    // Follow new output only while the keeper is at the bottom; reading further up is never interrupted.
    const scroller = $("convo-scroll");
    const atBottom = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80;
    change();
    if (atBottom) scroller.scrollTop = scroller.scrollHeight;
  }

  // While an agent works, thin wisps and a few sparks rise off the message box's top corners (UI-5: running work only).
  // The loop runs only while working or while sparks are still fading, and never with reduced motion.
  const fire = { on: false, parts: [], frame: 0, last: 0, wisps: 0, sparks: 0 };
  const FLAME = [[255, 214, 110], [255, 154, 31], [232, 70, 28]];
  function flameAt(t) {
    const k = Math.min(1, t) * 2, i = Math.min(1, Math.floor(k)), f = k - i, a = FLAME[i], b = FLAME[i + 1];
    return a.map((v, j) => Math.round(v + (b[j] - v) * f)).join(", ");
  }
  function sparks(on) {
    fire.on = on && !matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (fire.on && !fire.frame) { fire.last = performance.now(); fire.frame = requestAnimationFrame(burn); }
  }
  function burn(now) {
    const canvas = $("convo-sparks"), ctx = canvas.getContext("2d");
    const dpr = devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight;
    if (canvas.width !== Math.round(w * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr); }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const dt = Math.min(0.05, (now - fire.last) / 1000);
    fire.last = now;
    if (fire.on && w) {
      fire.wisps += dt * 4; fire.sparks += dt * 6;
      for (; fire.wisps >= 1; fire.wisps--) fire.parts.push(ember(true, w, h));
      for (; fire.sparks >= 1; fire.sparks--) fire.parts.push(ember(false, w, h));
    }
    ctx.globalCompositeOperation = "lighter";
    ctx.lineCap = "round";
    fire.parts = fire.parts.filter((p) => (p.life += dt) < p.ttl);
    for (const p of fire.parts) {
      p.phase += dt * p.freq * 6.283;
      p.x += (p.vx + Math.cos(p.phase) * p.sway) * dt;
      p.y += p.vy * dt;
      p.vy *= p.wisp ? 0.992 : 0.996;
      p.trail.push(p.x, p.y);
      if (p.trail.length > (p.wisp ? 96 : 14)) p.trail.splice(0, 2);
      const t = p.life / p.ttl, fade = t < 0.12 ? t / 0.12 : 1 - (t - 0.12) / 0.88;
      const rgb = flameAt(t * (p.wisp ? 1.1 : 0.9)), peak = p.wisp ? 0.5 : 0.95, n = p.trail.length / 2;
      for (let j = 1; j < n; j++) {  // Each trail thins and fades toward its tail.
        const u = j / (n - 1);
        ctx.strokeStyle = `rgba(${rgb}, ${peak * fade * u})`;
        ctx.lineWidth = p.width * (0.25 + 0.75 * u) * (1 - t * 0.4);
        ctx.beginPath();
        ctx.moveTo(p.trail[j * 2 - 2], p.trail[j * 2 - 1]);
        ctx.lineTo(p.trail[j * 2], p.trail[j * 2 + 1]);
        ctx.stroke();
      }
    }
    if (!state.visible || !w) { fire.parts = []; fire.frame = 0; return; }  // Hidden: stop; composer() restarts it when shown.
    fire.frame = fire.on || fire.parts.length ? requestAnimationFrame(burn) : 0;
  }
  // Mostly from near the corners, some from anywhere along the top edge.
  function ember(wisp, w, h) {
    const corner = Math.random() < (wisp ? 0.55 : 0.75);
    const x = corner ? (Math.random() < 0.5 ? 16 + Math.random() * 70 : w - 16 - Math.random() * 70) : 40 + Math.random() * Math.max(0, w - 80);
    return { wisp, x, y: h - 4, trail: [], vx: (Math.random() - 0.5) * (wisp ? 6 : 12), vy: -(wisp ? 34 + Math.random() * 22 : 26 + Math.random() * 30),
      sway: wisp ? 14 + Math.random() * 14 : 6, freq: wisp ? 1.6 + Math.random() * 1.4 : 3, life: 0,
      ttl: wisp ? 1.6 + Math.random() * 1.2 : 1.2 + Math.random() * 1.2, width: wisp ? 1.8 + Math.random() * 1.6 : 1 + Math.random() * 0.8, phase: Math.random() * 6.283 };
  }

  function composer() {
    const turn = running();
    const busy = Boolean(state.sending);  // While a turn runs, Send still queues one message.
    const status = state.detail && state.detail.status;
    const fire = dock() ? "asks" : turn || busy ? "working" : status === "cancelled" ? "ash"
      : status === "failed" || status === "interrupted" ? "failed" : "idle";
    $("convo-composer").dataset.fire = fire;
    sparks(fire === "working");
    $("convo-send").disabled = busy || !$("convo-message").value.trim() || !provider();
    // While a turn runs, Send keeps one message to start after it.
    $("convo-send").setAttribute("aria-label", state.sending ? "Sending…" : !provider() ? "Send"
      : `${turn ? "Queue for" : "Send to"} ${agent(provider())}`);
    $("convo-send").title = $("convo-send").getAttribute("aria-label");
    $("convo-send").firstElementChild.firstElementChild.setAttribute("href", turn ? "#i-plus" : "#i-arrow");
    renderQueued();
    $("convo-stop").hidden = !turn;
    $("convo-archive").hidden = !state.detail || freshShown();
    $("convo-archive").disabled = Boolean(turn) || Boolean(state.archiving);
    $("convo-archive-confirm").hidden = state.archiveConfirm !== state.selected;
    const takeaway = $("convo-takeaway");
    if (takeaway) {
      takeaway.hidden = !state.detail || freshShown() || !(state.detail.turns && state.detail.turns.length);
      takeaway.disabled = Boolean(turn) || Boolean(state.takeawayBusy);
      takeaway.textContent = state.takeawayBusy ? "Drafting…" : "Save takeaway";
    }
    $("convo-publish").disabled = Boolean(turn) || Boolean(state.publishing);
    $("convo-publish").textContent = state.publishing ? "Pushing…" : state.detail?.pr ? "Commit and push" : "Commit and open PR";
    $("convo-message").placeholder = provider() ? `Message ${agent(provider())}` : "";
    const mine = state.drafts.get(state.selected) || {};
    $("convo-hint").textContent = mine.failed && mine.clearing
      ? "Hearth could not remove the message you sent from this conversation's draft. It tries again; if you quit now, the sent message comes back as a draft when you reopen."
      : mine.failed ? "Draft not saved: Hearth did not answer. It stays here and is saved again as you type."
      : turn ? "⌘↩ queues it for after this reply · Esc stops the reply" : "Drafts stay with their conversation · ⌘↩ sends";
    if (turn) say(`${agent(state.detail.provider)} is replying.`);
    else if (state.detail && state.detail.status === "done") say("Reply finished.");
    else if (state.detail && state.detail.status === "cancelled") say("Stopped. What arrived before Stop is kept here.");
    else if (state.detail && state.detail.status) say(`The last turn ${state.detail.status === "failed" ? "failed" : "was interrupted"}.`);
  }

  function renderQueued() {
    // The one message waiting for this turn to end, or held after a turn that did not end done, until it starts.
    const box = $("convo-queued");
    const queued = state.detail?.queued;
    const busy = Boolean(running());
    const key = JSON.stringify([queued || null, busy]);
    if (box.dataset.key === key) return;
    box.dataset.key = key;
    box.hidden = !queued;
    box.classList.toggle("held", Boolean(queued?.held));
    if (!queued) return box.replaceChildren();
    const body = el("div", "queued-body");
    body.append(el("p", "queued-label", queued.held ? `Held · ${queued.held}` : "Queued"), el("p", "queued-text", queued.message));
    const actions = el("div", "queued-actions");
    const buttons = [...(queued.held ? [["Send now", () => sendNow(queued), "btn small primary"]] : []),
                     ["Edit", () => unqueue(queued, true), "btn small"], ["Cancel", () => unqueue(queued, false), "btn small"]];
    for (const [label, act, style] of buttons) {
      const button = el("button", style, label);
      button.type = "button";
      button.disabled = label === "Send now" && busy; // Another turn of the keeper's is running.
      button.addEventListener("click", act);
      actions.append(button);
    }
    box.replaceChildren(body, actions);
  }

  async function unqueue(queued, edit) {
    // Edit takes the message back into the message box, ahead of anything typed since.
    const from = state.selected;
    try {
      await api(`sessions/${encodeURIComponent(from)}/unqueue`, {});
      if (edit && state.selected === from) {
        const box = $("convo-message");
        box.value = [queued.message, box.value.trim()].filter(Boolean).join("\n\n");
        typed(from, box.value);
        if (Array.isArray(queued.memory) && queued.memory.length) {
          const merged = [];
          const seen = new Set();
          for (const item of [...queued.memory, ...state.memory]) {
            const key = `${item.location}:${item.chunk_id ?? ""}`;
            if (seen.has(key) || merged.length >= MEMORY_COUNT) continue;
            seen.add(key);
            merged.push(memoryItem(item));
          }
          state.memory = merged;
          renderMemoryChips();
        }
        box.focus();
      }
      if (state.selected === from) $("convo-send-error").hidden = true;
    } catch (failure) {
      if (state.selected !== from) return;
      $("convo-send-error").hidden = false;
      $("convo-send-error").textContent = failure.message;
    }
    await tick();
  }

  function sendNow(queued) {
    // A held message goes as itself: its own ID, model and effort, leaving the message box alone.
    if (state.sending) return;
    state.sending = { id: queued.send_id, message: queued.message, at: null, model: queued.model, effort: queued.effort, held: true };
    send();
  }

  async function send(event) {
    event?.preventDefault();
    if (!state.selected && freshShown()) return begin();
    const message = $("convo-message").value.trim();
    if (!state.sending && !message) return;
    // The same ID goes with every retry of this message, so Hearth starts it once however often it arrives.
    const effort = levelsFor(state.detail.provider, state.choice.model).length ? state.choice.effort : "";
    const attachments = state.attachments.map(({ name, data_base64 }) => ({ name, data_base64 }));
    const memory = state.memory.map(memoryItem);
    state.sending = state.sending || { id: requestId(), message, at: (state.drafts.get(state.selected) || {}).at || 0,
                                       model: state.choice.model, effort, queue: Boolean(running()), attachments, memory };
    composer();
    say(`${state.sending.queue ? "Queueing for" : "Sending to"} ${agent(state.detail.provider)}.`);
    const error = $("convo-send-error");
    const from = state.selected; // The reply may land after the keeper has moved to another conversation.
    const sent = state.sending;
    try {
      let session;
      const attachedPayload = {
        ...(sent.attachments?.length ? { attachments: sent.attachments } : {}),
        ...(sent.memory?.length ? { memory: sent.memory } : {}),
      };
      if (sent.queue) {
        try {
          ({ session } = await api(`sessions/${encodeURIComponent(from)}/queue`,
                                   { message: sent.message, send: sent.id, model: sent.model, effort: sent.effort, ...attachedPayload }));
        } catch (failure) {
          if (failure.status !== 409) throw failure;
          sent.queue = false; // The turn ended meanwhile, so it is sent now, under the same ID.
        }
      }
      if (!sent.queue) {
        ({ session } = await api(`sessions/${encodeURIComponent(from)}/send`, {
          message: sent.message, send: sent.id, draft_at: sent.held ? undefined : sent.at, model: sent.model, effort: sent.effort, ...attachedPayload }));
      }
      if (state.sending === sent) state.sending = null;
      if (state.selected === from) state.choiceFor = null; // Shows what Hearth saved, such as the default for an emptied model.
      if (!sent.held && (sent.queue || session.status !== "failed") && state.selected === from) {
        if (sent.attachments?.length) {
          state.attachments = [];
          renderAttachments();
        }
        if (sent.memory?.length) {
          const sentKeys = new Set(sent.memory.map((item) => `${item.location}:${item.chunk_id ?? ""}`));
          state.memory = state.memory.filter((item) => !sentKeys.has(`${item.location}:${item.chunk_id ?? ""}`));
          renderMemoryChips();
        }
      }
      // A turn that could not start keeps the text, and so does text typed after pressing Send, which is newer.
      // Only the sent conversation's own draft is cleared; the box on screen changes only if it still shows that draft.
      const draft = state.drafts.get(from);
      if (!sent.held && (sent.queue || session.status !== "failed") && draft && draft.at === sent.at) {
        // Hearth emptied the saved draft when the turn started; if it could not, or the message was queued, the page saves the
        // empty draft as a newer version, retried like any other save and asked about at quit, so the sent text never comes back.
        if (session.draft_cleared === true) Object.assign(draft, { text: "", saved: sent.at });
        else {
          Object.assign(draft, { text: "", at: version(), clearing: true });
          saveDraft(from);
        }
        if (state.selected === from && $("convo-message").value.trim() === sent.message) $("convo-message").value = "";
      }
      if (state.selected === from) error.hidden = true;
      await tick();
    } catch (failure) {
      const offline = failure instanceof TypeError; // The request may or may not have arrived: retry with the same ID.
      if (!offline && state.sending === sent) state.sending = null;
      if (state.selected !== from) return; // Its text stays in that conversation's draft; this box belongs to another.
      error.hidden = false;
      error.textContent = offline ? "Hearth did not answer. Your message is kept; Send retries it without sending it twice." : failure.message;
      composer();
    }
  }

  async function stop() {
    const turn = running();
    if (!turn) return;
    const button = $("convo-stop");
    const from = state.selected;
    button.disabled = true;
    button.textContent = "Stopping…";
    try {
      await api(`sessions/${encodeURIComponent(from)}/stop`, { run: turn.dir });
      await tick();
    } catch (failure) {
      if (state.selected !== from) return; // Shown only with the conversation it is about.
      $("convo-send-error").hidden = false;
      $("convo-send-error").textContent = failure.message;
    } finally {
      button.disabled = false;
      button.textContent = "Stop";
    }
  }

  async function archive(force = false) {
    const from = state.selected;
    if (!from || state.archiving) return;
    state.archiving = from;
    composer();
    try {
      await api(`sessions/${encodeURIComponent(from)}/archive`, { force });
      state.archiveConfirm = null;
      state.drafts.delete(from);
      if (state.selected === from) {
        const next = state.sessions.find((item) => item.id !== from);
        select(null);
        window.location.hash = next ? `#/sessions/${encodeURIComponent(next.id)}` : "#/sessions/new";
      }
      await tick();
    } catch (failure) {
      if (state.selected !== from) return;
      if (!force && failure.status === 409 && /uncommitted|untracked/i.test(failure.message)) {
        state.archiveConfirm = from;
        $("convo-archive-message").textContent = failure.message;
        $("convo-archive-confirm").hidden = false;
      } else {
        $("convo-send-error").hidden = false;
        $("convo-send-error").textContent = failure.message;
      }
    } finally {
      state.archiving = null;
      composer();
    }
  }

  function renderAttachments() {
    const list = $("convo-attachments");
    list.hidden = !state.attachments.length;
    list.replaceChildren(...state.attachments.map((item, index) => {
      const li = el("li", "attachment-chip");
      const remove = el("button", "", "×");
      remove.type = "button";
      remove.setAttribute("aria-label", `Remove ${item.name}`);
      remove.addEventListener("click", () => { state.attachments.splice(index, 1); renderAttachments(); });
      li.append(el("span", "", item.name), remove);
      return li;
    }));
  }

  async function addFiles(fileList) {
    const files = [...(fileList || [])];
    if (!files.length) return;
    const error = $("convo-send-error");
    if (state.attachments.length + files.length > ATTACHMENT_COUNT) {
      Object.assign(error, { hidden: false, textContent: `Attach up to ${ATTACHMENT_COUNT} files per message.` });
      return;
    }
    const existingBytes = state.attachments.reduce((sum, item) => sum + item.size, 0);
    const addedBytes = files.reduce((sum, file) => sum + file.size, 0);
    if (existingBytes + addedBytes > ATTACHMENT_BYTES) {
      Object.assign(error, { hidden: false, textContent: `Attachments must total at most ${ATTACHMENT_BYTES / (1024 * 1024)} MiB per message.` });
      return;
    }
    try {
      for (const file of files) {
        const data_base64 = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result || "").split(",", 2)[1] || "");
          reader.onerror = () => reject(new Error(`Hearth could not read ${file.name}.`));
          reader.readAsDataURL(file);
        });
        state.attachments.push({ name: file.name, data_base64, size: file.size });
      }
      error.hidden = true;
      renderAttachments();
    } catch (failure) {
      Object.assign(error, { hidden: false, textContent: failure.message });
    }
  }

  let memorySeq = 0;

  function memoryItem(item) {
    return {
      location: item.location,
      excerpt: item.excerpt,
      ...(item.section ? { section: item.section } : {}),
      ...(item.chunk_id != null ? { chunk_id: item.chunk_id } : {}),
    };
  }

  function closeMemoryMenu() {
    const menu = $("convo-memory-menu");
    try { menu?.hidePopover?.(); } catch { /* Already closed or unsupported. */ }
  }

  function renderMemoryChips() {
    const list = $("convo-memory-chips");
    if (!list) return;
    list.hidden = !state.memory.length;
    list.replaceChildren(...state.memory.map((item, index) => {
      const li = el("li", "attachment-chip memory-chip");
      const location = shown(item.location);
      li.title = item.section ? `${location} · ${shown(item.section)}` : location;
      const remove = el("button", "", "×");
      remove.type = "button";
      remove.setAttribute("aria-label", `Remove ${location}`);
      remove.addEventListener("click", () => { state.memory.splice(index, 1); renderMemoryChips(); });
      li.append(el("span", "", location), remove);
      return li;
    }));
  }

  function pickMemoryHit(hit) {
    const key = `${shown(hit.location)}:${hit.chunk_id ?? ""}`;
    if (state.memory.some((item) => `${shown(item.location)}:${item.chunk_id ?? ""}` === key)) {
      closeMemoryMenu();
      $("convo-message").focus();
      return;
    }
    const error = $("convo-send-error");
    if (state.memory.length >= MEMORY_COUNT) {
      Object.assign(error, { hidden: false, textContent: `Attach up to ${MEMORY_COUNT} notes per message.` });
      closeMemoryMenu();
      $("convo-message").focus();
      return;
    }
    state.memory.push(memoryItem(hit));
    if (!state.fresh?.problem) error.hidden = true;
    renderMemoryChips();
    closeMemoryMenu();
    $("convo-message").focus();
  }

  async function searchMemory(query) {
    const results = $("convo-memory-results");
    if (!results) return;
    const term = String(query || "").trim();
    if (!term) {
      memorySeq += 1;
      state.memoryHits = [];
      results.replaceChildren(el("li", "empty", "Type to search ~/Hearth notes."));
      return;
    }
    const seq = ++memorySeq;
    if (!results.querySelector(".memory-hit")) results.replaceChildren(el("li", "empty", "Searching…"));
    try {
      const data = await api("notes/search", { query: term, limit: 8 });
      if (seq !== memorySeq) return;
      const hits = Array.isArray(data?.hits) ? data.hits : [];
      state.memoryHits = hits;
      if (!hits.length) {
        results.replaceChildren(el("li", "empty", "No matching notes."));
        return;
      }
      results.replaceChildren(...hits.map((hit) => {
        const li = el("li");
        const button = el("button", "memory-hit");
        button.type = "button";
        const location = shown(hit?.location);
        const heading = hit?.section ? `${location} · ${shown(hit.section)}` : location;
        button.append(el("span", "memory-hit-head", heading));
        const excerpt = shown(hit?.excerpt).replace(/\s+/g, " ").trim();
        if (excerpt) {
          const snippet = excerpt.length > 140 ? `${excerpt.slice(0, 139)}…` : excerpt;
          button.append(el("small", "memory-hit-excerpt", snippet));
        }
        button.addEventListener("click", () => pickMemoryHit(hit));
        li.append(button);
        return li;
      }));
    } catch (failure) {
      if (seq !== memorySeq) return;
      state.memoryHits = [];
      results.replaceChildren(el("li", "empty", failure.message || "Hearth could not search notes."));
    }
  }

  async function saveTakeaway() {
    const from = state.selected;
    if (!from || state.takeawayBusy) return;
    state.takeawayBusy = true;
    composer();
    try {
      const { draft } = await api(`sessions/${encodeURIComponent(from)}/takeaway`, {});
      if (state.selected === from) $("convo-send-error").hidden = true;
      document.dispatchEvent(new CustomEvent("hearth:note-draft", { detail: draft }));
      if (state.selected === from) window.location.hash = "#/notes";
    } catch (failure) {
      if (state.selected !== from) return;
      $("convo-send-error").hidden = false;
      $("convo-send-error").textContent = failure.message;
    } finally {
      state.takeawayBusy = false;
      composer();
    }
  }

  // ---------- project settings: a drawer over projects.json ----------
  // Lists the projects with their folders; picking one fills the form below, New project empties it. Saving or removing refreshes
  // the listing at once, so the message box's project and agent choices follow without a reload. Removing never touches the folder.

  function renderProjects() {
    const row = (name, project) => {
      const button = el("button", `project-row${name ? "" : " new"}`);
      button.type = "button";
      if (name === state.editing) button.setAttribute("aria-current", "true");
      button.append(icon(name ? "folder" : "plus"), el("span", "", name || "New project"), ...(name ? [el("small", "", project.path)] : []));
      button.addEventListener("click", () => editProject(name));
      const li = el("li");
      li.append(button);
      return li;
    };
    $("project-rows").replaceChildren(...Object.entries(state.projects || {}).map(([name, project]) => row(name, project)), row(null));
  }

  function editProject(name) {
    state.editing = name;
    const project = (name && state.projects[name]) || {};
    Object.assign($("project-name"), { value: name || "", readOnly: Boolean(name) });
    $("project-path").value = project.path || "";
    $("project-check").value = project.check || "";
    for (const box of $("project-form").querySelectorAll("[name=providers]")) box.checked = (project.providers || []).includes(box.value);
    $("project-remove").hidden = !name;
    $("project-error").hidden = true;
    renderProjects();
    $(name ? "project-path" : "project-name").focus();
  }

  async function changeProjects(path, body, then) {
    try {
      state.projects = (await api(path, body)).projects;
      editProject(state.projects[then] ? then : null);
      tick();
    } catch (failure) {
      Object.assign($("project-error"), { hidden: false, textContent: failure.message });
    }
  }

  async function openProjects() {
    $("projects-drawer").showModal();
    try {
      state.projects = (await api("projects")).projects;
      // Opens on the project shown, else the first, else an empty form.
      const shownProject = state.detail?.project || (freshShown() ? state.fresh.project : null);
      editProject(state.projects[shownProject] ? shownProject : Object.keys(state.projects)[0] || null);
    } catch (failure) {
      Object.assign($("project-error"), { hidden: false, textContent: failure.message });
    }
  }

  $("projects-open").addEventListener("click", openProjects);
  $("projects-close").addEventListener("click", () => $("projects-drawer").close());
  $("project-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const name = $("project-name").value.trim();
    changeProjects("projects", { name, path: $("project-path").value, check: $("project-check").value,
      providers: [...$("project-form").querySelectorAll("[name=providers]:checked")].map((box) => box.value) }, name);
  });
  $("project-remove").addEventListener("click", () => changeProjects(`projects/${encodeURIComponent(state.editing)}/delete`, {}, null));

  // ---------- refresh ----------

  async function tick() {
    // The listing refreshes in every view, for the sidebar and the Inbox; a conversation is read only while it is shown.
    clearTimeout(state.timer);
    try {
      const listing = await api("sessions");
      state.sessions = listing.sessions;
      state.usage = listing.usage;
      document.dispatchEvent(new CustomEvent("hearth:sessions", { detail: listing }));
      if (state.visible) {
        const changed = JSON.stringify(listing.options) !== JSON.stringify(state.options);
        state.options = listing.options;
        renderList();
        renderUsage();
        if (changed && freshShown()) fillFresh(); // Never rebuilt under the keeper's pointer for nothing.
        if (changed) renderPick();
      }
      // Read from the address, not state.visible: the keeper may have just left, and the page hears of it only after this runs.
      const [view, id] = window.location.hash.replace(/^#\//, "").split("/");
      if (state.visible && !state.selected && !freshShown() && !id && (view === "sessions" || (view === "" && !$("convo-view").hidden))) {
        // Sessions alone opens the latest conversation, or a new one when there is none yet.
        window.location.replace(state.sessions.length ? `#/sessions/${encodeURIComponent(state.sessions[0].id)}` : "#/sessions/new");
      }
      if (state.visible && state.selected) {
        const id = state.selected;
        const { session } = await api(`sessions/${encodeURIComponent(id)}`);
        if (id === state.selected && state.visible) {
          state.detail = session;
          adoptDraft(session);
          renderDetail();
          for (const view of state.turns.values()) if (!view.done) await readTurn(view);
          restorePlace();
        }
      }
    } catch (failure) {
      $("convo-send-error").hidden = false;
      $("convo-send-error").textContent = failure.message;
    }
    state.timer = setTimeout(tick, state.visible && running() ? 700 : 4000);
  }

  function route() {
    const [, id] = window.location.hash.replace(/^#\//, "").split("/").map(decodeURIComponent);
    const was = state.visible;
    state.visible = !$("convo-view").hidden;
    if (state.visible) {
      if (!was && state.selected && (id || null) === state.selected) state.place = state.places.get(state.selected) || { bottom: true };
      if (id === "new") showFresh();
      else select(id || null);
      restorePlace();
    }
    tick();
  }

  $("convo-scroll").addEventListener("scroll", () => {
    // Kept as the keeper reads: a view hidden for Tasks or the Inbox has already lost its offset when the route changes.
    const scroller = $("convo-scroll");
    if (state.selected && state.visible && scroller.clientHeight && !state.place) {
      state.places.set(state.selected, { top: scroller.scrollTop, bottom: scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80 });
    }
  }, { passive: true });
  for (const [menu, trigger, build] of [["convo-pick-menu", "convo-pick", buildModels], ["convo-project-menu", "convo-project-pick", buildProjects],
                                        ["convo-access-menu", "convo-access-pick", buildAccess]]) {
    $(menu).addEventListener("keydown", menuKeys);
    // Built before it shows, so the rows are already under the pointer when it appears; nothing to offer yet, and it stays shut.
    $(menu).addEventListener("beforetoggle", (event) => {
      if (event.newState === "open" && build() === false) event.preventDefault();
    });
    $(menu).addEventListener("toggle", (event) => {
      $(trigger).setAttribute("aria-expanded", String(event.newState === "open"));
      if (event.newState === "open") ($(menu).querySelector('.pick-item[aria-checked="true"]') || $(menu).querySelector(".pick-item"))?.focus();
    });
  }
  $("convo-composer").addEventListener("submit", send);
  $("convo-stop").addEventListener("click", stop);
  $("convo-archive").addEventListener("click", () => archive(false));
  $("convo-archive-force").addEventListener("click", () => archive(true));
  $("convo-archive-cancel").addEventListener("click", () => { state.archiveConfirm = null; $("convo-archive-confirm").hidden = true; });
  $("convo-takeaway")?.addEventListener("click", saveTakeaway);
  const memoryMenu = $("convo-memory-menu");
  const memoryQuery = $("convo-memory-query");
  if (memoryMenu) {
    const closeMemory = (event) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      closeMemoryMenu();
      $("convo-memory")?.focus();
    };
    memoryMenu.addEventListener("keydown", closeMemory);
    memoryQuery?.addEventListener("keydown", closeMemory);
    memoryMenu.addEventListener("toggle", (event) => {
      const open = event.newState === "open";
      $("convo-memory")?.setAttribute("aria-expanded", String(open));
      if (!open) {
        clearTimeout(state.memoryTimer);
        return;
      }
      if (memoryQuery) {
        memoryQuery.focus();
        searchMemory(memoryQuery.value);
      }
    });
    memoryQuery?.addEventListener("input", () => {
      clearTimeout(state.memoryTimer);
      const value = memoryQuery.value;
      state.memoryTimer = setTimeout(() => searchMemory(value), 180);
    });
  }
  $("convo-attach").addEventListener("click", () => $("convo-file").click());
  $("convo-file").addEventListener("change", (event) => { addFiles(event.target.files); event.target.value = ""; });
  $("convo-composer").addEventListener("dragover", (event) => { event.preventDefault(); $("convo-composer").classList.add("dragover"); });
  $("convo-composer").addEventListener("dragleave", () => $("convo-composer").classList.remove("dragover"));
  $("convo-composer").addEventListener("drop", (event) => {
    event.preventDefault();
    $("convo-composer").classList.remove("dragover");
    addFiles(event.dataTransfer?.files);
  });
  $("convo-open").addEventListener("click", openFolder);
  $("convo-publish").addEventListener("click", publish);
  $("convo-changes-open").addEventListener("click", () => document.dispatchEvent(new CustomEvent("hearth:inspect", { detail: "changes" })));
  $("convo-message").addEventListener("input", () => {
    if (state.selected) typed(state.selected, $("convo-message").value);
    else if (freshShown()) state.fresh.text = $("convo-message").value;
    composer();
  });
  window.addEventListener("pagehide", flushDrafts);
  $("convo-message").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) $("convo-composer").requestSubmit();
  });
  $("convo-view").addEventListener("keydown", (event) => {
    // With a menu open, Escape closes the menu and leaves the reply running.
    if (event.key === "Escape" && running() && !document.querySelector(".pick-menu:popover-open")) {
      event.preventDefault();
      stop();
    }
  });
  document.addEventListener("hearth:view", () => setTimeout(route, 0));
  window.addEventListener("hashchange", route);
  route();
})();
