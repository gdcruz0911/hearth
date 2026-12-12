// Loaded with `-r` before the app's code on every test launch: the app's windows stay hidden and it never shows in the
// Dock or takes focus, so tests can run while the person keeps using the Mac. Pages still load and render for Playwright.
const { registerHooks } = require("node:module");
const electron = require("electron");

// A real BrowserWindow, not a subclass: BrowserWindow.getAllWindows() leaves subclasses out.
function Hidden(options = {}) {
  const window = new electron.BrowserWindow({ ...options, show: false, paintWhenInitiallyHidden: true, webPreferences: { ...options.webPreferences, backgroundThrottling: false } });
  window.show = window.showInactive = window.focus = () => {};
  return window;
}
Object.setPrototypeOf(Hidden, electron.BrowserWindow);  // Keeps the statics, such as getAllWindows.
Hidden.prototype = electron.BrowserWindow.prototype;
// Electron's own export cannot be redefined, so the app's `import ... from "electron"` is pointed at a copy instead.
globalThis.hiddenElectron = { ...Object.fromEntries(Object.keys(electron).map((name) => [name, electron[name]])), BrowserWindow: Hidden };
const shim = "hearth-test:electron";
registerHooks({
  resolve: (specifier, context, next) => (specifier === "electron" && context.conditions?.includes("import") ? { url: shim, shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => url !== shim ? next(url, context) : {
    format: "module", shortCircuit: true,
    source: `const e = globalThis.hiddenElectron; export default e; export const { ${Object.keys(globalThis.hiddenElectron).join(", ")} } = e;`,
  },
});
// "accessory" still lets the app take focus at launch; "prohibited" never makes it the active app.
electron.app.setActivationPolicy("prohibited");
