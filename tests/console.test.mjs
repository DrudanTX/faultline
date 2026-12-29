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
    await page.getByRole("button", { name: "Skip introduction" }).click();
    assert.equal(await page.getByLabel("Seed", { exact: true }).isVisible(), false);
    await page.getByRole("button", { name: "Results", exact: true }).click();
    await page.getByRole("heading", { name: "Your test results will appear here" }).waitFor();
    await page.getByRole("button", { name: "Overview", exact: true }).click();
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
    await page.getByRole("button", { name: "Scenario library", exact: true }).click();
    await page.getByRole("heading", { name: "Scenario library" }).waitFor();
    await page.getByText("Repeated payment notification", { exact: true }).click();
    await page.getByText("A store might ship the same order twice.").waitFor();
    await page.getByText("Repeated payment notification", { exact: true }).click();
    await page.getByRole("button", { name: "Overview", exact: true }).click();
    await page.getByRole("button", { name: "Run Discovery Demo" }).click();
    await page.getByText("Demo complete. Comparison saved.").waitFor();
    await page.getByRole("heading", { name: "One order could ship twice" }).waitFor();
    await page.getByText("Detailed outcome comparison", { exact: true }).click();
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
    await page.getByRole("button", { name: "Experiments", exact: true }).click();
    await page.getByText("Advanced settings", { exact: true }).click();
    await page.getByLabel("Duplicate delivery only").check();
    await page.getByRole("button", { name: "Run custom test" }).click();
    await page.getByText("Run saved.").waitFor();
    await page.getByRole("heading", { name: "Confirmed findings" }).waitFor();
    await page.getByRole("button", { name: "Compare both sample stores" }).click();
    await page.getByText("Detailed outcome comparison", { exact: true }).click();
    await page.getByRole("row", { name: /Store with safeguards 1 actual \/ 1 expected 1 1/ }).waitFor();
    await page.getByRole("button", { name: "Experiments", exact: true }).click();
    await page.locator('[name="depth"]').fill("2");
    await page.locator('[name="depth"]').blur();
    assert.equal(await page.locator('[name="faults"]').inputValue(), "2");
    await page.route("**/api/runs", route => route.fulfill({status: 503, json: {}}));
    await page.getByRole("button", { name: "Run custom test" }).click();
    await page.getByText("No failures observed within this run’s limits").waitFor({timeout: 5000});
    await page.getByText(/Could not refresh saved runs/).waitFor({timeout: 5000});
    assert.ok(await page.locator("#finding").isHidden());
    assert.equal(await page.getByText("Experiment could not complete").count(), 0);
    await page.unroute("**/api/runs");
    await page.route("**/api/runs/*", route => route.fulfill({status: 404, json: {}}));
    await page.locator("#history button").first().click();
    await page.getByText("Saved test could not load").waitFor({timeout: 5000});
    assert.equal(await page.getByText("No failures observed within this run’s limits").count(), 0);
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
    await page.getByRole("button", { name: "Skip introduction" }).click();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.locator("#connect").click();
    await page.getByRole("button", { name: "Check Connection" }).click();
    await page.getByRole("heading", { name: "Connection ready" }).waitFor();
    assert.equal(await page.getByRole("button", { name: "Run Discovery", exact:true }).isEnabled(), false);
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
    await page.getByRole("button", {name:"Run Discovery", exact:true}).click();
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
    await page.goto(origin + "/#evidence");
    await page.getByRole("button", { name: "Skip introduction" }).click();
    assert.equal(new URL(page.url()).hash, "#evidence");
    assert.equal(await page.locator("#evidence").evaluate(node => node === document.activeElement), true);
    await page.locator("#proof h1").waitFor();
    assert.deepEqual(await page.locator("#proof .amount-comparison strong").allTextContents(), ["$99.98", "$49.99"]);
    await page.getByText("Public simulation only.",{exact:true}).waitFor();
    await page.getByRole("button", {name:"Help · Walkthrough",exact:true}).click();
    await page.route("**/api/demo", route => route.abort(), {times:1});
    for (let step = 0; step < 3; step++) await page.locator("#tour-next").click();
    await page.getByRole("button",{name:"Run experiment",exact:true}).click();
    await page.locator("#tour-content").getByText(/Could not reach the public demo/).waitFor({timeout:5000});
    for (let step = 0; step < 3; step++) await page.locator("#tour-next").click();
    assert.equal(new URL(page.url()).hash, "#evidence");
    assert.equal(await page.getByRole("button",{name:"Check Connection"}).count(),0);
    await page.getByRole("button",{name:"Stripe evidence",exact:true}).click();
    await page.getByRole("heading",{name:"Verified Stripe sandbox results"}).waitFor();
    await page.getByRole("row",{name:/Store with known bugs 1 2.*99\.98.*Duplicate payment detected/}).waitFor();
    await page.getByRole("row",{name:/Store with safeguards 1 1.*49\.99.*Passed/}).waitFor();
    await page.getByRole("button",{name:"Overview",exact:true}).click();
    await page.getByRole("button",{name:"Run Discovery Demo"}).click();
    await page.getByRole("heading",{name:"One order could ship twice"}).waitFor();
    await page.getByText("Detailed outcome comparison", { exact: true }).click();
    await page.getByRole("row",{name:/Store with known bugs 1 actual \/ 1 expected 1 2/}).waitFor();
    await page.getByRole("row",{name:/Store with safeguards 1 actual \/ 1 expected 1 1/}).waitFor();
    await page.getByRole("heading",{name:"What happened, step by step"}).waitFor();
    await page.route("**/api/verified-sandbox", route => route.abort());
    await page.reload();
    await page.locator("#proof .status-error").waitFor();
    assert.equal(await page.locator("#proof .amount-comparison").count(), 0);
    await page.locator("#demo").click();
    await page.getByRole("heading",{name:"One order could ship twice"}).waitFor();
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

