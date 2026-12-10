import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

test("only helpers.ts can launch Electron", () => {
  const testDir = import.meta.dirname;
  // shortcut: check launch API names in source; use import analysis if test code needs those names for other purposes.
  const directLaunch = /(["'`])electron(?:\/[^"'`\r\n]*)?\1|\b_electron\b/;
  for (const file of readdirSync(testDir, { recursive: true })) {
    // dialogs.cjs is preloaded inside Electron and imports the native dialog API.
    if (!/\.[cm]?[jt]s$/.test(file) || file === "helpers.ts" || file === "dialogs.cjs") continue;
    assert.ok(!directLaunch.test(readFileSync(join(testDir, file), "utf8")), `${file}: use the Electron launch helpers in test/helpers.ts`);
  }
});
