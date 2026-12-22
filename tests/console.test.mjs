import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { test } from "node:test";
import { chromium } from "playwright";

async function port() {
  const server = createServer();
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const value = server.address().port;
  await new Promise(resolve => server.close(resolve));
  return value;
}

test("explores, inspects a causal node, compares, and reloads stored evidence", async () => {
  const work = mkdtempSync(join(tmpdir(), "faultline-browser-"));
  const socket = await port();
  const origin = "http://127.0.0.1:" + socket;
  const server = spawn(process.env.FAULTLINE_BIN || ".venv/bin/faultline",
    ["dashboard", "--port", String(socket)],
    { env: { ...process.env, FAULTLINE_DB: join(work, "runs.db"), FAULTLINE_ENABLE_SANDBOX: "0" } });
  let serverError = "";
  server.stderr.on("data", chunk => { serverError += chunk.toString(); });
  server.on("error", error => { serverError += error.message; });
  let browser;
  try {
    let ready = false;
    for (let attempt = 0; attempt < 60; attempt += 1) {
      if (await fetch(origin + "/api/health").then(r => r.ok).catch(() => false)) {
        ready = true;
        break;
      }
      await delay(100);
    }
    assert.ok(ready, serverError);
    browser = await chromium.launch(process.env.CHROME_CHANNEL ? { channel: process.env.CHROME_CHANNEL } : {});
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, colorScheme: "light" });
    const pageErrors = [];
    page.on("pageerror", error => pageErrors.push(error.message));
    await page.goto(origin);
    assert.equal(await page.getByLabel("Seed", { exact: true }).isVisible(), false);
    await page.getByRole("heading", { name: "Your test results will appear here" }).waitFor();
    await page.locator("#connect").click();
    await page.getByRole("heading", { name: "Initialize the connection" }).waitFor();
    await page.getByRole("button", { name: "Copy setup command" }).click();
    await page.getByText(/Command (copied|selected)/).waitFor();
    await page.getByRole("button", { name: "Check Connection" }).click();
    await page.getByText(/No application is connected to this dashboard/).waitFor();
    await page.getByText("Preview repair prompt", {exact:true}).click();
    await page.getByText(/INCONCLUSIVE request/).waitFor();
    await page.getByRole("button", {name:"Copy for LLM"}).click();
    await page.getByText(/Repair prompt (copied|selected)/).waitFor();
    assert.equal(await page.getByRole("button", { name: "Run Tests" }).isEnabled(), false);
    await page.locator("#integration > summary").click();
    await page.getByText("Repeated payment notification", { exact: true }).click();
    await page.getByText("A store might ship the same order twice.").waitFor();
    await page.getByText("Repeated payment notification", { exact: true }).click();
    await page.getByRole("button", { name: "Try a Demo" }).click();
    await page.getByText("Demo complete. Comparison saved.").waitFor();
    await page.getByRole("heading", { name: "One order could ship twice" }).waitFor();
    await page.getByRole("row", { name: /Store with known bugs 1 actual \/ 1 expected 1 2/ }).waitFor();
    await page.getByRole("row", { name: /Store with safeguards 1 actual \/ 1 expected 1 1/ }).waitFor();
    await page.getByText("5 → 4 steps after minimization").waitFor();
    await page.getByRole("heading", { name: "What happened, step by step" }).waitFor();
    await page.getByText("Same notification delivered again", { exact: true }).waitFor();
    await page.getByRole("heading", { name: "What to investigate" }).waitFor();
    await page.getByText("Genuine Stripe sandbox verification · Not recorded", { exact: true }).click();
    await page.getByText(/No Stripe sandbox verification recorded for this finding/).waitFor();
    await page.getByText("Genuine Stripe sandbox verification · Not recorded", { exact: true }).click();
    assert.equal(await page.getByText("Detailed invariant results").isVisible(), false);
    await page.getByText("Technical evidence", { exact: true }).click();
    await page.getByText("Detailed invariant results").waitFor();
    await page.getByText("Causal execution graph", { exact: true }).click();
    await page.getByRole("button", { name: "Same event delivered again" }).click();
    if (process.env.FAULTLINE_SCREENSHOT) {
      await page.screenshot({ path: process.env.FAULTLINE_SCREENSHOT, fullPage: true });
    }
    await page.reload();
    await page.getByRole("heading", { name: "Demo result" }).waitFor();
    await page.getByText("Advanced settings", { exact: true }).click();
    await page.getByLabel("Duplicate delivery only").check();
    await page.getByRole("button", { name: "Run custom test" }).click();
    await page.getByText("Run saved.").waitFor();
    await page.getByRole("heading", { name: "Confirmed findings" }).waitFor();
    await page.getByRole("button", { name: "Compare both sample stores" }).click();
    await page.getByRole("row", { name: /Store with safeguards 1 actual \/ 1 expected 1 1/ }).waitFor();
    assert.deepEqual(pageErrors, []);
  } finally {
    await browser?.close();
    if (server.pid && server.exitCode === null) {
      const stop = new Promise(resolve => server.once("exit", resolve));
      server.kill();
      await stop;
    }
    rmSync(work, { recursive: true, force: true });
  }
});


