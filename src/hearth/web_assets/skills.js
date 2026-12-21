// The Skills view uses directory names as keys and renders skill text as text nodes.
(() => {
  const roots = { hearth: "Hearth", claude: "Claude", codex: "Codex", agents: "Agents", gemini: "Gemini" };
  const logos = { hearth: "flame", claude: "claude", codex: "codex", gemini: "antigravity" };
  const providers = ["claude", "codex", "gemini"];
  const apps = [
    ["all", "All", null],
    ["claude", "Claude", "claude"],
    ["codex", "Codex", "codex"],
    ["gemini", "Gemini", "antigravity"],
    ["hearth", "Hearth", "flame"],
  ];
  const filters = {
    all: ["All", () => true],
    hearth: ["In ~/Hearth", (skill) => skill.canonical.root === "hearth"],
    divergent: ["Divergent", (skill) => skill.divergent],
    local: ["Local only", (skill) => skill.instances.some(({ root, kind }) => root !== "hearth" && kind === "dir")],
  };

  function init() {
    const [view, filter, search, list, detail, pad, status] = [
      "view", "filter", "search", "list", "detail", "pad", "status",
    ].map((id) => document.getElementById(`skills-${id}`));
    const appsBox = document.getElementById("skills-apps");
    if (![view, filter, search, list, detail, pad, status].every(Boolean) || !window.Hearth) return;

    const { el, icon, api, rich } = window.Hearth;
    const card = el("div", "skills-card");
    detail.prepend(card);
    status.setAttribute("role", "status");
    let skills = [], selectedName = null, selectedRoot = null, selectedApp = "all", busy = false;
    let editorKey = null, editorRequest = 0;

    function say(message, error = false) {
      status.textContent = message;
      status.className = error ? "status error" : "status";
      status.hidden = !message;
    }

    function button(text, action, className = "btn") {
      const control = el("button", className, text);
      control.type = "button";
      control.addEventListener("click", action);
      return control;
    }

    function option(value, text) {
      const node = el("option", "", text);
      node.value = value;
      return node;
    }

    async function run(work, control, rethrow = false) {
      if (busy) return;
      busy = true;
      if (control) control.disabled = true;
      say("");
      try {
        return await work();
      } catch (error) {
        say(error.message, true);
        if (rethrow) throw error;
      } finally {
        if (control) control.disabled = false;
        busy = false;
      }
    }

    function keepChanges() {
      return !window.Hearth.padDirty?.() || window.confirm("Discard unsaved changes?");
    }

    function appLogo(root) {
      const symbol = logos[root];
      return symbol ? icon(symbol, `logo logo-${symbol}`) : null;
    }

    function drawApps() {
      if (!appsBox) return;
      appsBox.replaceChildren(...apps.map(([key, label, symbol]) => {
        const chip = el("button", `app-chip${selectedApp === key ? " active" : ""}`);
        chip.type = "button";
        chip.setAttribute("aria-pressed", String(selectedApp === key));
        if (symbol) chip.append(icon(symbol, `logo logo-${symbol}`));
        chip.append(el("span", "", label));
        chip.addEventListener("click", () => {
          selectedApp = key;
          drawApps();
          drawList();
        });
        return chip;
      }));
    }

    function drawList() {
      const term = search.value.trim().toLowerCase();
      const [, matches] = filters[filter.value];
      const rows = skills.filter((skill) => {
        const appOk = selectedApp === "all" || skill.instances.some((item) => item.root === selectedApp);
        return appOk && matches(skill) &&
          (skill.name.toLowerCase().includes(term) || (skill.description || "").toLowerCase().includes(term));
      }).map((skill) => {
        const row = el("li");
        const item = el("button", `skill-item${selectedName === skill.name ? " current" : ""}`);
        item.type = "button";
        if (selectedName === skill.name) item.setAttribute("aria-current", "true");
        item.addEventListener("click", () => {
          if (busy || selectedName === skill.name || !keepChanges()) return;
          selectedName = skill.name;
          selectedRoot = null;
          say("");
          drawList();
          list.querySelector('[aria-current="true"]')?.focus();
          drawDetail();
        });
        const top = el("span", "skill-row-head");
        const name = el("span", "skill-name", skill.name);
        const marks = el("span", "skill-marks");
        for (const root of ["hearth", ...providers]) {
          if (skill.instances.some((entry) => entry.root === root)) {
            const mark = appLogo(root);
            if (mark) {
              mark.title = roots[root];
              marks.append(mark);
            }
          }
        }
        if (skill.divergent) {
          const dot = el("span", "state-dot waiting");
          dot.title = "Divergent SKILL.md copies";
          marks.append(dot);
        }
        top.append(name, marks);
        item.append(top);
        if (skill.description) item.append(el("span", "meta", skill.description));
        row.append(item);
        return row;
      });
      list.replaceChildren(...(rows.length ? rows : [el("li", "empty", "No skills match.")]));
    }

    async function refresh() {
      ({ skills } = await api("skills"));
      drawList();
      drawDetail();
    }

    function providerIcons(skill) {
      const group = el("div", "skill-app-pills");
      for (const root of providers) {
        const instance = skill.instances.find((item) => item.root === root);
        const toggleable = Boolean(skill.canonical.root) && instance?.kind !== "dir";
        if (!instance && !toggleable) continue;
        const note = instance ? (root === "codex" ? "standalone CLI" : instance.hearth_active) : "off";
        if (toggleable) {
          const pill = el("button", `skill-pill${instance ? " on" : ""}`);
          pill.type = "button";
          pill.setAttribute("aria-pressed", String(Boolean(instance)));
          pill.setAttribute("aria-label", `${instance ? "Disable" : "Enable"} in ${roots[root]}`);
          pill.title = `${roots[root]} (${note}) — click to ${instance ? "disable" : "enable"}`;
          const mark = appLogo(root);
          if (mark) pill.append(mark);
          pill.addEventListener("click", (event) => run(async () => {
            await api("skills/toggle", { name: skill.name, target_root: root, enabled: !instance });
            await refresh();
          }, event.currentTarget));
          group.append(pill);
        } else {
          const badge = el("span", "skill-pill on static");
          badge.title = `${roots[root]} (${note} · local folder)`;
          const mark = appLogo(root);
          if (mark) badge.append(mark);
          group.append(badge);
        }
      }
      return group;
    }

    function removeButton(root, name) {
      const slot = el("div", "skill-remove-slot");
      const open = el("button", "btn small ghost danger");
      open.type = "button";
      open.append(icon("trash"), el("span", "", "Remove"));
      open.addEventListener("click", () => {
        if (!busy) confirm();
      });
      slot.append(open);

      function confirm(unlink = false, message = `Remove ${name} from ${roots[root]}?`) {
        const prompt = el("div", "preview");
        const controls = el("div", "actions");
        const cancel = button("Cancel", () => {
          if (busy) return;
          slot.replaceChildren(open);
          open.focus();
        });
        const remove = button(unlink ? "Unlink and remove" : "Confirm removal", (event) => run(async () => {
          try {
            await api("skills/delete", { root, name, unlink_dependents: unlink });
          } catch (error) {
            if (error.status !== 409 || unlink) throw error;
            confirm(true, error.message);
            return;
          }
          await refresh();
        }, event.currentTarget), "btn danger");
        controls.append(cancel, remove);
        prompt.append(el("p", "", message), controls);
        slot.replaceChildren(prompt);
        cancel.focus();
      }
      return slot;
    }

    function drawDetail() {
      card.replaceChildren();
      const skill = skills.find((item) => item.name === selectedName);
      if (!skill) {
        selectedName = selectedRoot = editorKey = null;
        editorRequest += 1;
        pad.replaceChildren();
        return;
      }
      const instance = skill.instances.find((item) => item.root === selectedRoot) ||
        skill.instances.find((item) => item.root === skill.canonical.root) || skill.instances[0];
      if (!instance) return;
      const { root, kind } = instance;
      const { name } = skill;
      selectedRoot = root;

      const heading = el("div", "skill-head-left");
      heading.append(el("h3", "group", name), providerIcons(skill));
      if (skill.divergent) heading.append(el("span", "badge waiting", "Divergent"));
      card.append(heading);

      const actions = el("div", "editor-actions skill-actions");
      if (skill.instances.length > 1) {
        const picker = el("select");
        picker.setAttribute("aria-label", "SKILL.md root");
        picker.append(...skill.instances.map((item) => option(item.root, roots[item.root])));
        picker.value = root;
        picker.addEventListener("change", () => {
          if (busy || !keepChanges()) {
            picker.value = root;
            return;
          }
          selectedRoot = picker.value;
          say("");
          drawDetail();
          card.querySelector("select")?.focus();
        });
        actions.append(picker);
      }
      const sep = () => {
        const node = el("span", "action-sep");
        node.setAttribute("aria-hidden", "true");
        return node;
      };
      if (kind === "dir" && ["claude", "codex", "agents"].includes(root) && skill.canonical.root !== "hearth") {
        actions.append(button("Promote to ~/Hearth/skills", (event) => run(async () => {
          await api("skills/promote", { from_root: root, name });
          selectedRoot = "hearth";
          await refresh();
        }, event.currentTarget), "btn small primary"), sep());
      }
      const openBtn = el("button", "btn small ghost");
      openBtn.type = "button";
      openBtn.append(icon("external"), el("span", "", "Open"));
      openBtn.addEventListener("click", (event) => run(async () => {
        await api("skills/open", { root, name });
      }, event.currentTarget));
      actions.append(openBtn, sep(), removeButton(root, name));
      card.append(actions);
      openEditor(name, instance);
    }

    async function openEditor(name, { root, sha256 }) {
      const key = JSON.stringify([name, root, sha256]);
      if (key === editorKey) return;
      editorKey = key;
      const request = ++editorRequest;
      pad.replaceChildren(el("p", "meta", "Loading SKILL.md…"));
      try {
        const { skill } = await api(`skills/${encodeURIComponent(root)}/${encodeURIComponent(name)}`);
        if (request !== editorRequest) return;
        pad.replaceChildren();
        let currentSha = skill.sha256 || sha256;
        const save = async (content) => {
          const saved = await api("skills/save", { root, name, content, ...(currentSha ? { expected_sha256: currentSha } : {}) });
          currentSha = saved.skill?.sha256 || currentSha;
          await refresh();
          say("SKILL.md saved.");
        };
        if (typeof window.Hearth.pad === "function") {
          window.Hearth.pad(pad, { content: skill.content, onSave: (content) => run(() => save(content), null, true) });
        } else {
          localEditor(skill.content, save);
        }
      } catch (error) {
        if (request !== editorRequest) return;
        editorKey = null;
        pad.replaceChildren();
        say(error.message, true);
      }
    }

    function localEditor(content, save) {
      const input = el("textarea", "filter");
      input.setAttribute("aria-label", "SKILL.md");
      input.rows = 14;
      input.cols = 60;
      input.value = content;
      input.hidden = true;
      const preview = el("div", "reply-text");
      preview.replaceChildren(...rich(content));
      const actions = el("div", "actions");
      const toggle = button("Edit", () => {
        if (busy) return;
        input.hidden = !input.hidden;
        preview.hidden = !input.hidden;
        toggle.textContent = input.hidden ? "Edit" : "Preview";
        if (input.hidden) preview.replaceChildren(...rich(input.value));
        else input.focus();
      });
      const submit = button("Save", (event) => run(async () => {
        input.readOnly = true;
        try {
          await save(input.value);
        } finally {
          input.readOnly = false;
        }
      }, event.currentTarget), "btn primary");
      submit.disabled = true;
      input.addEventListener("input", () => {
        submit.disabled = input.value === content;
      });
      actions.append(toggle, submit);
      pad.append(actions, preview, input);
    }

    drawApps();
    filter.replaceChildren(...Object.entries(filters).map(([value, [label]]) => option(value, label)));
    filter.addEventListener("change", drawList);
    search.addEventListener("input", drawList);
    document.addEventListener("hearth:view", (event) => {
      if (event.detail === "skills") run(refresh);
    });
    if (!view.hidden) run(refresh);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, { once: true });
  else init();
})();
