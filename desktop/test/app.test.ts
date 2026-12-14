// ADR-0038's proofs for the shell, against the real app: what it trusts, what it sends, and what its window may do.

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { test, type TestContext } from "node:test";
import { backendLog, fakeBackend, openApp, opened, pause, python, realBackend, repo, scratch, stranger, windowShowing } from "./helpers.ts";

test("a server that cannot answer the challenge is refused and receives no credential", async (t) => {
  const home = scratch();
  const { app } = await openApp(t, home, fakeBackend, { env: { FAKE_BACKEND_MODE: "wrong-answer" } });

  await windowShowing(app, "could not prove it is this launch's backend");

  const { requests } = backendLog(home);
  assert.deepEqual(requests.map((request) => request.path.split("?")[0]), ["/desktop/challenge"]);
  assert.equal(JSON.stringify(requests).toLowerCase().includes("cookie"), false);
  assert.equal(JSON.stringify(requests).toLowerCase().includes("x-hearth-session"), false);
});

test("the token goes only to API routes, the page cannot read either credential, and neither is ever printed", async (t) => {
  const home = scratch();
  const { app, output } = await openApp(t, home, fakeBackend);
  const page = await windowShowing(app, "fake dashboard");
  const [{ cookie, token }] = backendLog(home).secrets;

  await page.evaluate(async () => {
    await fetch("/api/sessions", { headers: { "X-Hearth-Session": "" } });  // As the dashboard sends it without a fragment.
    await fetch("/assets/dashboard.js", { headers: { "X-Hearth-Session": "forged" } });
  });

  const sent = (path: string) => backendLog(home).requests.find((request) => request.path === path)!.headers;
  const header = (headers: Record<string, string>) => Object.entries(headers).filter(([name]) => name.toLowerCase() === "x-hearth-session");
  assert.deepEqual(header(sent("/api/sessions")).map(([, value]) => value), [token]);
  assert.deepEqual(header(sent("/assets/dashboard.js")), []);
  assert.deepEqual(header(sent("/")), []);
  assert.match(sent("/").Cookie, new RegExp(cookie));
  assert.equal(await page.evaluate(() => document.cookie), "");
  assert.equal((await page.content()).includes(token), false);
  assert.equal(output().includes(token) || output().includes(cookie), false);
  assert.match(output(), /fake backend running/);  // The backend's own output is shown, so the check above means something.
});

test("other origins, redirects, new windows, frames, and device permissions are refused", async (t) => {
  const home = scratch();
  const other = await stranger(t);
  const { app } = await openApp(t, home, fakeBackend);
  const page = await windowShowing(app, "fake dashboard");
  const owned = new URL(page.url()).origin;

  const outcomes = await page.evaluate(async (elsewhere) => {
    const attempt = async (work: () => Promise<unknown>) => work().then(() => "allowed", () => "refused");
    const frame = document.createElement("iframe");
    frame.src = "/frame";
    document.body.append(frame);
    const image = new Image();
    image.src = `${elsewhere}/image`;
    document.body.append(image);
    return {
      fetchElsewhere: await attempt(() => fetch(`${elsewhere}/api/x`)),
      redirectElsewhere: await attempt(() => fetch(`/redirect?to=${encodeURIComponent(`${elsewhere}/api/x`)}`)),
      popup: window.open("https://github.com/gdcruz0911/hearth/pull/1") === null ? "refused" : "allowed",
      plainPopup: window.open("http://example.test/") === null ? "refused" : "allowed",
      camera: await attempt(() => navigator.mediaDevices.getUserMedia({ video: true })),
    };
  }, other.origin);
  await page.evaluate((elsewhere) => void (window.location.href = `${elsewhere}/navigated`), other.origin);
  await pause(300);
  await page.evaluate(() => void (window.location.href = "/redirect?to=" + encodeURIComponent("http://127.0.0.1:1/redirected")));
  await pause(300);
  await page.evaluate(() => void (window.location.href = "https://github.com/gdcruz0911/hearth/pull/2"));
  await pause(500);

  assert.deepEqual(outcomes, { fetchElsewhere: "refused", redirectElsewhere: "refused", popup: "refused", plainPopup: "refused", camera: "refused" });
  assert.deepEqual(other.received, []);
  assert.equal(new URL(page.url()).origin, owned);
  assert.deepEqual(await opened(app), ["https://github.com/gdcruz0911/hearth/pull/1", "https://github.com/gdcruz0911/hearth/pull/2"]);
  assert.equal(backendLog(home).requests.some((request) => request.path === "/frame"), false);
});

test("after the backend exits, a server on its old port gets nothing, and a restart uses new secrets", async (t) => {
  const home = scratch();
  const { app } = await openApp(t, home, fakeBackend);
  const page = await windowShowing(app, "fake dashboard");
  await page.evaluate(() => void setInterval(() => fetch("/api/poll").catch(() => {}), 50));  // Like the dashboard's polling.
  const [first] = backendLog(home).secrets;

  process.kill(first.pid, "SIGKILL");
  const imposter = await bindWhenFree(t, first.port);
  await windowShowing(app, "Hearth's backend stopped");
  await pause(500);
  await app.evaluate(({ Menu }) => Menu.getApplicationMenu()!.items[0].submenu!.items[0].click());
  await windowShowing(app, "fake dashboard");

  const second = backendLog(home).secrets[1];
  assert.deepEqual(imposter.received, []);
  assert.notEqual(second.port, first.port);
  assert.notEqual(second.token, first.token);
  assert.notEqual(second.cookie, first.cookie);
  const later = backendLog(home).requests.slice(-1)[0];
  assert.equal(JSON.stringify(later).includes(first.cookie) || JSON.stringify(later).includes(first.token), false);
});