test("first-visit introduction runs a genuine simulation and preserves single-page navigation", async () => {
  const work = mkdtempSync(join(tmpdir(), "faultline-tour-browser-"));
  const socket = await port();
  const origin = "http://127.0.0.1:" + socket;
  const server = spawn(process.env.FAULTLINE_BIN || ".venv/bin/faultline",
    ["dashboard", "--port", String(socket)],
    { env: {...process.env, FAULTLINE_DB: join(work, "runs.db"), FAULTLINE_ENABLE_SANDBOX: "0"}, stdio: "ignore" });
  let browser;
  try {
    let ready = false;
    for (let attempt = 0; attempt < 60; attempt++) {
      if (await fetch(origin + "/api/health").then(r => r.ok).catch(() => false)) { ready = true; break; }
      await delay(100);
    }
    assert.ok(ready);
    browser = await chromium.launch(process.env.CHROME_CHANNEL ? {channel: process.env.CHROME_CHANNEL} : {});
    const page = await browser.newPage({viewport: {width: 1440, height: 900}, colorScheme: "dark", reducedMotion: "reduce"});
    const errors = [], requests = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("request", request => requests.push(request.url()));
    await page.goto(origin);
    await page.getByRole("button", {name:"Explore Faultline"}).click();
    await page.getByRole("heading", {name:"One order. Two payments."}).waitFor();
    await page.getByRole("button", {name:"Help · Walkthrough"}).click();
    const next = page.getByRole("button", {name: "Continue"});
    const checkLayout = async step => {
      for (const [width, height] of [[1280,800],[1440,900],[1920,1080]]) {
        await page.setViewportSize({width, height});
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "horizontal overflow step " + step);
        assert.ok(await page.evaluate(() => document.getElementById("onboarding").scrollHeight <= innerHeight + 2), "vertical overflow step " + step + " at " + width);
        assert.equal(await page.locator("#tour-heading").isVisible(), true);
      }
      await page.setViewportSize({width:1440,height:900});
      if (process.env.FAULTLINE_TOUR_SCREENSHOTS) {
        await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
        await page.screenshot({path:join(process.env.FAULTLINE_TOUR_SCREENSHOTS, "step-" + step + ".png")});
      }
    };
    await page.getByRole("heading", {name:"What happens when a payment goes wrong?"}).waitFor();
    await page.getByRole("button", {name:"Follow the purchase"}).click();
    await page.getByRole("button", {name:"Follow the purchase"}).click();
    await page.getByText("The store marks the order paid").waitFor();
    await checkLayout(1);
    await page.keyboard.press("ArrowRight");
    await page.getByRole("heading", {name:"One purchase. Two charges."}).waitFor();
    for (let index = 0; index < 3; index++) await page.getByRole("button", {name:"Next event"}).click();
    await page.locator("#tour-content").getByText("$99.98", {exact:true}).waitFor();
    await checkLayout(2);
    await page.getByRole("button", {name:"Replay scenario"}).click();
    assert.equal(await page.locator("#tour-content").getByText("$99.98", {exact:true}).isVisible(), false);
    await page.getByRole("button", {name:"Back",exact:true}).click();
    await page.getByRole("heading", {name:"What happens when a payment goes wrong?"}).waitFor();
    await next.click();
    await next.click();
    await checkLayout(3);
    await next.click();
    await page.getByRole("button", {name:"Run experiment",exact:true}).click();
    await page.locator("#tour-content").getByText("Confirmed findings", {exact:true}).waitFor();
    assert.ok(await page.locator("#tour-content").getByText("Sequences explored", {exact:true}).isVisible());
    assert.ok(requests.some(url => url.endsWith("/api/demo")));
    await checkLayout(4);
    await page.getByText("Full failure timeline and technical evidence").click();
    await page.locator("#tour-content").getByText("Same notification delivered again", {exact:true}).waitFor();
    await page.getByText("Full failure timeline and technical evidence").click();
    await next.click();
    await checkLayout(5);
    await next.click();
    await checkLayout(6);
    await page.getByRole("button",{name:"Open the full dashboard"}).click();
    for (const id of ["overview","experiments","results","connection","scenarios"]) assert.ok(await page.locator("#"+id).isVisible());
    await page.getByRole("button", {name:"Run custom test"}).click();
    await page.getByText("Run saved.").waitFor();
    await page.getByRole("button", {name:"Help · Walkthrough",exact:true}).click();
    for (let step = 0; step < 5; step++) await next.click();
    await page.getByRole("button", {name:"Explore the interactive demo",exact:true}).click();
    await page.getByRole("heading", {name:"Demo result"}).waitFor({timeout:5000});
    await page.reload();
    assert.equal(await page.locator("#onboarding").isVisible(),false);
    await page.getByRole("button",{name:"Help · Walkthrough",exact:true}).click();
    await page.keyboard.press("Escape");
    assert.equal(await page.locator("#onboarding").isVisible(),false);
    await page.getByRole("button",{name:"Help · Walkthrough",exact:true}).click();
    await page.getByRole("button",{name:"Skip introduction"}).click();
    assert.equal(await page.locator("#onboarding").isVisible(),false);
    await page.getByRole("button",{name:"Help · Walkthrough",exact:true}).click();
    for (let step = 0; step < 5; step++) await page.getByRole("button",{name:"Continue"}).click();
    await page.getByRole("button",{name:"Connect my application",exact:true}).click();
    assert.equal(new URL(page.url()).hash,"#connection");
    await page.getByRole("button",{name:"Help · Walkthrough",exact:true}).click();
    for (let step = 0; step < 5; step++) await page.getByRole("button",{name:"Continue"}).click();
    await page.getByRole("button",{name:"Explore the interactive demo",exact:true}).click();
    assert.equal(new URL(page.url()).hash,"#results");
    await page.getByRole("heading",{name:"Demo result"}).waitFor();
    assert.ok(!requests.some(url => url.includes("api.stripe.com")));
    assert.deepEqual(errors,[]);
  } finally {
    await browser?.close();
    if (server.pid && server.exitCode === null) {
      const stop = new Promise(resolve => server.once("exit",resolve));
      server.kill(); await stop;
    }
    rmSync(work,{recursive:true,force:true});
  }
});
