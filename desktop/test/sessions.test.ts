// ADR-0044: a draft typed in a conversation and quit at once is saved before the backend stops, and is back on reopening;
// text written while a reply runs is queued to start after it, or held when the reply is stopped.

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chmodSync, existsSync, mkdirSync, readFileSync, realpathSync, rmdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { openApp, pause, python, realBackend, repo, scratch, windowShowing, type Scratch } from "./helpers.ts";

function conversation(home: Scratch, request = "request-draft-01"): string {
  const project = join(home.dir, "project");
  const env = { PATH: "/usr/bin:/bin", HOME: join(home.dir, "home"), HEARTH_HOME: join(home.dir, "hearth"), PYTHONPATH: join(repo, "src"),
                GIT_AUTHOR_NAME: "Person", GIT_AUTHOR_EMAIL: "person@example.com", GIT_COMMITTER_NAME: "Person", GIT_COMMITTER_EMAIL: "person@example.com" };
  if (!existsSync(project)) {
    mkdirSync(project);
    const git = (...args: string[]) => execFileSync("git", ["-C", project, ...args], { env });
    git("init", "-q", "-b", "main");
    writeFileSync(join(project, "README.md"), "# Project\n");
    git("add", "README.md");
    git("commit", "-q", "-m", "init");
    mkdirSync(join(home.dir, "hearth"), { recursive: true });
    writeFileSync(join(home.dir, "hearth/projects.json"), JSON.stringify({ demo: { path: project, check: "true", providers: ["claude", "codex"] } }));
  }
  // Starting a conversation runs no agent, so none is needed here. Full access, the default, since these fakes do not answer
  // the approval handshake a guarded Claude turn starts with; the Python tests cover that.
  return execFileSync(python, ["-c", `from hearth.workbench import sessions; print(sessions.create('demo', 'claude', 'full', None, 'medium', '${request}')['id'])`],
                      { env }).toString().trim();
}

// The only Claude the app can find: it logs each launch, says it started, and replies after a few seconds.
function fakeClaude(home: Scratch): void {
  const bin = join(home.dir, "home/.local/bin");
  mkdirSync(bin, { recursive: true });
  writeFileSync(join(bin, "claude"), `#!/bin/sh
echo launch >> "$HOME/launches.log"
cat > /dev/null
echo '{"type": "system", "subtype": "init", "model": "fake", "session_id": "fake-1"}'
sleep 4
echo '{"type": "result", "result": "Done", "is_error": false, "session_id": "fake-1"}'
`);
  chmodSync(join(bin, "claude"), 0o755);
}

test("a draft typed just before quitting is saved, and is back in its conversation after reopening", async (t) => {
  const home = scratch();
  const id = conversation(home);
  const first = await openApp(t, home, realBackend(home.dir));
  const page = await windowShowing(first.app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  await page.locator("#convo-message").waitFor();
  await page.locator("#convo-message").fill("Unsent words for Claude");
  await page.locator("#convo-message").blur();
  const exited = new Promise((done) => first.app.process().once("exit", done));
  await first.app.evaluate(({ app }) => app.quit());  // At once: well inside the save's pause after typing.
  await exited;

  const saved = join(home.dir, "hearth/tasks", id, "draft.json");
  assert.ok(existsSync(saved), "the draft was saved before the backend stopped");
  assert.equal(JSON.parse(readFileSync(saved, "utf8")).text, "Unsent words for Claude");

  const second = await openApp(t, home, realBackend(home.dir));
  const reopened = await windowShowing(second.app, "Live ·");
  await reopened.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  await reopened.waitForFunction(() => (document.getElementById("convo-message") as HTMLTextAreaElement | null)?.value === "Unsent words for Claude");
});

test("a draft typed just before closing the window is saved, and is back when the Dock icon reopens it", async (t) => {
  const home = scratch();
  const id = conversation(home);
  const { app } = await openApp(t, home, realBackend(home.dir));
  const page = await windowShowing(app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  await page.locator("#convo-message").waitFor();
  await page.locator("#convo-message").fill("Typed, then the red button");
  await page.locator("#convo-message").blur();
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());  // At once, like the red button.
  for (let tries = 0; tries < 50 && (await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length)); tries++) await pause(100);

  const saved = join(home.dir, "hearth/tasks", id, "draft.json");
  assert.ok(existsSync(saved), "the draft was saved before the window closed");
  assert.equal(JSON.parse(readFileSync(saved, "utf8")).text, "Typed, then the red button");
  await app.evaluate(({ app }) => void app.emit("activate"));
  const reopened = await windowShowing(app, "Live ·");
  await reopened.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  await reopened.waitForFunction(() => (document.getElementById("convo-message") as HTMLTextAreaElement | null)?.value === "Typed, then the red button");
});

