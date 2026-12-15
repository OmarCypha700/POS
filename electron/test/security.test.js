"use strict";

/**
 * The desktop app's security test (step 7.4, doc 08 §2): the settings the app runs with,
 * checked from the same modules main.js uses, plus checks on main.js and preload.js
 * themselves so a new door to the page can't be added without passing through here.
 */

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { describe, it } = require("node:test");

const security = require("../src/security");

const read = (name) => fs.readFileSync(path.join(__dirname, "..", "src", name), "utf8");

describe("window", () => {
  for (const packaged of [true, false]) {
    it(`keeps the page away from Node and Electron (${packaged ? "installed" : "development"})`, () => {
      const w = security.windowOptions({ preload: "p.js", packaged }).webPreferences;
      assert.equal(w.contextIsolation, true);
      assert.equal(w.sandbox, true);
      assert.equal(w.nodeIntegration, false);
      assert.equal(w.nodeIntegrationInWorker, false);
      assert.equal(w.nodeIntegrationInSubFrames, false);
      assert.equal(w.webSecurity, true);
      assert.equal(w.allowRunningInsecureContent, false);
      assert.equal(w.webviewTag, false);
      assert.equal(w.plugins, true, "the built-in PDF viewer shows label PDFs");
      assert.equal(w.experimentalFeatures, false);
      assert.equal(w.devTools, !packaged, "developer tools only in development");
    });
  }

  it("is created only from windowOptions, and every window.open is denied", () => {
    const main = read("main.js");
    // Two windows: the till, and the customer screen (step 29.6), which is built from the same
    // settings minus the preload (test/display.test.js).
    assert.equal((main.match(/new BrowserWindow\(/g) ?? []).length, 2);
    assert.match(main, /new BrowserWindow\(\s*security\.windowOptions\(/);
    assert.match(main, /new BrowserWindow\(customerDisplay\.displayWindowOptions\(/);
    assert.match(main, /setWindowOpenHandler\(\(\) => \(\{ action: "deny" \}\)\)/);
    assert.match(main, /will-navigate[\s\S]{0,80}isAppUrl/);
    assert.match(main, /will-redirect[\s\S]{0,80}isAppUrl/);
    assert.match(main, /will-attach-webview[\s\S]{0,40}preventDefault/);
  });
});

describe("app:// origin", () => {
  it("is a secure standard origin without service workers", () => {
    const p = security.SCHEME_PRIVILEGES;
    assert.equal(p.standard, true);
    assert.equal(p.secure, true);
    assert.equal(p.allowServiceWorkers, false);
    assert.equal(p.bypassCSP, false);
    assert.equal(p.corsEnabled, false);
  });

  it("accepts only the app's own pages", () => {
    assert.equal(security.isAppUrl("app://acpos/sales/"), true);
    for (const url of [
      "https://acpos/",
      "app://other/",
      "file:///C:/Windows/",
      "http://localhost:3000/",
      "blob:app://acpos/123",
      "javascript:alert(1)",
      "not a url",
    ]) {
      assert.equal(security.isAppUrl(url), false, url);
    }
  });
});

describe("content security policy", () => {
  const parts = Object.fromEntries(
    security.CSP.split(";").map((d) => {
      const [name, ...values] = d.trim().split(/\s+/);
      return [name, values];
    }),
  );

  it("loads everything from the app itself", () => {
    assert.deepEqual(parts["default-src"], ["'self'"]);
    assert.deepEqual(parts["connect-src"], ["'self'"], "the API only through app://acpos/api");
    assert.deepEqual(parts["object-src"], ["'none'"]);
    assert.deepEqual(parts["base-uri"], ["'none'"]);
    assert.deepEqual(parts["frame-ancestors"], ["'none'"]);
  });

  it("never allows a remote script or eval", () => {
    for (const values of Object.values(parts)) {
      for (const v of values) {
        assert.ok(!/^(https?:|\*|wss?:)/.test(v), `remote source ${v}`);
        assert.notEqual(v, "'unsafe-eval'");
      }
    }
  });

  it("is sent with every page and file", () => {
    const main = read("main.js");
    assert.ok((main.match(/"Content-Security-Policy": security\.CSP/g) ?? []).length >= 2);
  });
});

describe("start-up switches", () => {
  it("the installed app refuses remote debugging", () => {
    for (const a of ["--remote-debugging-port=9222", "--remote-debugging-pipe", "--inspect", "--inspect-brk=9229", "--js-flags=--allow-natives-syntax"]) {
      assert.equal(security.forbiddenSwitch(["app.exe", a]), a);
    }
    assert.equal(security.forbiddenSwitch(["app.exe", "--squirrel-firstrun"]), null);
    assert.match(read("main.js"), /if \(app\.isPackaged && security\.forbiddenSwitch\(process\.argv\)\) \{\s*\/\/[^\n]*\n\s*app\.exit\(1\)/);
  });
});

describe("permissions", () => {
  it("allows only copying to the clipboard", () => {
    assert.deepEqual([...security.ALLOWED_PERMISSIONS], ["clipboard-sanitized-write"]);
  });
});

describe("calls from the page (IPC)", () => {
  const main = read("main.js");
  const preload = read("preload.js");

  it("lets only the app's top frame use them; setup calls only from the setup page", () => {
    const app = "app://acpos/sales/";
    const setup = `app://acpos${security.SETUP_PATH}`;
    assert.equal(security.senderAllowed("acpos:store:read", app, true), true);
    assert.equal(security.senderAllowed("acpos:store:read", app, false), false, "sub-frame");
    assert.equal(security.senderAllowed("acpos:store:read", "https://evil.example/", true), false);
    assert.equal(security.senderAllowed("acpos:setup:connect", app, true), false);
    assert.equal(security.senderAllowed("acpos:setup:connect", setup, true), true);
    assert.equal(security.senderAllowed("acpos:unknown", app, true), false);
  });

  it("main.js answers exactly the listed channels, each through the sender check", () => {
    const answered = [...main.matchAll(/(?:handle|ipcMain\.on)\("(acpos:[^"]+)"/g)].map((m) => m[1]).sort();
    assert.deepEqual(answered, Object.keys(security.IPC).sort());
    assert.doesNotMatch(main, /ipcMain\.handle\("/, "handlers go through handle(), which checks the sender");
    assert.match(main, /ipcMain\.handle\(channel, \(event, \.\.\.args\) => \{\s*if \(!allowed\(event, channel\)\)/);
    assert.match(main, /ipcMain\.on\("acpos:info", \(event\) => \{\s*event\.returnValue = allowed\(event, "acpos:info"\)/);
  });

  it("preload.js uses only listed channels and exposes no Electron object", () => {
    const used = [...preload.matchAll(/"(acpos:[^"]+)"/g)].map((m) => m[1]);
    for (const channel of used) assert.ok(channel in security.IPC, channel);
    assert.equal((preload.match(/exposeInMainWorld/g) ?? []).length, 1);
    assert.doesNotMatch(preload, /exposeInMainWorld\([^)]*ipcRenderer[,)]/);
    assert.doesNotMatch(preload, /require\("(?!electron")/, "a sandboxed preload loads nothing else");
  });

  it("the encrypted store takes only known keys", () => {
    assert.deepEqual([...security.STORE_KEYS].sort(), ["installation_id", "session"]);
    assert.match(main, /function checkKey[\s\S]{0,120}STORE_KEYS\.has\(key\)/);
  });
});

describe("files served from app://", () => {
  const root = path.resolve("C:/bundle");
  const at = (p) => security.staticFile(root, p);

  it("maps pages to their index.html", () => {
    assert.equal(at("/"), path.join(root, "index.html"));
    assert.equal(at("/sales/"), path.join(root, "sales", "index.html"));
    assert.equal(at("/sales"), path.join(root, "sales", "index.html"));
    assert.equal(at("/_next/static/a.js"), path.join(root, "_next", "static", "a.js"));
  });

  it("finds Next.js page data under the name the export writes", () => {
    assert.equal(security.nextDataFallback("/sales/__next.sales.__PAGE__.txt"), "/sales/__next.sales/__PAGE__.txt");
    assert.equal(security.nextDataFallback("/sales/__next._tree.txt"), null);
    assert.equal(security.nextDataFallback("/sales/index.txt"), null);
    const other = security.nextDataFallback("/x/__next.a.%2e%2e.%2e%2e.secret.txt");
    assert.ok(at(other) === null || at(other).startsWith(root + path.sep));
  });

  it("never leaves the bundle", () => {
    for (const p of ["/../secret.txt", "/%2e%2e/secret.txt", "/a/../../x.js", "/%2e%2e%5csecret.txt", "/a%00.js", "/%E0%A4%A"]) {
      const file = at(p);
      assert.ok(file === null || file.startsWith(root + path.sep), `${p} → ${file}`);
    }
  });
});

describe("requests passed to the server", () => {
  it("carry no cookies and bring none back", () => {
    for (const h of ["cookie", "origin", "referer", "host"]) assert.equal(security.FORWARD_HEADERS.has(h), false, h);
    assert.equal(security.RETURN_HEADERS.has("set-cookie"), false);
    assert.ok(security.FORWARD_HEADERS.has("authorization"));
    assert.ok(security.FORWARD_HEADERS.has("idempotency-key"));
  });

  it("only the local server's certificate is judged by the pinned authority", () => {
    const main = read("main.js");
    assert.match(main, /if \(!authorityPem\) return callback\(-3\)/, "anything else: Chromium's own checks");
    assert.match(main, /callback\(result\.ok \? 0 : -2\)/);
  });
});
