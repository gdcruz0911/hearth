// The Knowledge tab's import, source inspection, and record previews.
// Reindex and removal ask for a preview before applying the change.
// Text is set with textContent only, so nothing a document says can become markup.
(() => {
  const H = () => window.Hearth;
  const els = {};

  const el = (...args) => H().el(...args);
  const post = (path) => H().api(path, {});

  function button(label, className, onClick) {
    const node = el("button", `btn ${className || ""}`, label);
    node.type = "button";
    node.addEventListener("click", onClick);
    return node;
  }

  function say(message, kind) {
    els.status.textContent = message;
    els.status.className = kind === "error" ? "status error" : "status";
    els.status.hidden = !message;
  }

  async function attempt(work, control) {
    if (control?.disabled) return;
    if (control) control.disabled = true;
    try { await work(); }
    catch (error) { say(error.message, "error"); }
    finally { if (control) control.disabled = false; }
  }

  function show(...parts) {
    els.panel.replaceChildren(...parts);
    els.panel.hidden = !parts.length;
    if (parts.length) els.panel.scrollIntoView({ block: "nearest" });
  }

  function importFile(event) {
    return attempt(async () => {
      say("Choose a file in the macOS dialog.");
      const result = await post("import");
      say(`Imported ${result.import.document.name}.`);
      await H().loadKnowledge();
      await openDocument(result.import.document.id);
    }, event.currentTarget);
  }

  function actions(applyLabel, keepLabel, apply, danger) {
    const row = el("div", "actions");
    row.append(button(applyLabel, danger ? "danger" : "primary", (event) => attempt(apply, event.currentTarget)),
      button(keepLabel, "", () => show()));
    return row;
  }

  function previewCard(title, preview, apply, danger) {
    const card = el("section", "preview");
    card.append(el("h3", "group", title), el("p", "meta", preview.message), actions("Apply this preview", "Keep collection unchanged", apply, danger));
    return card;
  }

  // ---------- one source ----------

  async function openDocument(id) {
    await attempt(async () => {
      const found = await H().api(`documents/${id}`);
      const parts = [el("h3", "group", found.document.name),
        el("p", "meta", `${found.document.page_count} pages · ${found.document.chunk_count} chunks · #${found.document.id}`)];
      const pages = el("ul", "plain");
      for (const page of found.pages) {
        const method = page.extraction_method === "ocr" ? ` · OCR${page.ocr_confidence == null ? "" : `, confidence ${page.ocr_confidence.toFixed(2)}`}; verify against the original` : "";
        pages.append(el("li", "", `Page ${page.page_number} · ${page.section || "no section"} · ${page.chunks.length} chunks${method}`));
      }
      parts.push(pages);
      parts.push(el("h3", "group", "Record actions"),
        recordAction(id, "reindex", "Preview reindex", "Reindex from the current source", false),
        recordAction(id, "remove", "Preview removal", "Remove this collection record", true));
      show(...parts);
    });
  }

  function recordAction(id, action, label, title, danger) {
    const slot = el("div", "record-action");
    slot.append(button(label, danger ? "danger" : "", (event) => attempt(async () => {
      const { preview } = await post(`documents/${id}/actions/${action}/preview`);
      slot.querySelector(".preview")?.remove();
      slot.append(previewCard(title, preview, async () => {
        const result = await post(`previews/${preview.id}/apply`);
        say(result.applied.message || "The local action was applied.");
        if (action === "remove") show();
        await H().loadKnowledge();
        if (action === "reindex") await openDocument(id);
      }, danger));
    }, event.currentTarget)));
    return slot;
  }

  document.addEventListener("DOMContentLoaded", () => {
    els.status = document.getElementById("kn-status");
    els.panel = document.getElementById("kn-panel");
    document.getElementById("kn-import").addEventListener("click", importFile);
    document.addEventListener("hearth:source", (event) => openDocument(event.detail));
  });
})();