async function bindWhenFree(t: TestContext, port: number) {
  for (let tries = 0; tries < 50; tries++) {
    try {
      return await stranger(t, port);
    } catch {
      await pause(50);
    }
  }
  throw new Error(`Port ${port} never came free.`);
}

test("the real dashboard works through the shell, and agent-written text never runs or links anywhere but https", async (t) => {
  const home = scratch();
  const hostile = '<img src=x onerror="alert(1)"><script>alert(2)</script>';
  const project = join(home.dir, "project");
  const env = { PATH: "/usr/bin:/bin", HOME: join(home.dir, "home"), HEARTH_HOME: join(home.dir, "hearth"), PYTHONPATH: join(repo, "src"),
                GIT_AUTHOR_NAME: "Person", GIT_AUTHOR_EMAIL: "person@example.com", GIT_COMMITTER_NAME: "Person", GIT_COMMITTER_EMAIL: "person@example.com" };
  mkdirSync(project);
  const git = (...args: string[]) => execFileSync("git", ["-C", project, ...args], { env });
  git("init", "-q", "-b", "main");
  writeFileSync(join(project, "README.md"), "# Project\n");
  git("add", "README.md");
  git("commit", "-q", "-m", "init");
  mkdirSync(join(home.dir, "hearth"), { recursive: true });
  writeFileSync(join(home.dir, "hearth/projects.json"), JSON.stringify({ demo: { path: project, check: "true", providers: ["claude"] } }));
  // A conversation whose record carries agent-written text and a pull request URL, with a change in its worktree so View PR shows.
  const conversation = (request: string, title: string, url: string) => {
    const id = execFileSync(python, ["-c", `from hearth.workbench import sessions; print(sessions.create('demo', 'claude', 'full', None, 'medium', '${request}')['id'])`],
                            { env }).toString().trim();
    const record = join(home.dir, "hearth/tasks", id, "task.json");
    const task = JSON.parse(readFileSync(record, "utf8"));
    writeFileSync(record, JSON.stringify({ ...task, goal: title, pr: { url } }));
    writeFileSync(join(task.worktree, "note.txt"), `${hostile}\n`);
    return id;
  };
  const unsafe = { id: conversation("request-unsafe-01", `${hostile} unsafe`, "javascript:alert(3)"), title: `${hostile} unsafe` };
  const safe = { id: conversation("request-safe-0001", `${hostile} safe`, "https://github.com/gdcruz0911/hearth/pull/7"), title: `${hostile} safe` };
  const { app, output } = await openApp(t, home, realBackend(home.dir));
  const page = await windowShowing(app, "Conversations");
  const [cookie] = await app.evaluate(async ({ BrowserWindow }) => (await BrowserWindow.getAllWindows()[0].webContents.session.cookies.get({})).map((item) => item.value));
  const dialogs: string[] = [];
  page.on("dialog", (dialog) => void dialogs.push(dialog.message()));
  const show = async ({ id, title }: { id: string; title: string }) => {
    await page.evaluate((id) => void (window.location.hash = `#/sessions/${id}`), id);
    await page.waitForFunction((title) => document.getElementById("convo-title")!.textContent === title
      && !document.getElementById("convo-changes-card")!.hidden, title);
  };

  await show(unsafe);
  // A link the previous conversation made may stay on the hidden button, so the check is that nothing but https is a link.
  const shown = await page.evaluate(() => ({
    hrefs: [...document.querySelectorAll("a[href]")].map((link) => link.getAttribute("href")!).filter((href) => !href.startsWith("#") && !href.startsWith("https://")),
    pr: document.getElementById("convo-pr")!.hidden,
    injected: document.querySelectorAll("main img[src='x'], main script").length,
  }));
  await show(safe);
  // Clicked from the page: Playwright's own click would wait for the navigation the app refuses.
  await page.evaluate(() => document.getElementById("convo-pr")!.click());
  await pause(500);

  assert.deepEqual(shown, { hrefs: [], pr: true, injected: 0 });
  assert.equal(await page.evaluate(() => document.body.innerText.includes("session ended")), false);
  assert.deepEqual(dialogs, []);
  assert.deepEqual(await opened(app), ["https://github.com/gdcruz0911/hearth/pull/7"]);
  assert.equal(new URL(page.url()).hostname, "127.0.0.1");
  assert.ok(cookie.length >= 32);
  assert.equal(output().includes(cookie), false, "the real backend's session cookie never appears in the app's or backend's output");
  assert.match(output(), /desktop backend is running/);
});

test("when the backend exits, its session stops sending and loses its cookie", async (t) => {
  const home = scratch();
  const { app } = await openApp(t, home, fakeBackend);
  await windowShowing(app, "fake dashboard");
  const [first] = backendLog(home).secrets;
  // The old window's session, kept here so it can be probed after the shell has replaced the window.
  await app.evaluate(({ BrowserWindow }) => void ((globalThis as unknown as { old: Electron.Session }).old = BrowserWindow.getAllWindows()[0].webContents.session));
  const before = await app.evaluate(async () => (await (globalThis as unknown as { old: Electron.Session }).old.cookies.get({})).length);

  process.kill(first.pid, "SIGKILL");
  const imposter = await bindWhenFree(t, first.port);
  await windowShowing(app, "Hearth's backend stopped");
  await pause(300);
  const after = await app.evaluate(async (_electron, origin) => {
    const old = (globalThis as unknown as { old: Electron.Session }).old;
    const sent = await old.fetch(`${origin}/api/x`).then(() => "sent", () => "refused");
    return { sent, cookies: (await old.cookies.get({})).length };
  }, `http://127.0.0.1:${first.port}`);

  assert.equal(before, 1);
  assert.deepEqual(after, { sent: "refused", cookies: 0 });
  assert.deepEqual(imposter.received, []);
});
