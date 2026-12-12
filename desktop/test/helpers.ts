// Launches the built app in a scratch home, so no test touches the person's Hearth, app data, or browser.

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync, mkdirSync } from "node:fs";
import { createServer, type IncomingHttpHeaders, type Server } from "node:http";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import type { TestContext } from "node:test";
import electronPath from "electron";
import { _electron, type ElectronApplication, type Page } from "playwright";

export const desktop = resolve(import.meta.dirname, "..");
export const repo = resolve(desktop, "..");
export const python = join(repo, ".venv/bin/python");

export interface Scratch {
  dir: string;
  log: string;
}

// Removed when the test process exits: hooks run in the order they were added, so an after hook here would delete a
// folder before the app it holds had quit.
const scratches: string[] = [];
process.once("exit", () => scratches.forEach((dir) => rmSync(dir, { recursive: true, force: true })));

export function scratch(): Scratch {
  const dir = mkdtempSync(join(tmpdir(), "hearth-desktop-"));
  mkdirSync(join(dir, "home"));
  scratches.push(dir);
  return { dir, log: join(dir, "backend.jsonl") };
}

// Keeps a launched app's windows hidden and out of the Dock (test/hidden.cjs).
export const hidden = ["-r", join(desktop, "test/hidden.cjs")];

export const fakeBackend = [python, join(desktop, "test/fake_backend.py")];
// The real backend, reading its data from the scratch home's <HEARTH_HOME>/profile.json, which names a new, empty knowledge base.
export function realBackend(dir: string): string[] {
  if (!existsSync(join(dir, "hearth/profile.json"))) {
    execFileSync(python, ["-m", "hearth.cli", "profile", "create", join(dir, "hearth/profile.json"), "--database", join(dir, "web.sqlite"), "--create-database"],
                 { env: { PATH: "/usr/bin:/bin", HOME: join(dir, "home"), HEARTH_HOME: join(dir, "hearth"), PYTHONPATH: join(repo, "src") } });
  }
  return [python, "-m", "hearth.cli"];  // The app adds --profile and the desktop arguments.
}

export interface Launch {
  env?: Record<string, string>;
  cwd?: string;  // The folder the app is opened from.
  answers?: unknown[];  // Dialog answers, in order, for test/dialogs.cjs; the app's dialogs are replaced only when given.
  profile?: boolean;  // false leaves the scratch home without a profile, so the app starts setup.
}

export interface App {
  app: ElectronApplication;
  output: () => string;
}

// A null backend leaves HEARTH_BACKEND unset, so the app starts the installed runtime (HEARTH_RUNTIME in tests).
export async function openApp(t: TestContext, home: Scratch, backend: string[] | null, options: Launch = {}): Promise<App> {
  const profile = join(home.dir, "hearth/profile.json");
  if (options.profile !== false && !existsSync(profile)) {
    // The fake backend reads no data; the app only needs a profile to be there before it starts one.
    mkdirSync(join(home.dir, "hearth"), { recursive: true });
    writeFileSync(profile, JSON.stringify({ format: "hearth-runtime-profile-v1" }));
  }
  const env = { ...options.env, ...(options.answers ? { FAKE_DIALOGS: JSON.stringify(options.answers) } : {}) };
  const app = await _electron.launch({
    executablePath: electronPath as unknown as string,
    // Loaded before the app's own code, as Playwright loads its own, so even windows and dialogs shown at startup are the stubs'.
    args: [...hidden, ...(options.answers ? ["-r", join(desktop, "test/dialogs.cjs")] : []), desktop],
    cwd: options.cwd,
    env: {
      PATH: "/usr/bin:/bin", HOME: join(home.dir, "home"), HEARTH_HOME: join(home.dir, "hearth"), PYTHONPATH: join(repo, "src"),
      PYTHONDONTWRITEBYTECODE: "1", ...(process.env.CI ? { ELECTRON_ENABLE_LOGGING: "1" } : {}), ...(backend ? { HEARTH_BACKEND: JSON.stringify(backend) } : {}), FAKE_BACKEND_LOG: home.log, ...env,
    },
  });
  const child = app.process();  // Kept: Playwright refuses process() once the app has closed.
  let output = "";
  child.stdout?.on("data", (chunk: Buffer) => (output += chunk.toString()));
  child.stderr?.on("data", (chunk: Buffer) => (output += chunk.toString()));
  // Links the app would hand to the person's browser are recorded instead.
  await app.evaluate(({ shell }) => {
    (globalThis as { opened?: string[] }).opened = [];
    shell.openExternal = async (url: string) => void (globalThis as unknown as { opened: string[] }).opened.push(url);
  });
  // Quit as the person would, so the app stops its own backend; a hung quit is killed and fails the test instead.
  let state = "";
  t.after(async () => {
    // Capped: an app that never answers would otherwise hang here, before the quit below can time out and kill it.
    state = await within(app.evaluate(({ app, BrowserWindow }) => JSON.stringify({ ready: app.isReady(), lock: app.hasSingleInstanceLock(),
      windows: BrowserWindow.getAllWindows().map((w) => w.webContents.getURL().slice(0, 60)), userData: app.getPath("userData") })).catch((error) => String(error)),
      5_000, "the main process did not answer within 5 seconds");
    if (process.env.CI) state += "\n" + execFileSync("ps", ["-o", "pid,ppid,etime,command", "-ax"], { encoding: "utf8" }).split("\n").filter((line) => /python|hearth/i.test(line)).join("\n");
  });
  t.after(async () => {
    if (child.exitCode !== null || child.signalCode !== null) return;  // The test quit it already.
    const closed = await within(app.close().then(() => true), 15_000, false);
    if (!closed) child.kill("SIGKILL");
    if (process.env.CI) {  // CI only shows what is printed.
      const log = existsSync(home.log) ? readFileSync(home.log, "utf8") : "(no backend log)";
      process.stderr.write(`--- app output for "${t.name}" ---\n${output}\n--- main process ---\n${state}\n--- backend log ---\n${log.slice(0, 2000)}\n`);
    }
    assert.equal(closed, true, "the app did not quit within 15 seconds");
  });
  return { app, output: () => output };
}