test("a draft typed just before reloading is saved, and is back after the reload", async (t) => {
  const home = scratch();
  const id = conversation(home);
  const { app } = await openApp(t, home, realBackend(home.dir));
  const page = await windowShowing(app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  await page.locator("#convo-message").waitFor();
  await page.locator("#convo-message").fill("Typed, then reloaded");
  await page.locator("#convo-message").blur();  // So keystrokes elsewhere on the Mac cannot land in it.
  await page.evaluate(() => void ((window as unknown as { before: boolean }).before = true));
  // What View > Reload (⌘R) does, from the app's own menu.
  await app.evaluate(({ Menu, BrowserWindow }) => {
    const reload = Menu.getApplicationMenu()?.items.find((item) => item.label === "View")?.submenu?.items[0];
    reload?.click(undefined, BrowserWindow.getAllWindows()[0], BrowserWindow.getAllWindows()[0].webContents);
  });
  await page.waitForFunction(() => !(window as unknown as { before?: boolean }).before, undefined, { timeout: 15_000 });  // A new page.
  await page.locator("#convo-message").waitFor();
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  await page.waitForFunction(() => (document.getElementById("convo-message") as HTMLTextAreaElement | null)?.value === "Typed, then reloaded",
                             undefined, { timeout: 15_000 });
  assert.equal(JSON.parse(readFileSync(join(home.dir, "hearth/tasks", id, "draft.json"), "utf8")).text, "Typed, then reloaded");
});

test("at full plan use a conversation warns at 90% and still sends", async (t) => {
  const home = scratch();
  const id = conversation(home);
  fakeClaude(home);
  const resets_at = Math.floor(Date.now() / 1000) + 3600;
  mkdirSync(join(home.dir, "hearth/usage"), { recursive: true });
  writeFileSync(join(home.dir, "hearth/usage/claude-limits.jsonl"),
                JSON.stringify({ rate_limits: { five_hour: { used_percentage: 100, resets_at }, seven_day: { used_percentage: 95, resets_at } } }) + "\n");
  const { app } = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
  const page = await windowShowing(app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);

  const warning = page.locator("#convo-usage-warning");
  await warning.waitFor({ state: "visible" });
  const windows = page.locator("#convo-usage .usage-window");
  assert.deepEqual(await windows.allTextContents(), ["5-hour 100%", "week 95%"]);  // Codex reported nothing, so its windows are left out.
  assert.equal(await page.locator("#convo-usage meter").count(), 2);  // A bar only for a number that exists.
  assert.equal(await page.locator("#convo-usage meter.reached").count(), 2);
  assert.equal(await warning.textContent(), "Claude Code has used 100% of its 5-hour limit and 95% of its weekly limit.");

  await page.locator("#convo-message").fill("Send anyway");
  await page.getByRole("button", { name: "Send to Claude Code" }).click();
  await page.locator("#convo-stop").waitFor({ state: "visible" });
  await page.locator("#convo-stop").waitFor({ state: "hidden", timeout: 20_000 });
  assert.equal(readFileSync(join(home.dir, "home/launches.log"), "utf8"), "launch\n");
  assert.equal(await page.locator("#convo-send-error").isHidden(), true);
});

test("plan use nobody reported is left out, never shown as 0%, and warns about nothing", async (t) => {
  const home = scratch();
  const id = conversation(home);
  const { app } = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
  const page = await windowShowing(app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  await page.waitForFunction(() => document.getElementById("convo-usage")?.textContent?.includes("Codex"));
  assert.deepEqual(await page.locator("#convo-usage .usage-window").allTextContents(), []);
  assert.equal(await page.locator("#convo-usage meter").count(), 0);
  assert.equal(await page.locator("#convo-usage-warning").isHidden(), true);
});

// Opens the conversation, sends a first message, and queues a second while its reply runs.
async function queueing(t: import("node:test").TestContext, home: Scratch, id: string) {
  const { app } = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
  const page = await windowShowing(app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  const box = page.locator("#convo-message");
  // Typed before the conversation opens, the text would be replaced by its saved draft, and Send would stay off.
  await page.getByRole("button", { name: "Send to Claude Code" }).waitFor();
  await box.fill("First message");
  await page.getByRole("button", { name: "Send to Claude Code" }).click();
  await page.locator("#convo-stop").waitFor({ state: "visible" });
  await box.fill("A second thought");
  await page.getByRole("button", { name: "Queue for Claude Code" }).click();
  await page.locator("#convo-queued").getByText("A second thought").waitFor();
  return { page, box };
}

// How many times the fake Claude has started, once that count is reached or after five seconds.
async function launches(home: Scratch, count: number): Promise<number> {
  const log = join(home.dir, "home/launches.log");
  const read = () => existsSync(log) ? readFileSync(log, "utf8").split("\n").filter(Boolean).length : 0;
  for (let tries = 0; tries < 50 && read() < count; tries++) await pause(100);
  return read();
}

test("a message written while a reply runs is queued, shown above the message box, and starts once the reply is done", async (t) => {
  const home = scratch();
  const id = conversation(home);
  fakeClaude(home);
  const { page, box } = await queueing(t, home, id);

  assert.equal(await box.inputValue(), "");
  assert.equal(await page.locator("#convo-queued .queued-label").textContent(), "Queued");
  assert.equal(await launches(home, 1), 1);
  await page.locator("#convo-queued").waitFor({ state: "hidden", timeout: 20_000 });
  assert.equal(await launches(home, 2), 2);
  await page.locator(".convo-turn .said-text", { hasText: "A second thought" }).waitFor();
});

test("a message queued behind a stopped reply is held, and Send now sends it", async (t) => {
  const home = scratch();
  const id = conversation(home);
  fakeClaude(home);
  const { page } = await queueing(t, home, id);

  await page.locator("#convo-stop").click();
  await page.locator("#convo-queued.held").waitFor();
  assert.equal(await page.locator("#convo-queued .queued-label").textContent(), "Held · You stopped the last turn.");
  assert.equal(await launches(home, 2), 1);  // Waits out the five seconds: a second launch would show by then.
  await page.getByRole("button", { name: "Send now" }).click();
  await page.locator("#convo-queued").waitFor({ state: "hidden" });
  assert.equal(await launches(home, 2), 2);
});

// The app's quit dialogs, answered in order, with each question kept for the test.
async function answering(app: import("playwright").ElectronApplication, responses: number[]): Promise<void> {
  await app.evaluate(({ dialog }, answers) => {
    const asked = ((globalThis as unknown as { asked?: string[] }).asked ??= []);
    dialog.showMessageBox = (async (options: Electron.MessageBoxOptions) =>
      (asked.push(options.message), { response: answers.shift() ?? 0, checkboxChecked: false })) as typeof dialog.showMessageBox;
  }, responses);
}

for (const [how, breakIt] of [
  ["a draft that fails to save", (home: Scratch, id: string) => chmodSync(join(home.dir, "hearth/tasks", id), 0o500)],
  ["a page that never answers", null],
] as const) {
  test(`quitting with ${how} asks first, keeps Hearth open by default, and quits only when told`, async (t) => {
    const home = scratch();
    const id = conversation(home);
    t.after(() => chmodSync(join(home.dir, "hearth/tasks", id), 0o755));  // So the scratch folder can be removed.
    const { app } = await openApp(t, home, realBackend(home.dir));
    const page = await windowShowing(app, "Live ·");
    await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
    await page.locator("#convo-message").waitFor();
    if (breakIt) breakIt(home, id);
    else await page.evaluate(() => { (window as unknown as { Hearth: { flushDrafts: () => Promise<boolean> } }).Hearth.flushDrafts = () => new Promise(() => {}); });
    await page.locator("#convo-message").fill("Words that must not vanish");
    await page.locator("#convo-message").blur();
    await answering(app, [0, 1]);  // Keep Hearth Open, then Quit Without Saving.

    await app.evaluate(({ app }) => app.quit());
    for (let tries = 0; tries < 80 && !(await app.evaluate(() => ((globalThis as unknown as { asked?: string[] }).asked ?? []).length)); tries++) await pause(100);
    const kept = { windows: await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length), text: await page.locator("#convo-message").inputValue() };
    const exited = new Promise((done) => app.process().once("exit", done));
    const asked = await app.evaluate(async ({ app }) => {
      app.quit();
      await new Promise((done) => setTimeout(done, 6000));  // Past the five-second wait, so a page that never answers is asked about too.
      return (globalThis as unknown as { asked: string[] }).asked;
    }).catch(() => null);  // The app may exit before this returns.
    await exited;

    assert.deepEqual(kept, { windows: 1, text: "Words that must not vanish" });
    if (asked) assert.deepEqual(asked, ["Hearth could not save every draft.", "Hearth could not save every draft."]);
    if (breakIt) assert.equal(existsSync(join(home.dir, "hearth/tasks", id, "draft.json")), false, "the draft was never saved");
  });
}

test("leaving Sessions while its first list is loading never pulls the keeper back", async (t) => {
  const home = scratch();  // No conversations, so Sessions alone would open the new-conversation form.
  const { app } = await openApp(t, home, realBackend(home.dir));
  const page = await windowShowing(app, "Live ·");
  // Before the page's own scripts: hold the list reply, so it can arrive after the address changes but before the
  // page hears of the change, as when the keeper picks another view the moment Hearth opens.
  await app.context().addInitScript(() => {
    const real = window.fetch.bind(window);
    const held = window as unknown as { release?: () => void };
    window.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      if (!String(input).endsWith("api/sessions")) return real(input, init);
      const answer = await real(input, init);
      const body = await answer.json();
      await new Promise<void>((done) => (held.release = done));
      return { ok: true, status: 200, json: async () => body } as Response;
    }) as typeof window.fetch;
  });
  await page.evaluate(() => history.replaceState(null, "", "/"));  // Opened as the app opens: no view in the address yet.
  await page.reload();
  await page.waitForFunction(() => Boolean((window as unknown as { release?: () => void }).release));
  await page.evaluate(() => {
    window.location.hash = "#/attention";
    (window as unknown as { release: () => void }).release();  // The reply lands before the hashchange event for the Inbox.
  });
  await new Promise((done) => setTimeout(done, 500));
  assert.equal(await page.evaluate(() => window.location.hash), "#/attention");
});

