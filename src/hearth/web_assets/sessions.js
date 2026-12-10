// The Sessions view (ADR-0041): direct conversations with one CLI, from api/sessions, with each turn's events read
// through the same transcript endpoint as tasks. Every value is written with textContent.
(() => {
  const { el, shown, badge, safeLink, api } = window.Hearth;
  const $ = (id) => document.getElementById(id);
  const AGENTS = { claude: "Claude Code", codex: "Codex" };
  const state = { visible: false, selected: null, options: null, sessions: [], detail: null, turns: new Map(), sending: null, timer: 0, said: "",
                  drafts: new Map(), saving: new Set(), seq: 0, places: new Map(), place: null, changesKey: "", formProject: null, askKey: "",
                  choice: { model: "", effort: "medium" } };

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
    const project = state.detail ? state.detail.project : null;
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

  // ---------- the new-conversation form ----------

  function showForm() {
    // As in Claude's and Codex's own apps, a new conversation starts where the keeper just was: the conversation they were
    // viewing, or else the latest one. Never a pick left from an earlier form, which sent two proof conversations astray.
    if ($("convo-form").hidden) {  // Only when the form opens: a second route to it while open keeps what it shows.
      const from = state.sessions.find((item) => item.id === state.selected);
      state.formProject = from ? from.project : null;
    }
    select(null);
    $("convo-pane").hidden = true;
    $("convo-form").hidden = false;
    fillForm();
    renderList();
    $("convo-project").focus();
  }

  function fillForm() {
    const options = state.options || { projects: {}, efforts: [] };
    const select = $("convo-project");
    const names = Object.keys(options.projects);
    const want = state.formProject || (state.sessions[0] || {}).project;
    select.replaceChildren(...names.map((name) => { const o = el("option", "", name); o.value = name; return o; }));
    if (names.includes(want)) select.value = want;
    $("convo-form-error").hidden = names.length > 0;
    if (!names.length) {
      $("convo-form-error").textContent = "No projects yet. Next: add one to ~/.hearth/projects.json, then reopen this form.";
    }
    $("convo-start").disabled = !names.length;
    fillAgents();
  }

  function fillAgents() {
    const options = state.options || { projects: {} };
    const project = options.projects[$("convo-project").value] || { providers: [], models: {} };
    const box = $("convo-agents");
    const was = (box.querySelector("input:checked") || {}).value;
    box.replaceChildren(...Object.keys(AGENTS).map((provider) => {
      const offered = project.providers.includes(provider);
      const label = el("label", `choice${offered ? "" : " off"}`);
      const input = el("input");
      Object.assign(input, { type: "radio", name: "convo-agent", value: provider, disabled: !offered });
      label.append(input, el("span", "", agent(provider)));
      if (!offered) label.append(el("span", "choice-note", "not allowed for this project"));
      return label;
    }));
    const pick = project.providers.includes(was) ? was : project.providers[0];
    if (pick) box.querySelector(`input[value="${pick}"]`).checked = true;
    $("convo-start").disabled = !pick;
    if (!pick && $("convo-project").value) {
      $("convo-form-error").hidden = false;
      $("convo-form-error").textContent = "This project allows neither Claude Code nor Codex. Next: add one to its providers in ~/.hearth/projects.json.";
    }
    fillModel();
  }

  function fillModel() {
    const options = state.options || { projects: {} };
    const project = options.projects[$("convo-project").value] || { models: {} };
    const provider = (document.querySelector("#convo-agents input:checked") || {}).value;
    $("convo-model").value = (provider && project.models[provider]) || "";
    $("convo-model").placeholder = provider ? "the CLI's default" : "";
    fillPick($("convo-models"), $("convo-effort"), provider, $("convo-model").value.trim(), $("convo-effort").value || "medium");
  }

  function fillPick(list, select, provider, model, keep) {
    // The CLI's models to pick from (any name can still be typed), and the effort levels the chosen model takes.
    const info = ((state.options || {}).agents || {})[provider] || {};
    const models = info.models || [];
    list.replaceChildren(...models.map((row) => { const o = el("option"); o.value = row.id; return o; }));
    const row = models.find((item) => item.id === model);
    const levels = (row && row.efforts && row.efforts.length ? row.efforts : info.efforts) || [keep];
    select.replaceChildren(...levels.map((level) => { const o = el("option", "", level); o.value = level; return o; }));
    select.value = levels.includes(keep) ? keep : levels.includes("medium") ? "medium" : levels[0];
  }

  // ---------- the model menu under the message box ----------
  // One menu of this conversation's CLI's models, each with the effort it would run at and a submenu of the efforts it takes.

  function logo(provider) {
    const mark = icon(provider);
    mark.classList.add("logo", `logo-${provider}`);
    return mark;
  }

  function levelsFor(model) {
    const info = ((state.options || {}).agents || {})[state.detail.provider] || {};
    const row = (info.models || []).find((item) => item.id === model);
    return (row && row.efforts && row.efforts.length ? row.efforts : info.efforts) || [state.choice.effort];
  }

  function effortFor(model) {
    // The effort a model would run at: the one chosen now when it takes it, else medium, else its first.
    const levels = levelsFor(model);
    return levels.includes(state.choice.effort) ? state.choice.effort : levels.includes("medium") ? "medium" : levels[0];
  }

  function modelName(model) {
    // Claude's aliases and full names read as words ("opus" as Opus, "claude-sonnet-5-5" as Sonnet 5.5); anything else as typed.
    if (!model) return "Default";
    const claude = state.detail.provider === "claude" && /^(?:claude-)?([a-z]+)(?:-(\d+)-(\d+))?$/.exec(model);
    return claude ? `${claude[1][0].toUpperCase()}${claude[1].slice(1)}${claude[2] ? ` ${claude[2]}.${claude[3]}` : ""}` : model;
  }
  const effortName = (effort) => ({ xhigh: "Extra high" })[effort] || effort[0].toUpperCase() + effort.slice(1);

  function choose(model, effort) {
    state.choice = { model, effort };
    $("convo-pick-menu").hidePopover();
    renderPick();
  }

  function renderPick() {
    // The trigger always shows the choice; the menu is built only when it opens, so a poll never rebuilds it under the pointer.
    if (!state.detail) return;
    const { model, effort } = state.choice;
    $("convo-pick").replaceChildren(logo(state.detail.provider), el("span", "", modelName(model)), el("span", "pick-effort", effortName(effort)), icon("chevron"));
    $("convo-pick").setAttribute("aria-label", `${agent(state.detail.provider)} ${modelName(model)}, ${effort} effort`);
  }

  function menuItem(className, checked, label, effort) {
    const item = el("button", className);
    Object.assign(item, { type: "button", tabIndex: -1 });
    item.setAttribute("role", "menuitemradio");
    item.setAttribute("aria-checked", String(checked));
    item.append(el("span", "pick-name", label));
    if (effort) item.append(el("span", "pick-effort", effort));
    return item;
  }

  function buildMenu() {
    const info = ((state.options || {}).agents || {})[state.detail.provider] || {};
    const models = (info.models || []).map((row) => row.id);
    for (const extra of [state.detail.model, state.choice.model]) if (extra && !models.includes(extra)) models.push(extra);
    // An empty model is the project's default, which a conversation with a model already shows as that model.
    if (!state.detail.model) models.push("");
    const rows = models.map((model) => {
      const li = el("li", "pick-row");
      li.setAttribute("role", "none");
      const current = model === state.choice.model;
      const runs = current ? state.choice.effort : effortFor(model);
      const item = menuItem("pick-item", current, modelName(model), effortName(runs));
      item.prepend(logo(state.detail.provider));
      item.append(icon(current ? "check" : "chevron"));
      item.setAttribute("aria-haspopup", "menu");
      item.addEventListener("click", () => choose(model, runs));
      // The pointer and the keyboard share one place, as in a native menu: pointing at a row focuses it and closes the
      // submenu the arrows opened on another row, so only one row is ever highlighted.
      li.addEventListener("pointerenter", () => {
        $("convo-pick-menu").querySelectorAll(".pick-row.open").forEach((open) => open !== li && open.classList.remove("open"));
        item.focus({ preventScroll: true });
      });
      const sub = el("ul", "pick-sub");
      sub.setAttribute("role", "menu");
      sub.setAttribute("aria-label", `${modelName(model)} effort`);
      sub.append(...levelsFor(model).map((level) => {
        const option = el("li");
        option.setAttribute("role", "none");
        const pick = menuItem("pick-level", current && level === state.choice.effort, effortName(level));
        if (level === runs) pick.dataset.runs = "";  // The arrows open the submenu here, on the effort the row shows.
        pick.addEventListener("click", () => choose(model, level));
        pick.addEventListener("pointerenter", () => pick.focus({ preventScroll: true }));
        option.append(pick);
        return option;
      }));
      li.append(item, sub);
      return li;
    });
    // Any name the CLI takes can still be typed, as before the menu: Hearth checks it when the message is sent.
    const other = el("li", "pick-other");
    other.setAttribute("role", "none");
    const input = el("input");
    Object.assign(input, { type: "text", placeholder: "Other model", autocomplete: "off", spellcheck: false });
    input.setAttribute("aria-label", "Other model");
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && input.value.trim()) {
        event.preventDefault();
        choose(input.value.trim(), effortFor(input.value.trim()));
      }
    });
    other.append(input);
    $("convo-pick-menu").replaceChildren(...rows, other);
  }

  function menuKeys(event) {
    // Arrows move through the models, right opens a model's efforts and left closes them, Enter picks.
    const menu = $("convo-pick-menu");
    const inSub = event.target.closest(".pick-sub");
    const row = event.target.closest(".pick-row");
    const items = inSub ? [...inSub.querySelectorAll(".pick-level")] : [...menu.querySelectorAll(":scope > .pick-row > .pick-item, .pick-other input")];
    const at = items.indexOf(event.target);
    const move = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (move && at >= 0) items[(at + move + items.length) % items.length].focus();
    else if (event.key === "ArrowRight" && row && !inSub) {
      row.classList.add("open");
      (row.querySelector(".pick-level[data-runs]") || row.querySelector(".pick-level")).focus();
    } else if ((event.key === "ArrowLeft" || event.key === "Escape") && inSub) {
      row.classList.remove("open");
      row.querySelector(".pick-item").focus();
    } else return;
    event.preventDefault();
    event.stopPropagation(); // Escape here closes a submenu only: never the menu, and never the running reply.
  }

  async function start(event) {
    event.preventDefault();
    const button = $("convo-start");
    const provider = (document.querySelector("#convo-agents input:checked") || {}).value;
    button.disabled = true;
    button.textContent = "Starting…";
    try {
      const { session } = await api("sessions", {
        project: $("convo-project").value, provider, mode: document.querySelector("input[name=convo-mode]:checked").value,
        model: $("convo-model").value.trim(), effort: $("convo-effort").value, request: requestId(),
      });
      window.location.hash = `#/sessions/${encodeURIComponent(session.id)}`;
      setTimeout(() => $("convo-message").focus(), 0);
    } catch (error) {
      $("convo-form-error").hidden = false;
      $("convo-form-error").textContent = error.message;
    } finally {
      button.disabled = false;
      button.textContent = "Start conversation";
    }
  }

  function requestId() {
    return (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`).replace(/[^A-Za-z0-9_-]/g, "");
  }

  // ---------- the conversation ----------

  function select(id) {
    if (id === state.selected) return;
    if (state.selected) {
      saveDraft(state.selected); // Saved on every switch, not only after the pause.
    } // The reading position is kept by the scroll listener: here the view may have just been unhidden, with its offset lost.
    state.selected = id;
    state.place = id ? state.places.get(id) || { bottom: true } : null;
    state.changesKey = "";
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
    $("convo-form").hidden = true;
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
    for (const id of state.drafts.keys()) saveDraft(id);
    await Promise.allSettled([...state.saving]);
    return [...state.drafts.values()].every((draft) => draft.at <= draft.saved);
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
    $("convo-usage").replaceChildren(...Object.keys(AGENTS).flatMap((provider) => {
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
      field("Effort", session.effort), field("May", session.mode === "full" ? "full access: any command, without asking" : session.mode === "edit" ? "edit, guarded: Claude asks before a command, Codex stays in its sandbox" : "read only"),
      field("Agent session kept", session.resumable ? "yes, the next message resumes it" : "not yet"), field("Work folder", session.worktree));
    $("convo-meta").lastElementChild.lastElementChild.classList.add("path");
    $("convo-mode").replaceChildren(icon("shield"), el("span", "", session.mode === "full" ? "Full access" : session.mode === "edit" ? "Guarded" : "Read only"));
    if (state.choiceFor !== session.id) {
      // Filled when a conversation opens and after a send, never on a poll: a choice being made is not overwritten.
      state.choiceFor = session.id;
      state.choice = { model: session.model || "", effort: session.effort };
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
      line.append(badge(turn.outcome), ...(took ? [el("span", "", took)] : []), el("span", "", `asked for ${turn.model || "the CLI's default"} · reported ${shown(turn.model_used)}`));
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
    $("convo-send").disabled = busy || !$("convo-message").value.trim();
    // While a turn runs, Send keeps one message to start after it.
    $("convo-send").setAttribute("aria-label", state.sending ? "Sending…" : !state.detail ? "Send"
      : `${turn ? "Queue for" : "Send to"} ${agent(state.detail.provider)}`);
    $("convo-send").title = $("convo-send").getAttribute("aria-label");
    $("convo-send").firstElementChild.firstElementChild.setAttribute("href", turn ? "#i-plus" : "#i-arrow");
    renderQueued();
    $("convo-stop").hidden = !turn;
    $("convo-publish").disabled = Boolean(turn) || Boolean(state.publishing);
    $("convo-publish").textContent = state.publishing ? "Pushing…" : state.detail?.pr ? "Commit and push" : "Commit and open PR";
    $("convo-message").placeholder = state.detail ? `Message ${agent(state.detail.provider)}` : "";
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
    const message = $("convo-message").value.trim();
    if (!state.sending && !message) return;
    // The same ID goes with every retry of this message, so Hearth starts it once however often it arrives.
    state.sending = state.sending || { id: requestId(), message, at: (state.drafts.get(state.selected) || {}).at || 0,
                                       model: state.choice.model, effort: state.choice.effort, queue: Boolean(running()) };
    composer();
    say(`${state.sending.queue ? "Queueing for" : "Sending to"} ${agent(state.detail.provider)}.`);
    const error = $("convo-send-error");
    const from = state.selected; // The reply may land after the keeper has moved to another conversation.
    const sent = state.sending;
    try {
      let session;
      if (sent.queue) {
        try {
          ({ session } = await api(`sessions/${encodeURIComponent(from)}/queue`,
                                   { message: sent.message, send: sent.id, model: sent.model, effort: sent.effort }));
        } catch (failure) {
          if (failure.status !== 409) throw failure;
          sent.queue = false; // The turn ended meanwhile, so it is sent now, under the same ID.
        }
      }
      if (!sent.queue) {
        ({ session } = await api(`sessions/${encodeURIComponent(from)}/send`, {
          message: sent.message, send: sent.id, draft_at: sent.held ? undefined : sent.at, model: sent.model, effort: sent.effort }));
      }
      if (state.sending === sent) state.sending = null;
      if (state.selected === from) state.choiceFor = null; // Shows what Hearth saved, such as the default for an emptied model.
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
        if (changed && !$("convo-form").hidden) fillForm(); // Never rebuilt under the keeper's pointer for nothing.
        if (changed) renderPick();
      }
      // Read from the address, not state.visible: the keeper may have just left, and the page hears of it only after this runs.
      const [view, id] = window.location.hash.replace(/^#\//, "").split("/");
      if (state.visible && !state.selected && $("convo-form").hidden && !id && (view === "sessions" || (view === "" && !$("convo-view").hidden))) {
        // Sessions alone opens the latest conversation, or the form when there is none yet.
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
      if (id === "new") showForm();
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
  $("convo-cancel").addEventListener("click", () => {
    $("convo-form").hidden = true;
    window.location.hash = "#/sessions";
  });
  $("convo-project").addEventListener("change", () => { state.formProject = $("convo-project").value; fillAgents(); });
  $("convo-agents").addEventListener("change", fillModel);
  $("convo-model").addEventListener("input", () => fillPick($("convo-models"), $("convo-effort"),
    (document.querySelector("#convo-agents input:checked") || {}).value, $("convo-model").value.trim(), $("convo-effort").value));
  $("convo-pick-menu").addEventListener("keydown", menuKeys);
  // Built before it shows, so the rows are already under the pointer when it appears.
  $("convo-pick-menu").addEventListener("beforetoggle", (event) => {
    if (event.newState !== "open") return;
    if (!state.detail) return event.preventDefault(); // No conversation has loaded yet, so there are no models to offer.
    buildMenu();
  });
  $("convo-pick-menu").addEventListener("toggle", (event) => {
    $("convo-pick").setAttribute("aria-expanded", String(event.newState === "open"));
    if (event.newState === "open") $("convo-pick-menu").querySelector('.pick-item[aria-checked="true"]')?.focus();
  });
  $("convo-form").addEventListener("submit", start);
  $("convo-composer").addEventListener("submit", send);
  $("convo-stop").addEventListener("click", stop);
  $("convo-open").addEventListener("click", openFolder);
  $("convo-publish").addEventListener("click", publish);
  $("convo-changes-open").addEventListener("click", () => document.dispatchEvent(new CustomEvent("hearth:inspect", { detail: "changes" })));
  $("convo-message").addEventListener("input", () => {
    if (state.selected) typed(state.selected, $("convo-message").value);
    composer();
  });
  window.addEventListener("pagehide", flushDrafts);
  $("convo-message").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) $("convo-composer").requestSubmit();
  });
  $("convo-view").addEventListener("keydown", (event) => {
    // With the model menu open, Escape closes the menu and leaves the reply running.
    if (event.key === "Escape" && running() && !$("convo-pick-menu").matches(":popover-open")) {
      event.preventDefault();
      stop();
    }
  });
  document.addEventListener("hearth:view", () => setTimeout(route, 0));
  window.addEventListener("hashchange", route);
  route();
})();