test("checks a connected local app and explains unsupported outcomes", async () => {
  const work = mkdtempSync(join(tmpdir(), "faultline-connection-browser-"));
  const appPort = await port();
  const dashboardPort = await port();
  const origin = "http://127.0.0.1:" + dashboardPort;
  const bin = process.env.FAULTLINE_BIN || ".venv/bin/faultline";
  const env = { ...process.env, FAULTLINE_DB: join(work, "runs.db"), FAULTLINE_ENABLE_SANDBOX: "0",
    FAULTLINE_REFERENCE_ISOLATED: "1", FAULTLINE_TEST_WEBHOOK_SECRET: "whsec_browser_fixture_12345" };
  writeFileSync(join(work, "faultline.yaml"), JSON.stringify({ framework: "fastapi", address: "http://127.0.0.1:" + appPort,
    health: "/faultline-health", webhook: "/webhooks/stripe", level: "basic", mode: "simulation", authorized_local: true }));
  const app = spawn(join(dirname(bin), "python"), ["-m", "uvicorn", "reference:app", "--app-dir", "examples/fastapi_integration", "--host", "127.0.0.1", "--port", String(appPort)], { env, stdio: "ignore" });
  const dashboard = spawn(bin, ["dashboard", "--port", String(dashboardPort), "--project", work], { env, stdio: "ignore" });
  let browser;
  try {
    let ready = false;
    for (let attempt = 0; attempt < 60; attempt += 1) {
      const [appReady, dashboardReady] = await Promise.all([
        fetch("http://127.0.0.1:" + appPort + "/faultline-health").then(r => r.ok).catch(() => false),
        fetch(origin + "/api/health").then(r => r.ok).catch(() => false)
      ]);
      if (appReady && dashboardReady) { ready = true; break; }
      await delay(100);
    }
    assert.ok(ready, "Local reference and dashboard started");
    browser = await chromium.launch(process.env.CHROME_CHANNEL ? { channel: process.env.CHROME_CHANNEL } : {});
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, colorScheme: "light" });
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(origin);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.locator("#connect").click();
    await page.getByRole("button", { name: "Check Connection" }).click();
    await page.getByRole("heading", { name: "Connection ready" }).waitFor();
    assert.equal(await page.getByRole("button", { name: "Run Discovery" }).isEnabled(), false);
    await page.getByRole("button", { name: "Run Tests" }).click();
    await page.getByRole("heading", { name: "Test results", exact: true }).waitFor();
    await page.getByText("2 passed", { exact: true }).waitFor();
    await page.getByText("11 unsupported", { exact: true }).waitFor();
    assert.equal(await page.locator("#integration-result .check-state[data-status=unsupported]").count(), 11);
    await page.getByText("Stripe sandbox verification was not run.").waitFor();
    assert.equal(await page.getByRole("button", {name:"Copy for LLM"}).count(), 0);
    // A synthetic failure response exercises the sanitized copy UI; the actual reference above passed.
    const connection = await (await page.request.get(origin + "/api/integration")).json();
    await page.route("**/api/integration/test", route => route.fulfill({json: {
      connection, results: [{check:"read_fulfillments", stage:"repeat_webhook_acceptance", status:"fail", expected:1, observed:2, detail:"SENSITIVE_FIXTURE_MARKER"},
        {check:"read_refunds", status:"unsupported"}, {check:"read_payment", status:"inconclusive"}], sandbox_status:"not_run"
    }}));
    await page.getByRole("button", {name:"Run Tests"}).click();
    await page.getByRole("button", {name:"Copy for LLM"}).waitFor();
    await page.getByText("Preview repair prompt", {exact:true}).click();
    const prompt = await page.locator('.repair-context pre').innerText();
    assert.match(prompt, /FAIL read_fulfillments.*expected 1, observed 2/);
    assert.match(prompt, /INCONCLUSIVE read_payment/);
    assert.match(prompt, /Unsupported checks: 1/);
    assert.doesNotMatch(prompt, /SENSITIVE_FIXTURE_MARKER|127\.0\.0\.1/);
    await page.getByRole("button", {name:"Copy for LLM"}).click();
    await page.getByText(/Repair prompt (copied|selected)/).waitFor();
    // Discovery confirmation provides the minimized replay sequence and normalized outcomes.
    await page.unroute("**/api/integration/test");
    const discoveryConnection = {...connection, level:"full", discovery:{scoped_reset:true, reset_hooks:true, declaration_valid:true, declared_operations:["order","charge","deliver","duplicate"]}};
    await page.route("**/api/integration", route => route.fulfill({json:discoveryConnection}));
    const invariant = {id:"exactly_once_fulfillment", expected:1, observed:2, status:"fail"};
    const minimized = {actions:["order","charge","deliver","duplicate"],invariants:[invariant]};
    await page.route("**/api/integration/discover", route => route.fulfill({json:{connection:discoveryConnection,
      results:[{check:"exactly_once_fulfillment",status:"fail"}], findings:[{invariant:invariant.id, original:minimized,minimized,confirmation:minimized}],
      exploration:{paths:4,observed_states:4,failing_paths:1,reason:"path_limit"}, requests_used:30, sandbox_status:"not_run"}}));
    await page.getByRole("button", {name:"Check Connection"}).click();
    await page.getByRole("button", {name:"Run Discovery"}).click();
    await page.getByRole("button", {name:"Copy for LLM"}).waitFor();
    await page.getByText("Preview repair prompt", {exact:true}).click();
    const discoveryPrompt = await page.locator('.repair-context pre').innerText();
    assert.match(discoveryPrompt, /Confirmed discovery failure: exactly_once_fulfillment/);
    assert.match(discoveryPrompt, /--replay order charge deliver duplicate/);

    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    assert.deepEqual(errors, []);
  } finally {
    await browser?.close();
    for (const server of [app, dashboard]) {
      if (server.pid && server.exitCode === null) {
        const stop = new Promise(resolve => server.once("exit", resolve));
        server.kill();
        await stop;
      }
    }
    rmSync(work, { recursive: true, force: true });
  }
});

