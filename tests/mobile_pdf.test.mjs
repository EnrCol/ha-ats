import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import test from "node:test";

const classes = new Map();
const clicked = [];
const sandbox = {
  HTMLElement: class { attachShadow() { this.shadowRoot = {appendChild() {}}; } },
  customElements: {define: (tag, cls) => classes.set(tag, cls), get: tag => classes.get(tag)},
  URL: class extends URL {
    static createObjectURL() { return "blob:test-pdf"; }
    static revokeObjectURL() {}
  },
  AbortController, TextDecoder,
  setTimeout: (callback, delay) => {
    const timer = setTimeout(callback, delay);
    if (delay === 120000) timer.unref();
    return timer;
  },
  clearTimeout,
  window: {CustomElementRegistryPolyfill: true, location: {origin: "https://ha.example.test"}},
  document: {createElement: () => ({style: {}, click() {clicked.push(this);}, remove() {}})}
};
vm.runInNewContext(fs.readFileSync(new URL("../custom_components/ats/www/invoice-history-card.js", import.meta.url), "utf8"), sandbox);
const Card = classes.get("ats-invoice-history-card");
const path = "/api/ats/invoice/2026/INV_1";
const name = "test.pdf";
function instance() {
  const c = new Card();
  c.shadowRoot = {appendChild() {}};
  c._message = {textContent: "", classList: {add() {}, remove() {}}};
  return c;
}
test("native signed download uses short-lived same-origin attachment URL", async () => {
  const c = instance();
  let command;
  c._hass = {callWS: async arg => {command = arg; return {path: path + "?download=1&authSig=fake"};}};
  clicked.length = 0;
  await c._downloadSigned(path, name);
  assert.equal(command.type, "auth/sign_path");
  assert.equal(command.path, path + "?download=1");
  assert.equal(command.expires, 120);
  assert.equal(clicked.length, 1);
  assert.equal(clicked[0].href, path + "?download=1&authSig=fake");
  assert.equal(clicked[0].download, name);
  assert.equal(clicked[0].referrerPolicy, "no-referrer");
});
test("rejects foreign, wrong, unsigned or altered attachment URL", async () => {
  for (const bad of [
    "//other.example.test" + path + "?download=1&authSig=fake",
    "/api/other?download=1&authSig=fake",
    path + "?download=1",
    path + "?download=0&authSig=fake",
    "https://ha.example.test" + path + "?download=1&authSig=fake"
  ]) {
    const c = instance();
    c._hass = {callWS: async () => ({path: bad})};
    clicked.length = 0;
    await assert.rejects(c._downloadSigned(path, name), /URL firmato non valido/);
    assert.equal(clicked.length, 0);
  }
});
test("signing failure falls back to authenticated fetch", async () => {
  for (const alternate of [false]) {
    const c = instance();
    let signs = 0, fetches = 0;
    c._hass = {
      callWS: async () => {signs++; throw new Error("sign unavailable");},
      fetchWithAuth: async (target, options) => {
        fetches++;
        assert.equal(target, path);
        assert.equal(options.cache, "no-store");
        return {ok: false, status: 403, json: async () => ({})};
      }
    };
    const btn = {textContent: "Scarica PDF", disabled: false};
    const filename = c._fileName({numero: "INV_1", emissione: "19-05-2026"});
    assert.equal(filename, "2026-05-19-bolletta-acqua-ats-INV_1.pdf");
    await c._openPdf(2026, "INV_1", btn, true, filename);
    assert.equal(signs, 1);
    assert.equal(fetches, 1);
    assert.match(c._message.textContent, /HTTP 403/);
    assert.equal(btn.disabled, false);
  }
});
test("diagnostics distinguish HTTP, proxy response and timeout", () => {
  const c = instance();
  assert.match(c._pdfError(new Error("HTTP 401"), false), /401/);
  assert.match(c._pdfError(new Error("HTTP 404"), false), /404/);
  assert.match(c._pdfError(new Error("Risposta non PDF"), false), /proxy/);
  assert.match(c._pdfError(new Error("private secret"), true), /Timeout/);
  assert.doesNotMatch(c._pdfError(new Error("private secret"), false), /secret/);
});

test("default uses native download; signing failure preserves blob download", async () => {
  for (const alternate of [false, true]) {
    const c = instance();
    let signs = 0, fetches = 0;
    c._hass = {
      callWS: async () => {signs++; if (alternate) throw new Error("sign unavailable"); return {path: path + "?download=1&authSig=fake"};},
      fetchWithAuth: async () => {
        fetches++;
        return {ok: true, headers: {get: () => "application/pdf"},
          blob: async () => new Blob(["%PDF-1.4 test"], {type: "application/pdf"})};
      }
    };
    clicked.length = 0;
    const btn = {textContent: "Scarica PDF", disabled: false};
    const filename = c._fileName({numero: "INV_1", emissione: "19-05-2026"});
    assert.equal(filename, "2026-05-19-bolletta-acqua-ats-INV_1.pdf");
    await c._openPdf(2026, "INV_1", btn, true, filename);
    assert.equal(signs, 1);
    assert.equal(fetches, alternate ? 1 : 0);
    assert.equal(clicked.length, 1);
    assert.equal(clicked[0].href, alternate ? "blob:test-pdf" : path + "?download=1&authSig=fake");
    assert.equal(clicked[0].download, filename);
    assert.equal(btn.disabled, false);
  }
});
