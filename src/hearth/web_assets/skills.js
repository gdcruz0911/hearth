// The Skills view uses directory names as keys and renders skill text as text nodes.
(() => {
  const roots = { hearth: "Hearth", claude: "Claude", codex: "Codex", agents: "Agents", gemini: "Gemini" };
  const providers = ["claude", "codex", "gemini"];
  const filters = {
    all: ["All", () => true],
    hearth: ["Hearth canonical", (skill) => skill.canonical.root === "hearth"],
    divergent: ["Divergent", (skill) => skill.divergent],
    local: ["Local dirs", (skill) => skill.instances.some(({ root, kind }) => root !== "hearth" && kind === "dir")],
  };

  function init() {
    const [view, filter, search, list, detail, pad, status] = [
      "view", "filter", "search", "list", "detail", "pad", "status",
    ].map((id) => document.getElementById(`skills-${id}`));
    if (![view, filter, search, list, detail, pad, status].every(Boolean) || !window.Hearth) return;

    const { el, api, rich } = window.Hearth;
    const card = el("div");
    detail.prepend(card);
    status.setAttribute("role", "status");
    let skills = [], selectedName = null, selectedRoot = null, busy = false;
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

    function drawList() {
      const term = search.value.trim().toLowerCase();
      const [, matches] = filters[filter.value];
      const rows = skills.filter((skill) => matches(skill) &&
        (skill.name.toLowerCase().includes(term) || (skill.description || "").toLowerCase().includes(term))
      ).map((skill) => {
        const row = el("li", "row");
        const open = button(skill.name, () => {
          if (busy || selectedName === skill.name || !keepChanges()) return;
          selectedName = skill.name;
          selectedRoot = null;
          say("");
          drawList();
          list.querySelector('[aria-current="true"]')?.focus();
          drawDetail();
        }, "btn link");
        open.setAttribute("aria-current", String(selectedName === skill.name));
        row.append(open);
        if (skill.description) row.append(el("p", "meta", skill.description));
        return row;
      });
      list.replaceChildren(...(rows.length ? rows : [el("li", "empty", "No skills match.")]));
    }

    async function refresh() {
      ({ skills } = await api("skills"));
      drawList();
      drawDetail();
    }

    function providerBadges(skill) {
      const rows = el("div");
      for (const root of providers) {
        const instance = skill.instances.find((item) => item.root === root);
        const line = el("div", "row-top");
        const label = instance && root !== "gemini" ? `${roots[root]} · ${instance.hearth_active}` : roots[root];
        line.append(el("span", `badge ${instance ? "done" : "cancelled"}`, label));
        if (skill.canonical.root && instance?.kind !== "dir") {
          const verb = instance ? "Disable" : "Enable";
          const toggle = button(verb, (event) => run(async () => {
            await api("skills/toggle", { name: skill.name, target_root: root, enabled: !instance });
            await refresh();
          }, event.currentTarget), "btn small");
          toggle.setAttribute("aria-label", `${verb} in ${roots[root]}`);
          line.append(toggle);
        }
        rows.append(line);
      }
      return rows;
    }

    function removeButton(root, name) {
      const slot = el("div");
      const open = button("Remove", () => {
        if (!busy) confirm();
      }, "btn danger");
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

      const heading = el("div", "row-top");
      heading.append(el("h3", "group", name));
      if (skill.divergent) heading.append(el("span", "badge waiting", "Divergent"));
      card.append(heading, providerBadges(skill));

      const actions = el("div", "actions");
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
      if (kind === "dir" && ["claude", "codex", "agents"].includes(root) && skill.canonical.root !== "hearth") {
        actions.append(button("Promote to ~/Hearth/skills", (event) => run(async () => {
          await api("skills/promote", { from_root: root, name });
          selectedRoot = "hearth";
          await refresh();
        }, event.currentTarget), "btn small"));
      }
      actions.append(button("Open", (event) => run(async () => {
        await api("skills/open", { root, name });
      }, event.currentTarget), "btn small"));
      actions.append(removeButton(root, name));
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
        const save = async (content) => {
          await api("skills/save", { root, name, content });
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