test("public demo shows the fixed synthetic experiment without local controls", async () => {
  const socket = await port();
  const origin = "http://127.0.0.1:" + socket;
  const bin = process.env.FAULTLINE_BIN || ".venv/bin/faultline";
  const server = spawn(join(dirname(bin), "python"), ["-m", "uvicorn", "faultline.public_demo:app", "--host", "127.0.0.1", "--port", String(socket)], {stdio:"ignore"});
  let browser;
  try {
    let ready = false;
    for (let attempt = 0; attempt < 60; attempt += 1) {
      if (await fetch(origin + "/api/health").then(r => r.ok).catch(() => false)) { ready = true; break; }
      await delay(100);
    }
    assert.ok(ready);
    browser = await chromium.launch(process.env.CHROME_CHANNEL ? {channel:process.env.CHROME_CHANNEL} : {});
    const page = await browser.newPage({viewport:{width:1280,height:900},colorScheme:"light"});
    const errors = [], requests = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("request", request => requests.push(request.url()));
    await page.goto(origin);
    await page.getByText("Public simulation only.",{exact:true}).waitFor();
    assert.equal(await page.getByRole("button",{name:"Check Connection"}).count(),0);
    await page.getByRole("heading",{name:"Verified Stripe sandbox results"}).waitFor();
    await page.getByRole("row",{name:/Store with known bugs 1 2.*99\.98.*Duplicate payment detected/}).waitFor();
    await page.getByRole("row",{name:/Store with safeguards 1 1.*49\.99.*Passed/}).waitFor();
    await page.getByRole("button",{name:"Try a Demo"}).click();
    await page.getByRole("heading",{name:"One order could ship twice"}).waitFor();
    await page.getByRole("row",{name:/Store with known bugs 1 actual \/ 1 expected 1 2/}).waitFor();
    await page.getByRole("row",{name:/Store with safeguards 1 actual \/ 1 expected 1 1/}).waitFor();
    await page.getByRole("heading",{name:"What happened, step by step"}).waitFor();
    assert.ok(!requests.some(url => /\/api\/(integration|runs|failures|explorations)/.test(url)));
    assert.deepEqual(errors,[]);
  } finally {
    await browser?.close();
    if (server.pid && server.exitCode === null) {
      const stop = new Promise(resolve => server.once("exit", resolve));
      server.kill(); await stop;
    }
  }
});
