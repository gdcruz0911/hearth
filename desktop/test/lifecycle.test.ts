// ADR-0038's lifecycle, against the real app: reload, closing and reopening, a second launch.

import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { join } from "node:path";
import { test } from "node:test";
import electronPath from "electron";
import { backendLog, desktop, fakeBackend, hidden, openApp, pause, scratch, windowShowing, within } from "./helpers.ts";

const alive = (pid: number) => { try { return process.kill(pid, 0); } catch { return false; } };

test("a reload keeps the session, because the app holds both credentials", async (t) => {
  const home = scratch();
  const { app } = await openApp(t, home, fakeBackend);
  const page = await windowShowing(app, "fake dashboard");

  await page.reload();
  await page.evaluate(() => fetch("/api/after-reload"));

  const sent = backendLog(home).requests.find((request) => request.path === "/api/after-reload")!.headers;
  assert.equal(sent["X-Hearth-Session"], backendLog(home).secrets[0].token);
});

test("closing the window keeps the app and backend running, and the Dock icon reopens it on the same session", async (t) => {
  const home = scratch();
  const { app } = await openApp(t, home, fakeBackend);
  await windowShowing(app, "fake dashboard");

  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());
  await pause(500);
  const whileClosed = { windows: await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length), backend: alive(backendLog(home).secrets[0].pid) };
  await app.evaluate(({ app }) => void app.emit("activate"));
  await windowShowing(app, "fake dashboard");

  assert.deepEqual(whileClosed, { windows: 0, backend: true });
  assert.equal(backendLog(home).secrets.length, 1);
});

test("a second launch focuses the running app instead of starting another backend", async (t) => {
  const home = scratch();
  const { app } = await openApp(t, home, fakeBackend);
  await windowShowing(app, "fake dashboard");
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());

  const second = spawn(electronPath as unknown as string, [...hidden, desktop], { env: { PATH: "/usr/bin:/bin", HOME: join(home.dir, "home"),
    HEARTH_HOME: join(home.dir, "hearth"), HEARTH_BACKEND: JSON.stringify(fakeBackend), FAKE_BACKEND_LOG: home.log }, stdio: "ignore" });
  t.after(() => void second.kill("SIGKILL"));
  const code = await within(new Promise((done) => second.once("exit", done)), 15_000, "still running");
  await windowShowing(app, "fake dashboard");
  // test/hidden.cjs keeps test windows off the screen, even when the app focuses one; an Electron upgrade could undo it.
  const visible = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().map((window) => window.isVisible()));

  assert.equal(code, 0);
  assert.equal(backendLog(home).secrets.length, 1);
  assert.deepEqual(visible, [false]);
});

test("quitting flushes the page draft before stopping its backend", async (t) => {
  const home = scratch();
  const { app } = await openApp(t, home, fakeBackend);
  const page = await windowShowing(app, "fake dashboard");
  const child = app.process();
  const backendPid = backendLog(home).secrets[0].pid;
  await page.evaluate(() => {
    const page = window as unknown as { Hearth: { flushDrafts: () => Promise<boolean> } };
    page.Hearth = { flushDrafts: async () => (await fetch("/api/draft-saved")).ok };
  });

  const exited = new Promise<number | null>((resolve) => child.once("exit", resolve));
  await app.evaluate(({ app }) => app.quit());
  assert.equal(await within(exited, 10_000, "still running"), 0);
  assert.equal(alive(backendPid), false);
  assert.ok(backendLog(home).requests.some((request) => request.path === "/api/draft-saved"));
});

test("clicking Restart twice while a backend starts launches only one", async (t) => {
  const home = scratch();
  const { app } = await openApp(t, home, fakeBackend);
  await windowShowing(app, "fake dashboard");
  process.kill(backendLog(home).secrets[0].pid, "SIGKILL");
  await windowShowing(app, "Hearth's backend stopped");

  await app.evaluate(({ Menu }) => {
    const restart = Menu.getApplicationMenu()!.items[0].submenu!.items[0];
    restart.click();
    restart.click();
  });
  await windowShowing(app, "fake dashboard");
  await pause(1_000);

  const replacements = backendLog(home).secrets.slice(1);
  assert.equal(replacements.length, 1);
  assert.equal(alive(replacements[0].pid), true);
});

test("the stopped page follows Hearth's dark and light theme", async (t) => {
  const home = scratch();
  const { app } = await openApp(t, home, fakeBackend, { env: { FAKE_BACKEND_MODE: "wrong-answer" } });
  const page = await windowShowing(app, "could not prove");
  const colors = () => page.evaluate(() => [getComputedStyle(document.body).backgroundColor, getComputedStyle(document.body).color]);

  // Playwright emulates a light scheme on the pages it drives, so the Mac's appearance is set through it.
  const shown = async (theme: "dark" | "light") => {
    await page.emulateMedia({ colorScheme: theme });
    return colors();
  };
  const dark = await shown("dark");
  const light = await shown("light");

  assert.deepEqual(dark, ["rgb(23, 19, 16)", "rgb(232, 228, 220)"]);
  assert.deepEqual(light, ["rgb(246, 243, 237)", "rgb(48, 42, 34)"]);
});