test("closing the window with a draft that fails to save asks first, and keeps the window by default", async (t) => {
  const home = scratch();
  const id = conversation(home);
  t.after(() => chmodSync(join(home.dir, "hearth/tasks", id), 0o755));
  const { app } = await openApp(t, home, realBackend(home.dir));
  const page = await windowShowing(app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  await page.locator("#convo-message").waitFor();
  chmodSync(join(home.dir, "hearth/tasks", id), 0o500);
  await page.locator("#convo-message").fill("Keep me");
  await page.locator("#convo-message").blur();
  await answering(app, [0, 1]);  // Keep Hearth Open, then Close Without Saving.

  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());
  for (let tries = 0; tries < 80 && !(await app.evaluate(() => ((globalThis as unknown as { asked?: string[] }).asked ?? []).length)); tries++) await pause(100);
  await pause(300);
  const kept = { windows: await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length), text: await page.locator("#convo-message").inputValue() };
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());
  for (let tries = 0; tries < 80 && (await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length)); tries++) await pause(100);

  assert.deepEqual(kept, { windows: 1, text: "Keep me" });
  assert.deepEqual(await app.evaluate(() => (globalThis as unknown as { asked: string[] }).asked), ["Hearth could not save every draft.", "Hearth could not save every draft."]);
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length), 0, "closed when told");
});

// A new conversation has no folder for its draft until its first message, so unsent text there is asked about, never lost silently.
test("closing the window with unsent text in a new conversation asks first, and keeps the window by default", async (t) => {
  const home = scratch();
  conversation(home);
  const { app } = await openApp(t, home, realBackend(home.dir));
  const page = await windowShowing(app, "Live ·");
  await page.evaluate(() => void (window.location.hash = "#/sessions/new"));
  await page.locator("#convo-project-pick").filter({ hasText: "demo" }).waitFor();
  await page.locator("#convo-message").fill("Not sent yet");
  await page.locator("#convo-message").blur();
  await answering(app, [0, 1]);  // Keep Hearth Open, then Close Without Saving.

  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());
  for (let tries = 0; tries < 80 && !(await app.evaluate(() => ((globalThis as unknown as { asked?: string[] }).asked ?? []).length)); tries++) await pause(100);
  await pause(300);
  const kept = { windows: await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length), text: await page.locator("#convo-message").inputValue() };
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());
  for (let tries = 0; tries < 80 && (await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length)); tries++) await pause(100);

  assert.deepEqual(kept, { windows: 1, text: "Not sent yet" });
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length), 0, "closed when told");
});

test("reloading with a draft that fails to save asks first, and keeps the page by default", async (t) => {
  const home = scratch();
  const id = conversation(home);
  t.after(() => chmodSync(join(home.dir, "hearth/tasks", id), 0o755));
  const { app } = await openApp(t, home, realBackend(home.dir));
  const page = await windowShowing(app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  await page.locator("#convo-message").waitFor();
  chmodSync(join(home.dir, "hearth/tasks", id), 0o500);
  await page.locator("#convo-message").fill("Keep me too");
  await page.locator("#convo-message").blur();
  await page.evaluate(() => void ((window as unknown as { before: boolean }).before = true));
  await answering(app, [0]);  // Keep Hearth Open.
  await app.evaluate(({ Menu, BrowserWindow }) => {
    const item = Menu.getApplicationMenu()?.items.find((entry) => entry.label === "View")?.submenu?.items[0];
    item?.click(undefined, BrowserWindow.getAllWindows()[0], BrowserWindow.getAllWindows()[0].webContents);
  });
  for (let tries = 0; tries < 80 && !(await app.evaluate(() => ((globalThis as unknown as { asked?: string[] }).asked ?? []).length)); tries++) await pause(100);
  await pause(500);

  assert.deepEqual(await app.evaluate(() => (globalThis as unknown as { asked: string[] }).asked), ["Hearth could not save every draft."]);
  assert.deepEqual(await page.evaluate(() => [(window as unknown as { before?: boolean }).before, (document.getElementById("convo-message") as HTMLTextAreaElement).value]),
                   [true, "Keep me too"]);  // The same page, text and all.
});

for (const other of ["Same words", "Other words"]) {
  test(`a reply to Send that arrives after switching clears only the sent conversation (other holds "${other}")`, async (t) => {
    const home = scratch();
    const sentFrom = conversation(home);
    const elsewhere = conversation(home, "request-draft-02");
    fakeClaude(home);
    const { app } = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
    const page = await windowShowing(app, "Live ·");
    // Hold each Send reply in the page until released, so it can land after the keeper has switched conversations.
    await app.context().addInitScript(() => {
      const real = window.fetch.bind(window);
      const held = window as unknown as { release?: () => void };
      window.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
        if (!String(input).endsWith("/send")) return real(input, init);
        const body = await (await real(input, init)).json();
        await new Promise<void>((done) => (held.release = done));
        return { ok: true, status: 200, json: async () => ((window as unknown as { handled: boolean }).handled = true, body) } as Response;
      }) as typeof window.fetch;
    });
    await page.reload();
    const open = async (id: string) => {
      await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
      await page.waitForFunction((session) => window.location.hash.endsWith(session), id);
      await page.locator("#convo-message").waitFor();
      await pause(400);  // Its saved draft, if any, has arrived.
    };
    const box = page.locator("#convo-message");

    await open(sentFrom);
    await box.fill("Same words");
    await box.blur();
    await page.getByRole("button", { name: "Send to Claude Code" }).click();
    await page.waitForFunction(() => Boolean((window as unknown as { release?: () => void }).release));  // Sent; the reply is held.
    await open(elsewhere);
    await box.fill(other);
    await box.blur();
    const otherDraft = join(home.dir, "hearth/tasks", elsewhere, "draft.json");
    for (let tries = 0; tries < 50 && !(existsSync(otherDraft) && JSON.parse(readFileSync(otherDraft, "utf8")).text === other); tries++) await pause(100);
    await page.evaluate(() => (window as unknown as { release: () => void }).release());
    await page.waitForFunction(() => (window as unknown as { handled?: boolean }).handled === true);  // The reply was read,
    await page.evaluate(() => new Promise((done) => setTimeout(done, 0)));  // and what follows it in the page has run.

    assert.equal(await box.inputValue(), other, "the other conversation's box is untouched");
    await open(sentFrom);
    assert.equal(await box.inputValue(), "", "the sent text does not come back");
    await open(elsewhere);
    assert.equal(await box.inputValue(), other);
  });
}