export async function opened(app: ElectronApplication): Promise<string[]> {
  return app.evaluate(() => (globalThis as unknown as { opened: string[] }).opened);
}

export async function windowShowing(app: ElectronApplication, text: string): Promise<Page> {
  for (let tries = 0; tries < 200; tries++) {  // Up to 20 s: setup runs a cold CLI and then starts a backend.
    for (const page of app.windows()) {
      const body = await page.evaluate(() => document.body?.innerText ?? "").catch(() => "");
      if (body.includes(text)) return page;
    }
    await new Promise((done) => setTimeout(done, 100));
  }
  const seen = await Promise.all(app.windows().map(async (page) => `${page.url().slice(0, 80)}: ${(await page.evaluate(() => document.body?.innerText ?? "").catch((error) => String(error))).slice(0, 200)}`));
  throw new Error(`No window showed ${JSON.stringify(text)}; windows: ${JSON.stringify(seen)}.`);
}

export interface Logged {
  path: string;
  headers: Record<string, string>;
}

export function backendLog(home: Scratch): { secrets: { pid: number; port: number; cookie: string; token: string; argv: string[]; cwd: string }[]; requests: Logged[] } {
  const lines = readFileSync(home.log, "utf8").trim().split("\n").map((line) => JSON.parse(line));
  return { secrets: lines.filter((line) => "pid" in line), requests: lines.filter((line) => "path" in line) };
}

// A server that is not the app's backend: anything it receives is something the app should never have sent.
export async function stranger(t: TestContext, port = 0): Promise<{ origin: string; received: { url: string; headers: IncomingHttpHeaders }[] }> {
  const received: { url: string; headers: IncomingHttpHeaders }[] = [];
  const server: Server = createServer((request, response) => {
    received.push({ url: request.url ?? "", headers: request.headers });
    response.end("stranger");
  });
  await new Promise<void>((done, fail) => server.once("error", fail).listen(port, "127.0.0.1", done));
  t.after(() => new Promise<void>((done) => server.close(() => done())));
  const address = server.address() as { port: number };
  return { origin: `http://127.0.0.1:${address.port}`, received };
}

export function seedTask(home: Scratch, task: Record<string, unknown>): void {
  const dir = join(home.dir, "hearth/tasks", task.id as string);
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, "task.json"), JSON.stringify(task));
}

export const pause = (ms: number) => new Promise((done) => setTimeout(done, ms));

// Races a promise against a cleared timer so fast exits never keep the Node test process alive for ms.
export async function within<T>(promise: Promise<T>, ms: number, fallback: T): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([promise, new Promise<T>((done) => { timer = setTimeout(() => done(fallback), ms); })]);
  } finally {
    if (timer !== undefined) clearTimeout(timer);
  }
}
