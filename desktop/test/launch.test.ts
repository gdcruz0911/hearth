import assert from "node:assert/strict";
import { test } from "node:test";
import { fakeBackend, openApp, scratch, windowShowing } from "./helpers.ts";

test("macOS test windows stay visible and cannot take keyboard focus", { skip: process.platform !== "darwin", timeout: 30_000 }, async (t) => {
  const { app } = await openApp(t, scratch(), fakeBackend, { env: { HEARTH_UNFOCUSED: "" } });
  const windows = () => app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().map((window) => ({
    visible: window.isVisible(), focusable: window.isFocusable(), focused: window.isFocused(),
  })));
  const expected = [{ visible: true, focusable: false, focused: false }];

  await windowShowing(app, "fake dashboard");
  assert.deepEqual(await windows(), expected, "on initial launch");

  await app.evaluate(({ BrowserWindow }) => new Promise<void>((closed) => {
    const window = BrowserWindow.getAllWindows()[0];
    window.once("closed", closed);
    window.close();
  }));
  await app.evaluate(({ app }) => app.emit("activate"));
  await windowShowing(app, "fake dashboard");
  assert.deepEqual(await windows(), expected, "after reopening");
});