test("when Hearth cannot clear a sent draft, the page clears it, quit asks while it cannot, and reopening never brings it back", async (t) => {
  const home = scratch();
  const id = conversation(home);
  fakeClaude(home);
  const saved = join(home.dir, "hearth/tasks", id, "draft.json");
  const first = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
  const page = await windowShowing(first.app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  const box = page.locator("#convo-message");
  await box.waitFor();
  await box.fill("Sent once");
  await box.blur();
  for (let tries = 0; tries < 50 && !(existsSync(saved) && JSON.parse(readFileSync(saved, "utf8")).text === "Sent once"); tries++) await pause(100);
  const blocker = join(home.dir, "hearth/tasks", id, "draft.json.partial");
  mkdirSync(blocker);  // A folder where the draft is written: every draft write fails until it goes.
  await page.getByRole("button", { name: "Send to Claude Code" }).click();
  for (let tries = 0; tries < 50 && !existsSync(join(home.dir, "home/launches.log")); tries++) await pause(100);
  await page.waitForFunction(() => (document.getElementById("convo-message") as HTMLTextAreaElement).value === "");
  await page.waitForFunction(() => document.getElementById("convo-hint")?.textContent?.startsWith("Hearth could not remove the message you sent"));

  await answering(first.app, [0]);  // Keep Hearth Open.
  await first.app.evaluate(({ app }) => app.quit());
  for (let tries = 0; tries < 80 && !(await first.app.evaluate(() => ((globalThis as unknown as { asked?: string[] }).asked ?? []).length)); tries++) await pause(100);
  const askedWhileBlocked = await first.app.evaluate(() => (globalThis as unknown as { asked: string[] }).asked);
  rmdirSync(blocker);
  const exited = new Promise((done) => first.app.process().once("exit", done));
  await first.app.evaluate(({ app }) => app.quit());  // The clear is retried, succeeds, and nothing is asked.
  await exited;

  assert.deepEqual(askedWhileBlocked, ["Hearth could not save every draft."]);
  assert.equal(JSON.parse(readFileSync(saved, "utf8")).text, "");
  const second = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
  const reopened = await windowShowing(second.app, "Live ·");
  await reopened.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  await reopened.getByRole("button", { name: "Send to Claude Code" }).waitFor();  // Set with the conversation's details, its draft included.
  assert.equal(await reopened.locator("#convo-message").inputValue(), "");
});

test("what a stop left behind shows in its reply even when it is recorded after the reply finished", async (t) => {
  const home = scratch();
  const id = conversation(home, "request-left-01");
  fakeClaude(home);
  const { app } = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
  const page = await windowShowing(app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  await page.locator("#convo-message").fill("Run the check");
  await page.locator("#convo-message").blur();
  await page.getByRole("button", { name: "Send to Claude Code" }).click();
  await page.locator("#convo-stop").waitFor({ state: "visible" });
  await page.locator("#convo-stop").waitFor({ state: "hidden", timeout: 20_000 });

  const record = join(home.dir, "hearth/tasks", id, "task.json");
  const task = JSON.parse(readFileSync(record, "utf8"));
  Object.assign(task.runs.at(-1), { left_running: [4242], left_in_folder: [4343], cleanup_unchecked: true });
  writeFileSync(record, JSON.stringify(task));

  await page.waitForFunction(() => {
    const text = document.body.textContent ?? "";
    return text.includes("Hearth could not stop 1 process(es) this reply started: 4242")
      && text.includes("not stopped by Hearth: 4343") && text.includes("Hearth could not list processes");
  }, null, { timeout: 15_000 });
});

// Found in the v0.5.2 release: a stopped reply reopened later said "No output had arrived" though its message or command showed above.
for (const [what, event, shows] of [
  ["a message", { type: "item.completed", item: { type: "agent_message", text: "Looking now" } }, "Looking now"],
  ["only a command", { type: "item.started", item: { type: "command_execution", command: "ls -la" } }, "ls -la"],
] as const) {
  test(`a stopped reply that had shown ${what} still says so after reopening`, async (t) => {
    const home = scratch();
    conversation(home, `request-stopped-${what.length}`);
    const env = { PATH: "/usr/bin:/bin", HOME: join(home.dir, "home"), HEARTH_HOME: join(home.dir, "hearth"), PYTHONPATH: join(repo, "src") };
    const id = execFileSync(python, ["-c", `from hearth.workbench import sessions; print(sessions.create('demo', 'codex', 'edit', None, 'medium', 'request-stop-codex-${what.length}')['id'])`],
                            { env }).toString().trim();
    const bin = join(home.dir, "home/.local/bin");
    mkdirSync(bin, { recursive: true });
    writeFileSync(join(bin, "codex"), `#!/bin/sh
cat > /dev/null
echo '{"type": "thread.started", "thread_id": "thread-1"}'
echo '${JSON.stringify(event)}'
exec sleep 60
`);
    chmodSync(join(bin, "codex"), 0o755);
    const { app } = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
    const page = await windowShowing(app, "Live ·");
    await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
    // The app may have opened the Claude conversation first: text typed before the switch stays with that one's draft.
    await page.getByRole("button", { name: "Send to Codex" }).waitFor();
    await page.locator("#convo-message").fill("Look");
    await page.locator("#convo-message").blur();
    await page.getByRole("button", { name: "Send to Codex" }).click();
    await page.locator("#convo-log", { hasText: shows }).waitFor({ timeout: 20_000 });
    await page.locator("#convo-stop").click();
    await page.getByText("You stopped this reply.", { exact: false }).waitFor({ timeout: 20_000 });

    await page.reload();
    await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
    await page.locator("#convo-log", { hasText: shows }).waitFor({ timeout: 20_000 });
    await page.getByText("Hearth keeps what arrived above", { exact: false }).waitFor({ timeout: 10_000 });
    assert.doesNotMatch(await page.locator("#convo-log").textContent() ?? "", /No output had arrived/);
  });
}

// Found in the slice 2 proof: the old form kept the last project picked, or else the first in projects.json, so two conversations
// started in the wrong project. As in Claude's and Codex's own apps, a new conversation starts where the keeper just was.
test("a new conversation starts in the project of the conversation just viewed, or else the latest one", async (t) => {
  const home = scratch();
  const env = { PATH: "/usr/bin:/bin", HOME: join(home.dir, "home"), HEARTH_HOME: join(home.dir, "hearth"), PYTHONPATH: join(repo, "src"),
                GIT_AUTHOR_NAME: "Person", GIT_AUTHOR_EMAIL: "person@example.com", GIT_COMMITTER_NAME: "Person", GIT_COMMITTER_EMAIL: "person@example.com" };
  const projects: Record<string, unknown> = {};
  for (const name of ["alpha", "beta"]) {  // alpha is first in projects.json.
    const folder = join(home.dir, name);
    mkdirSync(folder);
    const git = (...args: string[]) => execFileSync("git", ["-C", folder, ...args], { env });
    git("init", "-q", "-b", "main");
    writeFileSync(join(folder, "README.md"), `# ${name}\n`);
    git("add", "README.md");
    git("commit", "-q", "-m", "init");
    projects[name] = { path: folder, check: "true", providers: ["claude", "codex"] };
  }
  mkdirSync(join(home.dir, "hearth"), { recursive: true });
  writeFileSync(join(home.dir, "hearth/projects.json"), JSON.stringify(projects));
  const create = (project: string, request: string) => execFileSync(python, ["-c",
    `from hearth.workbench import sessions; print(sessions.create('${project}', 'claude', 'edit', None, 'medium', '${request}')['id'])`], { env }).toString().trim();
  const alpha = create("alpha", "request-form-alpha");
  create("beta", "request-form-beta");  // The latest conversation.

  const { app } = await openApp(t, home, realBackend(home.dir));
  const page = await windowShowing(app, "Live ·");
  const formShows = async (project: string) => {
    const chip = page.locator("#convo-project-pick");
    await chip.waitFor({ state: "visible" });
    await chip.filter({ hasText: project }).waitFor({ timeout: 10_000 }).catch(() => undefined);
    assert.equal(await chip.textContent(), project);
  };
  const open = async (hash: string) => page.evaluate((to) => void (window.location.hash = to), hash);

  await open("#/sessions/new");  // Straight to a new conversation after opening Hearth.
  await formShows("beta");
  await open(`#/sessions/${alpha}`);
  await page.locator("#convo-message").waitFor();
  await open("#/sessions/new");
  await formShows("alpha");
  await page.locator("#convo-project-pick").click();  // Picked by hand, then left without sending.
  await page.getByRole("menuitemradio", { name: "beta" }).click();
  assert.equal(await page.locator("#convo-project-pick").textContent(), "beta");
  await open(`#/sessions/${alpha}`);
  await page.locator("#convo-message").waitFor();
  await open("#/sessions/new");
  await formShows("alpha");  // The conversation just viewed, not the earlier pick.
});

// ADR-0049: a subagent's own steps arrive between its start and its report, so each result goes to the call it answers, and the
// subagent's prompt settles nothing.
test("a subagent's report lands on its own step, which stays open until the report arrives", async (t) => {
  const home = scratch();
  const id = conversation(home, "request-agent-01");
  const fixture = join(repo, "tests/fixtures/public/providers/claude-print-2.1.283-subagent.jsonl");
  const bin = join(home.dir, "home/.local/bin");
  mkdirSync(bin, { recursive: true });
  writeFileSync(join(bin, "claude"), `#!/bin/sh
cat > /dev/null
head -n 4 '${fixture}'
sleep 4
tail -n +5 '${fixture}'
`);
  chmodSync(join(bin, "claude"), 0o755);
  const { app } = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
  const page = await windowShowing(app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  await page.locator("#convo-message").fill("Delegate it");
  await page.locator("#convo-message").blur();
  await page.getByRole("button", { name: "Send to Claude Code" }).click();

  const agent = page.locator("#convo-log li.reply-step > details", { has: page.locator("summary .step-tool", { hasText: /^Agent$/ }) });
  await agent.locator("pre.step-output").first().waitFor({ state: "attached", timeout: 20_000 });  // Folded away; the subagent's prompt, while it works.
  assert.doesNotMatch(await agent.getAttribute("class") ?? "", /done/);
  await agent.locator("pre.step-output", { hasText: "Subagent hand-back" }).waitFor({ state: "attached", timeout: 20_000 });
  assert.match(await agent.getAttribute("class") ?? "", /done/);
  const write = page.locator("#convo-log li.reply-step > details", { has: page.locator("summary .step-tool", { hasText: "subagent · Write" }) });
  assert.doesNotMatch(await write.textContent() ?? "", /Subagent hand-back/);
});

// ADR-0047: after a Codex turn that changed files, Hearth runs the project's check outside the sandbox; the page shows it running,
// stops it like a turn, and shows its result with the turn, and the commands note says what Codex was told.
test("the check Hearth runs after a Codex turn shows as running, with Stop, and then with its result", async (t) => {
  const home = scratch();
  conversation(home, "request-check-00");
  const env = { PATH: "/usr/bin:/bin", HOME: join(home.dir, "home"), HEARTH_HOME: join(home.dir, "hearth"), PYTHONPATH: join(repo, "src") };
  writeFileSync(join(home.dir, "hearth/projects.json"), JSON.stringify({ demo: { path: join(home.dir, "project"), check: "sleep 3; echo all-good",
    turn_check: "echo quick", providers: ["claude", "codex"] } }));
  const id = execFileSync(python, ["-c", "from hearth.workbench import sessions; print(sessions.create('demo', 'codex', 'edit', None, 'medium', 'request-check-01')['id'])"],
                          { env }).toString().trim();
  const bin = join(home.dir, "home/.local/bin");
  mkdirSync(bin, { recursive: true });
  writeFileSync(join(bin, "codex"), `#!/bin/sh
cat > /dev/null
echo changed > edited.txt
echo '{"type": "thread.started", "thread_id": "thread-1"}'
echo '{"type": "item.completed", "item": {"type": "agent_message", "text": "Changed it"}}'
echo '{"type": "turn.completed", "usage": {}}'
`);
  chmodSync(join(bin, "codex"), 0o755);
  const { app } = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
  const page = await windowShowing(app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  await page.getByRole("button", { name: "Send to Codex" }).waitFor();  // Typed before the switch, it would stay with the Claude one.
  await page.locator("#convo-message").fill("Change it");
  await page.locator("#convo-message").blur();
  await page.getByRole("button", { name: "Send to Codex" }).click();

  await page.getByText("Hearth is running", { exact: false }).waitFor({ timeout: 20_000 });
  assert.ok(await page.locator("#convo-stop").isVisible(), "Stop is offered while the check runs");
  await page.locator("#convo-log pre.step-output", { hasText: "all-good" }).waitFor({ timeout: 20_000 });
  const text = await page.locator("#convo-log").textContent();
  assert.match(text ?? "", /Hearth ran sleep 3; echo all-good · exit code 0/);
  assert.match(text ?? "", /Your next message to the agent starts with this result\./);
  assert.match(await page.locator("#convo-commands").textContent() ?? "", /Codex was told to run echo quick for its own checks\. After a turn that changes files, Hearth runs sleep 3; echo all-good outside the sandbox\./);
  await page.locator("#convo-stop").waitFor({ state: "hidden" });
});

test("the model menu picks a model and effort by keyboard, they go with the message, and Escape in it never stops a reply", async (t) => {
  const home = scratch();
  const id = conversation(home);
  fakeClaude(home);
  // This fake also writes what it was asked to run, so the chosen model and effort can be read back.
  const bin = join(home.dir, "home/.local/bin/claude");
  writeFileSync(bin, readFileSync(bin, "utf8").replace("echo launch >>", 'echo "launch $*" >>'));
  const { app } = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
  const page = await windowShowing(app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);

  const trigger = page.locator("#convo-pick");
  await trigger.filter({ hasText: "Medium" }).waitFor();
  await trigger.click();
  const menu = page.getByRole("menu", { name: "Model and effort" });
  await menu.waitFor();
  // Each Claude version by name, opened on the project's default, then More models with a field for any other name.
  const names = async () => menu.locator(".pick-item .pick-name").allTextContents();
  assert.deepEqual(await names(), ["Fable 5.2", "Opus 5.5", "Sonnet 5.5", "Haiku 5.5", "More models"]);
  assert.equal(await menu.locator('.pick-item[aria-checked="true"] .pick-name').textContent(), "Sonnet 5.5");
  await page.keyboard.press("ArrowDown");  // From Sonnet 5.5 to More models.
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowRight");  // Replaces the list, behind a way back.
  await menu.locator(".pick-back").waitFor();
  assert.equal(await menu.getByPlaceholder("Other model").isVisible(), true);
  await page.keyboard.press("ArrowLeft");  // Back to the current models, on the first.
  await menu.locator(".pick-back").waitFor({ state: "detached" });
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowRight");
  await page.getByRole("menu", { name: "Opus 5.5 effort" }).waitFor();
  await page.keyboard.press("Escape");  // Closes the efforts only: the menu stays open on Opus 5.5.
  await page.getByRole("menu", { name: "Opus 5.5 effort" }).waitFor({ state: "hidden" });
  assert.equal(await menu.isVisible(), true);
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowDown");  // From Medium, the effort in use, to High.
  await page.keyboard.press("Enter");
  await menu.waitFor({ state: "hidden" });
  assert.equal(await trigger.getAttribute("aria-label"), "Claude Code Opus 5.5, high effort");

  await page.locator("#convo-message").fill("Use the choice");
  await page.getByRole("button", { name: "Send to Claude Code" }).click();
  await page.locator("#convo-stop").waitFor({ state: "visible" });
  await trigger.click();
  await menu.waitFor();
  await page.keyboard.press("Escape");
  await menu.waitFor({ state: "hidden" });
  assert.equal(await page.locator("#convo-stop").isVisible(), true, "Escape closed the menu and left the reply running");
  await page.locator("#convo-stop").waitFor({ state: "hidden", timeout: 20_000 });
  const launch = readFileSync(join(home.dir, "home/launches.log"), "utf8");
  assert.match(launch, /--model claude-opus-5-5\b/);
  assert.match(launch, /--effort high\b/);
  assert.equal(await page.locator(".convo-turn .turn-meta .badge").first().textContent(), "done");
});

test("the model menu shows Codex's own names, its current models first, and only the efforts Codex lists for each", async (t) => {
  const home = scratch();
  conversation(home);
  const env = { PATH: "/usr/bin:/bin", HOME: join(home.dir, "home"), HEARTH_HOME: join(home.dir, "hearth"), PYTHONPATH: join(repo, "src") };
  const id = execFileSync(python, ["-c", "from hearth.workbench import sessions; print(sessions.create('demo', 'codex', 'full', 'gpt-fast', 'low', 'request-codex-01')['id'])"],
                          { env }).toString().trim();
  // The only Codex the app can find, and all it does is list three models: two current, out of order, and one legacy.
  const bin = join(home.dir, "home/.local/bin");
  mkdirSync(bin, { recursive: true });
  const level = (effort: string) => ({ effort });
  const catalog = { models: [
    { slug: "gpt-deep", display_name: "GPT Deep", priority: 2, description: "Model for complex work.", visibility: "list",
      default_reasoning_level: "high", supported_reasoning_levels: ["medium", "high", "ultra"].map(level) },
    { slug: "gpt-old", display_name: "GPT Old", priority: 3, description: "Legacy model for coding.", visibility: "list",
      supported_reasoning_levels: ["low", "medium"].map(level) },
    { slug: "gpt-fast", display_name: "GPT Fast", priority: 1, description: "Fast model.", visibility: "list",
      supported_reasoning_levels: ["low", "medium"].map(level) }] };
  writeFileSync(join(bin, "codex"), `#!/bin/sh\ncat <<'JSON'\n${JSON.stringify(catalog)}\nJSON\n`);
  chmodSync(join(bin, "codex"), 0o755);
  const { app } = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
  const page = await windowShowing(app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);

  await page.locator("#convo-pick").filter({ hasText: "GPT Fast" }).waitFor();
  await page.locator("#convo-pick").click();
  const menu = page.getByRole("menu", { name: "Model and effort" });
  assert.deepEqual(await menu.locator(".pick-item .pick-name").allTextContents(), ["GPT Fast", "GPT Deep", "More models"]);
  const efforts = async (model: string) => {
    // By keyboard: a pointer's hover never registers in a test window that is not in front.
    await menu.locator(".pick-item", { hasText: model }).focus();
    await page.keyboard.press("ArrowRight");
    const sub = page.getByRole("menu", { name: `${model} effort` });
    await sub.waitFor();
    const levels = await sub.locator(".pick-level").allTextContents();
    await page.keyboard.press("ArrowLeft");
    return levels;
  };
  assert.deepEqual(await efforts("GPT Fast"), ["Low", "Medium"]);
  assert.deepEqual(await efforts("GPT Deep"), ["Medium", "High", "Ultra"]);
  // Picked by its row, GPT Deep starts at the effort Codex gives it, not at the low chosen for GPT Fast.
  await menu.locator(".pick-item", { hasText: "GPT Deep" }).click();
  assert.equal(await page.locator("#convo-pick").getAttribute("aria-label"), "Codex GPT Deep, high effort");
  await page.locator("#convo-pick").click();
  await menu.locator("[data-drill]").click();
  await menu.locator(".pick-back").waitFor();
  assert.deepEqual(await menu.locator(".pick-item .pick-name").allTextContents(), ["More models", "GPT Old"]);
});

test("a new conversation is the message box: its choices sit on it, and the first message creates and sends it", async (t) => {
  const home = scratch();
  conversation(home);  // Makes the project, which allows both agents, and one earlier conversation in it.
  fakeClaude(home);
  const bin = join(home.dir, "home/.local/bin/claude");
  writeFileSync(bin, readFileSync(bin, "utf8").replace("echo launch >>", 'echo "launch $*" >>'));
  const { app } = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
  const page = await windowShowing(app, "Live ·");
  await page.evaluate(() => void (window.location.hash = "#/sessions/new"));

  await page.locator("#convo-project-pick").filter({ hasText: "demo" }).waitFor();
  assert.equal(await page.locator("#convo-mode").isHidden(), true);
  await page.locator("#convo-access-pick").click();
  await page.getByRole("menuitemradio", { name: /Read only/ }).click();
  assert.equal(await page.locator("#convo-access-pick").textContent(), "Reads only");

  await page.locator("#convo-pick").click();
  const menu = page.getByRole("menu", { name: "Model and effort" });
  // A new conversation's menu opens on the agents the project allows, each naming its current pick; one replaces the list.
  assert.deepEqual(await menu.locator(".pick-item .pick-name").allTextContents(), ["Claude", "GPT"]);
  await menu.getByRole("menuitem", { name: /Claude/ }).click();
  await menu.locator(".pick-back").waitFor();
  await menu.getByRole("menuitemradio", { name: /Haiku/ }).click();
  assert.equal(await page.locator("#convo-pick").getAttribute("aria-label"), "Claude Code Haiku 5.5, medium effort");

  const before = (await page.evaluate(() => window.location.hash));
  await page.locator("#convo-message").fill("Read the README");
  await page.getByRole("button", { name: "Send to Claude Code" }).click();
  await page.waitForFunction((was) => window.location.hash !== was, before);
  await page.locator(".convo-turn .said-text", { hasText: "Read the README" }).waitFor();
  await page.locator("#convo-stop").waitFor({ state: "hidden", timeout: 20_000 });
  assert.equal(await page.locator("#convo-mode").textContent(), "Reads only");  // Fixed now, and a label again.
  assert.equal(await page.locator("#convo-access-pick").isHidden(), true);
  assert.match(readFileSync(join(home.dir, "home/launches.log"), "utf8"), /--model claude-haiku-5-5\b/);
  assert.equal(await page.locator("#convo-message").inputValue(), "");
  const records = JSON.parse(execFileSync(python, ["-c", "import json; from hearth.workbench import sessions; print(json.dumps(sessions.listing()['sessions']))"],
    { env: { PATH: "/usr/bin:/bin", HOME: join(home.dir, "home"), HEARTH_HOME: join(home.dir, "hearth"), PYTHONPATH: join(repo, "src") } }).toString());
  assert.equal(records.length, 2, "one conversation made, however many requests it took");
  assert.deepEqual([records[0].mode, records[0].model, records[0].turn_count], ["read", "claude-haiku-5-5", 1]);
});

// ADR-0052: a Gemini conversation, started from the message box, streams its reply, stops, and resumes agy's conversation.
test("a Gemini conversation streams its reply, can be stopped, and the next message resumes it", async (t) => {
  const home = scratch();
  conversation(home);
  const projects = join(home.dir, "hearth/projects.json");
  const listed = JSON.parse(readFileSync(projects, "utf8"));
  listed.demo.providers = ["claude", "antigravity"];
  writeFileSync(projects, JSON.stringify(listed));
  // The only agy the app can find: it lists two efforts of one model, and answers as agy 1.5.28 does. Its second turn hangs.
  const bin = join(home.dir, "home/.local/bin");
  mkdirSync(bin, { recursive: true });
  const step = (state: string, text: string) => JSON.stringify({ event: "step_update", step_update: { conversation_id: "agy-1", step_index: 1, state,
    step_type: "agent_response", text_delta: text } });
  writeFileSync(join(bin, "agy"), `#!/bin/sh
if [ "$1" = models ]; then printf 'gemini-4-neon-medium\\tGemini 4 Neon (Medium)\\ngemini-4-neon-high\\tGemini 4 Neon (High)\\n'; exit 0; fi
echo "launch $*" >> "$HOME/launches.log"
cat > /dev/null
echo '{"event": "init", "conversation_id": "agy-1"}'
echo '${step("ACTIVE", "Hello **there**")}'
[ "$(wc -l < "$HOME/launches.log")" -eq 2 ] && exec sleep 60
sleep 3
echo '${step("DONE", " from Gemini\\n")}'
echo '{"event": "result", "result": {"conversation_id": "agy-1", "status": "SUCCESS", "response": "Hello **there** from Gemini\\n"}}'
`);
  chmodSync(join(bin, "agy"), 0o755);
  const { app } = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
  const page = await windowShowing(app, "Live ·");
  await page.evaluate(() => void (window.location.hash = "#/sessions/new"));

  await page.locator("#convo-project-pick").filter({ hasText: "demo" }).waitFor();
  await page.locator("#convo-access-pick").click();
  await page.getByRole("menuitemradio", { name: /Guarded/ }).click();
  await page.locator("#convo-pick").click();
  const menu = page.getByRole("menu", { name: "Model and effort" });
  assert.deepEqual(await menu.locator(".pick-item .pick-name").allTextContents(), ["Claude", "Gemini"]);
  assert.equal(await menu.getByRole("menuitem", { name: /Gemini/ }).locator(".logo-antigravity").count(), 1);
  await menu.getByRole("menuitem", { name: /Gemini/ }).click();
  await menu.locator(".pick-back").waitFor();
  // agy lists each effort as its own model; the menu shows the model once, named as agy names it.
  assert.deepEqual(await menu.locator(".pick-item:not([data-back]):not([data-drill]) > .pick-name").allTextContents(), ["Gemini 4 Neon"]);
  await menu.getByRole("menuitemradio", { name: /Gemini 4 Neon/ }).click();
  assert.equal(await page.locator("#convo-pick").getAttribute("aria-label"), "Gemini Gemini 4 Neon, medium effort");

  await page.locator("#convo-message").fill("Say hello");
  await page.getByRole("button", { name: "Send to Gemini" }).click();
  // The first piece shows while the reply runs, and the whole reply is rendered once agy says the step is done.
  await page.locator("#convo-log .reply-text.draft", { hasText: "Hello **there**" }).waitFor({ timeout: 20_000 });
  await page.locator("#convo-log .reply-text.md strong", { hasText: "there" }).waitFor({ timeout: 20_000 });
  await page.locator("#convo-stop").waitFor({ state: "hidden", timeout: 20_000 });
  assert.equal(await page.locator("#convo-log .reply-text.draft").count(), 0);
  await page.locator(".convo-turn .turn-meta", { hasText: "asked for gemini-4-neon · the CLI named no model" }).waitFor();  // agy names none.

  await page.locator("#convo-message").fill("Wait");
  await page.getByRole("button", { name: "Send to Gemini" }).click();
  await page.locator("#convo-log .reply-text.draft", { hasText: "Hello **there**" }).waitFor({ timeout: 20_000 });
  await page.locator("#convo-stop").click();
  await page.getByText("You stopped this reply.", { exact: false }).waitFor({ timeout: 20_000 });

  await page.locator("#convo-message").fill("Again");
  await page.getByRole("button", { name: "Send to Gemini" }).click();
  await page.locator("#convo-log .reply-text.md strong").nth(1).waitFor({ timeout: 20_000 });
  await page.locator("#convo-stop").waitFor({ state: "hidden", timeout: 20_000 });
  const launches = readFileSync(join(home.dir, "home/launches.log"), "utf8").trim().split("\n");
  assert.equal(launches.length, 3);
  assert.match(launches[0], /--model gemini-4-neon --effort medium .*--mode accept-edits/);
  assert.doesNotMatch(launches[0], /--conversation/);
  assert.match(launches[1], /^launch --conversation agy-1 /);
  assert.match(launches[2], /^launch --conversation agy-1 /);
});

test("the Project settings drawer adds, edits, and removes a project, and the message box and its access labels follow", async (t) => {
  const home = scratch();
  const id = conversation(home);  // demo allows Claude and Codex, with one full-access Claude conversation.
  const notes = join(home.dir, "notes");  // A plain folder, not a Git repository.
  mkdirSync(notes);
  const saved = () => JSON.parse(readFileSync(join(home.dir, "hearth/projects.json"), "utf8"));
  const { app } = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
  const page = await windowShowing(app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  await page.locator("#convo-mode").filter({ hasText: "Full access" }).waitFor();
  assert.equal(await page.locator("#convo-capability").textContent(), "Full access");

  const drawer = page.getByRole("dialog", { name: "Projects" });
  const rows = drawer.locator(".project-row > span");
  await page.getByRole("button", { name: "Project settings" }).click();
  await drawer.locator('.project-row[aria-current="true"]', { hasText: "demo" }).waitFor();  // Opens on the project shown.
  assert.deepEqual(await rows.allTextContents(), ["demo", "New project"]);
  assert.equal(await page.locator("#project-name").getAttribute("readonly"), "");

  // Added: a non-Git folder that allows Codex, chosen at once in a new conversation's message box.
  await drawer.locator(".project-row.new").click();
  await page.locator("#project-name").fill("notes");
  await page.locator("#project-path").fill(notes);
  await drawer.getByRole("button", { name: "Save" }).click();
  await drawer.getByRole("alert").filter({ hasText: "at least one agent" }).waitFor();
  await drawer.getByLabel("Codex").check();
  await drawer.getByRole("button", { name: "Save" }).click();
  await drawer.locator('.project-row[aria-current="true"]', { hasText: "notes" }).waitFor();
  assert.deepEqual(await rows.allTextContents(), ["demo", "notes", "New project"]);
  assert.deepEqual(saved().notes, { path: realpathSync(notes), providers: ["codex"] });  // Saved resolved.
  await drawer.getByRole("button", { name: "Close" }).click();

  await page.evaluate(() => void (window.location.hash = "#/sessions/new"));
  await page.locator("#convo-project-pick").filter({ hasText: "demo" }).waitFor();
  await page.locator("#convo-project-pick").click();
  await page.getByRole("menuitemradio", { name: "notes" }).click();
  await page.locator("#convo-access-pick").click();
  await page.getByRole("menuitemradio", { name: /Guarded/ }).click();
  assert.equal(await page.locator("#convo-access-pick").textContent(), "Sandbox; Hearth checks");
  assert.equal(await page.locator("#convo-capability").textContent(), "Sandbox; Hearth checks");

  // Edited: Gemini instead of Codex, and the guarded label follows the agent without a reload.
  await page.getByRole("button", { name: "Project settings" }).click();
  await drawer.locator('.project-row[aria-current="true"]', { hasText: "notes" }).waitFor();
  await drawer.getByLabel("Codex").uncheck();
  await drawer.getByLabel("Gemini").check();
  await page.locator("#project-check").fill("make check");
  await drawer.getByRole("button", { name: "Save" }).click();
  await drawer.getByRole("button", { name: "Close" }).click();
  await page.locator("#convo-access-pick").filter({ hasText: "Edits files; Hearth checks" }).waitFor();
  assert.deepEqual(saved().notes, { path: realpathSync(notes), providers: ["antigravity"], check: "make check" });
  await page.locator("#convo-project-pick").click();
  await page.getByRole("menuitemradio", { name: "demo" }).click();
  assert.equal(await page.locator("#convo-access-pick").textContent(), "Asks before commands");

  // Removed: gone from the drawer, the file, and the message box's projects; its folder stays.
  await page.getByRole("button", { name: "Project settings" }).click();
  await drawer.locator(".project-row", { hasText: "notes" }).click();
  await drawer.getByRole("button", { name: "Remove" }).click();
  await drawer.locator('.project-row.new[aria-current="true"]').waitFor();
  assert.deepEqual(await rows.allTextContents(), ["demo", "New project"]);
  assert.deepEqual(Object.keys(saved()), ["demo"]);
  assert.ok(existsSync(notes), "removing a project leaves its folder");
  await drawer.getByRole("button", { name: "Close" }).click();
  await page.locator("#convo-project-pick").click();
  await page.getByRole("menuitemradio", { name: "demo" }).waitFor();
  assert.equal(await page.getByRole("menuitemradio", { name: "notes" }).count(), 0);
});

test("a model that takes no effort shows no effort, in the message box or its menu", async (t) => {
  const home = scratch();
  conversation(home);
  // The only Codex the app can find lists one model with efforts and one without any.
  const bin = join(home.dir, "home/.local/bin");
  mkdirSync(bin, { recursive: true });
  const catalog = { models: [
    { slug: "gpt-fast", display_name: "GPT Fast", priority: 1, visibility: "list", supported_reasoning_levels: [{ effort: "low" }, { effort: "medium" }] },
    { slug: "gpt-plain", display_name: "GPT Plain", priority: 2, visibility: "list", supported_reasoning_levels: [] }] };
  writeFileSync(join(bin, "codex"), `#!/bin/sh\ncat <<'JSON'\n${JSON.stringify(catalog)}\nJSON\n`);
  chmodSync(join(bin, "codex"), 0o755);
  const { app } = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
  const page = await windowShowing(app, "Live ·");
  await page.evaluate(() => void (window.location.hash = "#/sessions/new"));

  await page.locator("#convo-project-pick").filter({ hasText: "demo" }).waitFor();
  await page.locator("#convo-pick").click();
  const menu = page.getByRole("menu", { name: "Model and effort" });
  await menu.getByRole("menuitem", { name: /GPT/ }).click();
  const plain = menu.locator(".pick-item", { hasText: "GPT Plain" });
  await plain.waitFor();
  assert.equal(await plain.getAttribute("aria-haspopup"), null);
  assert.equal(await menu.locator(".pick-row", { hasText: "GPT Plain" }).locator(".pick-sub").count(), 0);
  await plain.focus();
  await page.keyboard.press("ArrowRight");  // Opens nothing: there are no efforts to show.
  assert.equal(await page.getByRole("menu", { name: "GPT Plain effort" }).count(), 0);
  await plain.click();
  assert.equal(await page.locator("#convo-pick").getAttribute("aria-label"), "Codex GPT Plain");
  assert.equal(await page.locator("#convo-pick .pick-effort").count(), 0);
});

test("attaching a file sends it with the message, and archiving removes the worktree after confirming uncommitted changes", async (t) => {
  const home = scratch();
  const id = conversation(home);
  fakeClaude(home);
  const note = join(home.dir, "slide.txt");
  writeFileSync(note, "lecture notes\n");
  const { app } = await openApp(t, home, realBackend(home.dir), { env: { PATH: "/usr/bin:/bin" } });
  const page = await windowShowing(app, "Live ·");
  await page.evaluate((session) => void (window.location.hash = `#/sessions/${session}`), id);
  await page.locator("#convo-mode").filter({ hasText: "Full access" }).waitFor();

  // Attach a file via the hidden file input, see its chip, and send it with a message.
  await page.locator("#convo-file").setInputFiles(note);
  await page.locator("#convo-attachments .attachment-chip", { hasText: "slide.txt" }).waitFor();
  await page.locator("#convo-message").fill("Read the attachment");
  await page.getByRole("button", { name: "Send to Claude Code" }).click();
  await page.locator(".convo-turn .turn-attachments .attachment-chip", { hasText: "slide.txt" }).waitFor({ timeout: 20_000 });
  await page.locator("#convo-attachments").waitFor({ state: "hidden", timeout: 20_000 });
  await page.locator("#convo-stop").waitFor({ state: "hidden", timeout: 20_000 });
  assert.equal(readFileSync(join(home.dir, "hearth/tasks", id, "attachments/slide.txt"), "utf8"), "lecture notes\n");

  // Dirty the worktree, click Archive, confirm discard, and verify the conversation is removed from the sidebar and worktree is gone.
  const worktree = join(home.dir, "hearth/worktrees/demo", id);
  writeFileSync(join(worktree, "scratch.txt"), "unsaved\n");
  await page.locator("#convo-archive").click();
  await page.locator("#convo-archive-confirm").waitFor({ state: "visible" });
  await page.locator("#convo-archive-force").click();
  await page.waitForFunction((archived) => !window.location.hash.includes(archived), id);
  assert.equal(existsSync(worktree), false);
});
