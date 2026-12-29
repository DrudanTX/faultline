"use strict";

const el = (tag, text, className) => {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
};
const byId = id => document.getElementById(id);
const pretty = value => JSON.stringify(value, null, 2);
const human = name => name.replaceAll("_", " ");
const impacts = {
  event_idempotency: ["One order could ship twice", "The store recorded more than one fulfillment for the same payment notification."],
  no_duplicate_payment: ["A customer could be charged twice", "The provider captured multiple payments for one purchase."],
  amount_consistency: ["A customer could pay the wrong amount", "The captured amount or currency did not match the order."],
  refund_consistency: ["The refund shown to a customer could be wrong", "The store’s refund records did not match the provider’s completed refunds."],
  refund_bounds: ["A refund could exceed the amount paid", "Completed refunds exceeded the amount captured."],
  valid_paid_state: ["A paid order could be treated as unpaid", "The store no longer recorded the order as paid after a successful capture."]
};
const storeNames = {vulnerable: "Store with known bugs", resilient: "Store with safeguards"};
const scenarioInfo = {
  happy: ["Normal payment", "Payment succeeds and confirmation arrives normally.", "A paid order should ship once.", "One captured payment and one fulfillment."],
  decline: ["Payment declined", "The payment provider declines the payment.", "An unpaid order should never ship.", "No successful payment or fulfillment."],
  duplicate: ["Repeated payment notification", "The same confirmation arrives twice.", "A store might ship the same order twice.", "One fulfillment for the same notification and purchase."],
  reorder: ["Notifications arrive out of order", "A recent success arrives before an earlier decline.", "A stale decline could overwrite a successful payment.", "The store keeps the correct paid state."],
  delay: ["Delayed payment notification", "The confirmation is held for several simulated steps.", "The order may wait even after payment.", "The expected outcome after delivery; waiting is pending."],
  lost_delivery: ["Missing payment notification", "One delivery attempt is suppressed, then the store tries to recover.", "Paid orders may never be fulfilled.", "Recovery reconciles the payment and fulfillment records."],
  timeout_before: ["Request lost before payment", "The first request never reaches the provider and the store retries.", "The retry must complete the purchase safely.", "At most one successful payment."],
  timeout_after: ["Payment succeeds, confirmation is lost", "Payment is captured, but the response is lost and the store retries.", "A customer could be charged twice.", "At most one successful payment for the purchase."],
  interrupt: ["Processing interrupted", "Notification handling is interrupted before fulfillment, then recovery runs.", "A paid order could go unfulfilled.", "Payment and fulfillment agree after recovery."],
  refund: ["Refund a payment", "A captured payment is partially or fully refunded.", "Customer and store refund records must agree.", "Refund records match the provider and do not exceed capture."],
  duplicate_refund: ["Repeated refund notification", "The same refund notification arrives again.", "The store could record the same refund twice.", "Each completed provider refund is recorded once."],
  composed: ["Multiple interruptions together", "A response is lost, payment retried, notification delayed and repeated.", "Small incidents can combine into financial or fulfillment errors.", "Payment uniqueness, fulfillment and other applicable business rules."]
};
const suggestedFixes = {
  no_duplicate_payment: "Consider reusing the same unique payment request identifier (idempotency key) for each purchase and check the original payment before retrying. Verify that the creation and retry paths use the same key.",
  event_idempotency: "Consider recording notification IDs and enforcing a unique fulfillment record for each order. Verify that tracking the notification and recording fulfillment cannot become inconsistent.",
  exactly_once_fulfillment: "Consider allowing only one fulfillment per order ID and comparing paid orders with the actual fulfillment records. Check how your database and shipping service handle failures.",
  amount_consistency: "Consider calculating the price on the server and checking the provider's amount and currency against the stored order before fulfilling it.",
  refund_consistency: "Consider tracking provider refund IDs uniquely and reconciling the local refund ledger against completed provider refunds.",
  refund_bounds: "Consider checking the remaining refundable balance against completed provider refunds before allowing another refund.",
  valid_paid_state: "Consider rejecting stale updates that would overwrite a later confirmed payment. Verify your reconciliation and state-transition rules."
};
const statusInfo = {
  pass: ["Passed", "The observed check met its expected result."],
  fail: ["Failed", "The observed check differed from its expected result."],
  unsupported: ["Unsupported", "This check has no supported adapter operation or observation."],
  inconclusive: ["Inconclusive", "The check could not be completed or confirmed."],
  pending: ["Pending", "The expected outcome may still occur after delivery or recovery."],
  skipped: ["Not verified", "The check was skipped or could not be verified."]
};
const checkNames = {
  configuration: "Configuration file", operator_authorization: "Local test authorization",
  isolated_local_target: "Isolated local application", webhook_route: "Payment notification endpoint",
  test_signing_secret: "Private test signing secret", adapter_shape: "Application adapter setup",
  sandbox_configuration: "Stripe sandbox configuration", connection: "Connection to application",
  webhook_acceptance: "Accepts payment notification", repeat_webhook_acceptance: "Accepts repeated notification",
  read_payment: "Stored payment matches expected payment", read_order: "Order is marked paid",
  read_fulfillments: "Order is fulfilled once", read_refunds: "Recorded refund balance",
  recovery: "Recovery after interruption", refund_execution: "Execute a refund", concurrent_delivery: "Simultaneous notifications",
  execution: "Complete local test", worker: "Complete test process"
};
const actionLabels = {
  order: "Create an order", charge: "Request payment", deliver: "Deliver notification", decline: "Payment declined",
  duplicate: "Repeat notification", reorder: "Deliver newest notification first", delay: "Delay notification", drop: "Suppress notification",
  timeout_before: "Request lost before payment", timeout_after: "Confirmation lost after payment", interrupt: "Interrupt processing",
  refund: "Request refund", reconcile: "Reconcile payment records", inspect: "Inspect state"
};
const money = (amount, currency = "usd") => new Intl.NumberFormat("en-US", {style: "currency", currency: currency.toUpperCase()}).format(amount / 100);
const publicDemo = document.body.dataset.mode === "public-demo";
let selection = 0;
function showView(name, updateHash = true) {
  const screens = [...document.querySelectorAll("[data-screen]")];
  if (!screens.some(screen => screen.dataset.screen === name)) name = "overview";
  const section = screens.find(screen => screen.dataset.screen === name);
  for (const button of document.querySelectorAll(".rail [data-view]")) {
    if (button.dataset.view === name) {
      button.setAttribute("aria-current", "page");
      byId("breadcrumb").textContent = button.textContent.trim();
    } else button.removeAttribute("aria-current");
  }
  if (updateHash && location.hash !== "#" + name) history.pushState(null, "", "#" + name);
  if (updateHash || location.hash) {
    if (name === "overview") window.scrollTo(0, 0);
    else section.scrollIntoView({block: "start"});
  }
}
document.addEventListener("click", event => {
  const button = event.target.closest("[data-view]");
  if (button) {
    setStatus(byId("status"), "");
    setStatus(byId("copy-status"), "");
    showView(button.dataset.view);
  }
});
window.addEventListener("popstate", () => showView(location.hash.slice(1), false));
showView(location.hash.slice(1), false);

function impact(outcome) {
  if (outcome.id === "exactly_once_fulfillment") {
    if (outcome.expected === 0) return ["An unpaid order could ship", "The store recorded fulfillment without a captured payment."];
    if (outcome.observed === 0) return ["A paid order could go unfulfilled", "The store did not record fulfillment after recovery."];
    return ["One order could ship twice", "The store recorded more than one fulfillment for a paid order."];
  }
  return impacts[outcome.id] ?? ["Payment records disagree", "The observed run did not meet the expected outcome."];
}

async function api(path, options) {
  let response;
  try { response = await fetch(path, options); }
  catch {
    throw new Error(publicDemo ? "Could not reach the public demo. Check your connection and retry." :
      "Could not reach Faultline. Check that the local dashboard server is running, then retry.");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const message = response.status === 409 ? "Another test is running. Wait for it to finish and try again." :
      response.status === 404 && path.startsWith("/api/integration") ? "No application is connected to this dashboard. Start the dashboard with the project command in step 4." :
      response.status === 422 ? "Check your test settings. The fault limit must fit within the maximum sequence length." :
      typeof body.detail === "string" ? body.detail : "The request could not be completed. Try again.";
    const error = new Error(message);
    error.httpStatus = response.status;
    throw error;
  }
  return response.json();
}

function detailSection(title, ...children) {
  const details = el("details");
  details.append(el("summary", title), ...children);
  return details;
}

function setStatus(element, message, error = false) {
  element.textContent = message;
  element.classList.toggle("status-error", error);
}

function commandBlock(command, label) {
  const wrapper = el("div", undefined, "command");
  const button = el("button", "Copy", "copy");
  button.type = "button";
  button.dataset.copy = command;
  button.setAttribute("aria-label", "Copy " + label);
  wrapper.append(el("code", command), button);
  return wrapper;
}

function focusSection(section) {
  section.tabIndex = -1;
  section.focus({preventScroll: true});
  section.scrollIntoView({block: "start"});
}

function disclose(title, value) {
  const details = el("details");
  details.append(el("summary", title), el("pre", typeof value === "string" ? value : pretty(value)));
  return details;
}

function link(title, path) {
  const anchor = el("a", title);
  anchor.href = path;
  return anchor;
}

function trace(nodes, primaryInvariant) {
  const root = el("div");
  const box = el("div", undefined, "graph-shell");
  const graph = el("div", undefined, "graph");
  const detail = el("p", "Select a step to inspect what happened.", "trace-detail");
  const technical = disclose("Selected trace node (JSON)", "Select a step first.");
  const ordered = new Map();
  const columns = new Map();
  const edges = [];
  const canvas = el("canvas");
  graph.append(canvas);
  box.append(graph);
  root.append(el("p", "Arrows show causal dependencies. Red nodes indicate interruptions. Scroll to follow the sequence.", "hint"), box, detail, technical);
  for (const node of nodes) {
    const parents = node.parents.map(id => ordered.get(id)).filter(Boolean);
    const depth = parents.length ? Math.max(...parents.map(parent => parent.depth)) + 1 : 0;
    const row = columns.get(depth) || 0;
    columns.set(depth, row + 1);
    const x = 16 + depth * 184;
    const y = 16 + row * 72;
    const button = el("button", node.label ?? node.operation, "node");
    button.style.left = x + "px";
    button.style.top = y + "px";
    button.style.whiteSpace = "pre-line";
    button.dataset.component = node.component;
    button.setAttribute("aria-pressed", "false");
    ordered.set(node.id, {node, button, depth, x, y});
    graph.append(button);
    parents.forEach(parent => edges.push({
      fromX: parent.x + 156, fromY: parent.y + 28, toX: x, toY: y + 28,
      fault: parent.node.component === "fault" || node.component === "fault"
    }));
    button.addEventListener("click", () => {
      for (const entry of ordered.values()) {
        entry.button.setAttribute("aria-pressed", String(entry.node.id === node.id));
        entry.button.classList.toggle("related", node.parents.includes(entry.node.id));
      }
      detail.textContent = node.description ?? node.operation;
      technical.querySelector("pre").textContent = pretty(node);
    });
  }
  const width = 16 + 184 * columns.size;
  const height = 16 + 72 * Math.max(1, ...columns.values());
  graph.style.width = width + "px";
  graph.style.height = height + "px";
  const scale = window.devicePixelRatio || 1;
  canvas.width = width * scale;
  canvas.height = height * scale;
  canvas.style.width = width + "px";
  canvas.style.height = height + "px";
  const context = canvas.getContext("2d");
  context.scale(scale, scale);
  const colors = getComputedStyle(document.body);
  for (const {fromX, fromY, toX, toY, fault} of edges) {
    context.strokeStyle = colors.getPropertyValue(fault ? "--fault" : "--muted").trim();
    context.lineWidth = fault ? 2 : 1;
    const middle = (fromX + toX) / 2;
    context.beginPath();
    context.moveTo(fromX, fromY);
    context.bezierCurveTo(middle, fromY, middle, toY, toX, toY);
    context.stroke();
    context.beginPath();
    context.moveTo(toX - 6, toY - 3);
    context.lineTo(toX, toY);
    context.lineTo(toX - 6, toY + 3);
    context.stroke();
  }
  const evidence = JSON.stringify(primaryInvariant.evidence);
  for (const entry of ordered.values()) {
    if (Object.values(entry.node.evidence).some(value =>
      typeof value === "string" && evidence.includes(JSON.stringify(value)))) entry.button.classList.add("related");
  }
  return root;
}

function causalSteps(nodes, outcome) {
  const isFulfillment = ["event_idempotency", "exactly_once_fulfillment"].includes(outcome.id);
  const kept = new Set();
  const eventDeliveries = new Set();
  // Replace hidden dispatch steps with their visible causal predecessors.
  const frontier = new Map();
  return nodes.flatMap(node => {
    const parents = [...new Set(node.parents.flatMap(parent => frontier.get(parent) ?? []))];
    if ((isFulfillment && node.operation === "record processed") ||
        (isFulfillment && node.operation === "record status") ||
        (node.component === "runner" && ["charge", "deliver", "inspect"].includes(node.operation))) {
      frontier.set(node.id, parents);
      return [];
    }
    frontier.set(node.id, [node.id]);
    let label = human(node.operation);
    let description = label;
    if (node.operation === "payment.succeeded") {
      label = "Payment captured";
      description = "The provider captured payment and emitted event " + node.evidence.event + ".";
    } else if (node.operation === "duplicate") {
      label = "Fault: repeat delivery";
      description = "Faultline scheduled another delivery of the same provider event.";
    } else if (node.operation === "deliver event") {
      const event = node.evidence.event;
      label = eventDeliveries.has(event) ? "Same event delivered again" : "Event delivered";
      eventDeliveries.add(event);
      description = label + " (" + event + ", " + node.evidence.delivery + ").";
    } else if (node.operation === "record fulfilled") {
      label = node.evidence.after.length > 1 ? "Extra fulfillment recorded" : "Fulfillment recorded";
      description = "The merchant’s fulfillment count went from " + node.evidence.before.length +
        " to " + node.evidence.after.length + ".";
    } else if (node.operation === "order") {
      label = "Order created";
    }
    kept.add(node.id);
    return [{...node, parents: parents.filter(parent => kept.has(parent)), label, description}];
  });
}

function chronologicalTimeline(run, outcome) {
  const list = el("ol", undefined, "timeline");
  const delivered = new Set();
  const currency = run.observations?.merchant?.currency ?? "usd";
  for (const node of run.trace) {
    const {operation, component, evidence} = node;
    let actor = component === "provider" || component === "delivery" ? "Stripe (simulated)" :
      component === "fault" ? "Test interruption" : "Store application";
    let title = actionLabels[operation] ?? human(operation);
    let detail = "Faultline recorded this step in the simulated execution.";
    if (["record processed", "inspect", "deliver"].includes(operation)) continue;
    if (operation === "order") {
      actor = "Customer / order";
      title = "Order created";
      detail = "The simulated customer has an order worth " + money(run.amount, currency) + ".";
    } else if (operation === "charge") {
      title = "Store requests payment";
      detail = "The store asks the simulated provider to process the order.";
    } else if (operation === "payment.succeeded") {
      title = "Payment captured";
      detail = "The simulated provider captured " + money(evidence.amount, currency) + " and created a confirmation notification.";
    } else if (operation === "payment.failed") {
      title = "Payment declined";
      detail = "The simulated provider reported that payment failed.";
    } else if (operation === "refund.succeeded") {
      title = "Refund completed";
      detail = "The simulated provider completed a refund of " + money(evidence.amount, currency) + ".";
    } else if (operation === "deliver event") {
      const repeated = delivered.has(evidence.event);
      delivered.add(evidence.event);
      title = repeated ? "Same notification delivered again" : "Payment or refund notification delivered";
      detail = repeated ? "The store receives another delivery of the exact same notification." : "The simulated provider's notification reaches the store.";
    } else if (operation === "record fulfilled") {
      title = evidence.after.length > 1 ? "Extra fulfillment recorded" : "Fulfillment recorded";
      detail = "The store's recorded fulfillment count changes from " + evidence.before.length + " to " + evidence.after.length + ".";
    } else if (operation === "record status") {
      title = "Order status changes";
      detail = "The store changes the order status from " + evidence.before + " to " + evidence.after + ".";
    } else if (operation === "record refund_records") {
      title = "Refund record changes";
      detail = "The store's refund record count changes from " + evidence.before.length + " to " + evidence.after.length + ".";
    } else if (operation === "reconcile") {
      title = "Store checks payment records again";
      detail = "The application attempts to reconcile its records with provider facts.";
    } else if (operation === "suppressed attempt") {
      detail = "Faultline suppressed this notification delivery attempt.";
    } else if (operation === "refund") {
      detail = "The store requests a refund against its captured payment.";
    } else if (operation === "timeout_after") {
      detail = "The test suppresses the store's response after the provider executes the payment request.";
    } else if (operation === "timeout_before") {
      detail = "The test suppresses the request before it reaches the provider.";
    } else if (operation === "duplicate") {
      detail = "The test schedules another delivery of a previously delivered notification.";
    } else if (operation === "delay") {
      detail = "The test postpones delivery of the queued notification.";
    } else if (operation === "reorder") {
      detail = "The test selects the newest queued notification before earlier ones.";
    } else if (operation === "drop") {
      detail = "The test suppresses a queued delivery attempt.";
    } else if (operation === "interrupt") {
      detail = "The test interrupts the application's payment-notification handling before fulfillment.";
    } else if (scenarioInfo[operation]) {
      detail = scenarioInfo[operation][1];
    } else if (component === "fault") {
      detail = "An interruption was introduced at this point in the simulated execution.";
    }
    const row = el("li");
    row.dataset.severity = component === "fault" || (operation === "record fulfilled" && evidence.after.length > 1) ? "fault" : "normal";
    const body = el("div");
    const label = el("div", title, "timeline-label");
    label.title = operation;
    body.append(label, el("p", detail, "timeline-description"));
    row.append(el("span", actor, "timeline-role"), body);
    list.append(row);
  }
  const ending = el("div", undefined, "issue-ending");
  ending.append(el("strong", "Resulting issue"), el("p", impact(outcome)[1]));
  const wrapper = el("div");
  wrapper.append(list, ending);
  return wrapper;
}

function outcomeText(outcome) {
  const {id, expected, observed} = outcome;
  if (id === "event_idempotency") return `Expected ${expected} fulfillment per notification; observed ${observed}.`;
  if (id === "exactly_once_fulfillment") return `Expected ${expected} order fulfillments; observed ${observed}.`;
  if (id === "no_duplicate_payment") return `Expected ${expected} successful payment; observed ${observed}.`;
  if (id === "valid_paid_state") return `Expected order status: ${expected}. Recorded status: ${observed}.`;
  if (id === "amount_consistency") return "Expected captures: " + expected.map(([amount, currency]) => money(amount, currency)).join(", ") + ". Actual: " + observed.map(([amount, currency]) => money(amount, currency)).join(", ") + ".";
  if (id === "refund_consistency") {
    const total = records => money(records.reduce((sum, [, amount]) => sum + amount, 0));
    return `Expected ${expected.length} refund records totaling ${total(expected)}; observed ${observed.length} totaling ${total(observed)}.`;
  }
  if (id === "refund_bounds") return `Expected no payments with excessive refunds; observed ${observed.length}.`;
  return "Expected and observed values differ; see the technical details.";
}

function outcomeVisual(cases) {
  const root = el("div", undefined, "outcome-grid");
  for (const [target, value] of Object.entries(cases)) {
    const card = el("div", undefined, "outcome-card");
    card.append(el("h3", storeNames[target] ?? human(target)));
    for (const [id, label] of [["no_duplicate_payment", "Captured payments"], ["exactly_once_fulfillment", "Fulfillments"]]) {
      const row = value.invariants.find(item => item.id === id);
      if (!row) continue;
      const line = el("div", undefined, "outcome-line");
      const numbers = el("div", undefined, "outcome-numbers");
      numbers.append(el("strong", row.observed, row.status === "fail" ? "fact" : ""), el("span", " / " + row.expected + " expected" + (row.status === "pending" ? " · pending" : "")));
      const bar = el("div", undefined, "outcome-bar");
      const fill = el("span", undefined, row.status === "fail" ? "bad" : "");
      const expected = Number(row.expected), observed = Number(row.observed);
      const max = Math.max(1, ...Object.values(cases).flatMap(entry => {
        const result = entry.invariants.find(item => item.id === id);
        return result ? [Number(result.expected), Number(result.observed)] : [];
      }));
      fill.style.width = 100 * observed / max + "%";
      const marker = el("i"); marker.style.left = 100 * expected / max + "%";
      bar.append(fill, marker);
      line.append(el("span", label), numbers, bar);
      card.append(line);
    }
    const captures = value.invariants.find(item => item.id === "no_duplicate_payment");
    const currency = value.observations?.merchant?.currency ?? "usd";
    const captured = value.observations?.payments?.filter(payment => payment.status === "succeeded");
    if (captures && Array.isArray(captured) && captured.every(payment => payment.currency === currency)) {
      const expected = value.amount * captures.expected;
      const actual = captured.reduce((total, payment) => total + payment.amount, 0);
      const total = el("div", undefined, "amount-comparison");
      total.append(el("span", "Captured total"), el("strong", money(actual, currency), actual !== expected ? "fact" : ""), el("small", money(expected, currency) + " expected"));
      card.append(total);
    }
    root.append(card);
  }
  return root;
}

function outcomeTable(cases) {
  const table = el("table", undefined, "comparison");
  const header = table.createTHead().insertRow();
  for (const title of ["Sample store", "Captured payments", "Expected fulfillments", "Actual fulfillments", "Expected captured total", "Actual captured total"]) {
    const cell = el("th", title);
    cell.scope = "col";
    header.append(cell);
  }
  const body = table.createTBody();
  for (const [target, value] of Object.entries(cases)) {
    const captures = value.invariants.find(row => row.id === "no_duplicate_payment");
    const fulfillment = value.invariants.find(row => row.id === "exactly_once_fulfillment");
    const row = body.insertRow();
    const label = el("th", storeNames[target] ?? human(target));
    label.scope = "row";
    label.title = target + " merchant fixture";
    const currency = value.observations?.merchant?.currency ?? "usd";
    const captured = value.observations?.payments?.filter(payment => payment.status === "succeeded");
    const supported = Array.isArray(captured) && captured.every(payment => payment.currency === currency);
    const expectedTotal = supported ? value.amount * captures.expected : null;
    const actualTotal = supported ? captured.reduce((total, payment) => total + payment.amount, 0) : null;
    row.append(label,
      el("td", captures.observed + " actual / " + captures.expected + " expected", captures.status === "fail" ? "fact" : ""),
      el("td", fulfillment.expected),
      el("td", String(fulfillment.observed) + (fulfillment.status === "pending" ? " (pending)" : ""),
        fulfillment.status === "fail" ? "fact" : ""),
      el("td", expectedTotal === null ? "Unavailable" : money(expectedTotal, currency)),
      el("td", actualTotal === null ? "Unavailable" : money(actualTotal, currency),
        actualTotal !== null && actualTotal !== expectedTotal ? "fact" : ""));
  }
  const scroll = el("div", undefined, "table-scroll");
  scroll.append(table);
  return scroll;
}

function sandboxEvidence(finding) {
  const section = el("details", undefined, "technical");
  const status = el("p", "Open this section to check whether this finding has genuine Stripe test evidence.", "status");
  status.setAttribute("role", "status");
  const evidence = el("div");
  const refresh = el("button", "Refresh sandbox results");
  const summary = el("summary", "Genuine Stripe sandbox verification · Checking saved evidence");
  section.append(summary, status, evidence, refresh);
  const labels = {
    sandbox_verified: "Verified in Stripe sandbox. This selected failure was reproduced using Stripe test records.",
    not_reproduced_in_sandbox: "Not reproduced in Stripe sandbox. The selected simulation failure was not confirmed by this verification.",
    awaiting_authenticated_event: "Pending. Waiting for an authenticated Stripe test notification.",
    unsupported: "Unsupported. This failure sequence cannot currently be verified in Stripe sandbox.",
    inconclusive: "Inconclusive. The Stripe verification did not establish the expected outcome.",
    blocked: "Blocked. The sandbox workflow could not proceed."
  };
  const shortLabels = {sandbox_verified: "Verified", not_reproduced_in_sandbox: "Not reproduced",
    awaiting_authenticated_event: "Pending", unsupported: "Unsupported", inconclusive: "Inconclusive", blocked: "Blocked"};
  async function load() {
    refresh.disabled = true;
    setStatus(status, "Checking saved Stripe sandbox evidence…");
    try {
      const result = await api("/api/failures/" + finding.id + "/sandbox");
      summary.textContent = "Genuine Stripe sandbox verification · " + (result ? (shortLabels[result.status] ?? "See status") : "Not recorded");
      setStatus(status, result ? (labels[result.status] ?? "Saved sandbox status: " + human(result.status)) +
        (result.reason ? " " + result.reason : "") : "No Stripe sandbox verification recorded for this finding. The results above come from local simulation.");
      evidence.replaceChildren();
      if (!result) return;
      if (result.cases) {
        for (const [target, data] of Object.entries(result.cases)) {
          if (typeof data.capture_count !== "number") continue;
          let summary = (storeNames[target] ?? human(target)) + ": " + data.capture_count + " independently verified Stripe captures.";
          const records = data.provider_records;
          if (Array.isArray(records) && records.length === data.capture_count && records.length > 0 && typeof result.expected_amount === "number" && records.every(record => record.currency === records[0].currency && typeof record.amount === "number")) {
            const total = records.reduce((sum, record) => sum + record.amount, 0);
            summary += " Expected one " + money(result.expected_amount, records[0].currency) + " payment; captured " + money(total, records[0].currency) + " total.";
          }
          evidence.append(el("p", summary));
        }
      } else if (typeof result.fulfillment_count === "number") {
        evidence.append(el("p", "A genuine Stripe test notification was replayed inside the sample application. Recorded fulfillments: " + result.fulfillment_count + " (expected one for a paid order)."));
        if (typeof result.captured === "number" && result.currency) evidence.append(el("p", "Stripe test payment captured: " + money(result.captured, result.currency) + "."));
      }
      if (typeof result.requests_used === "number" && Array.isArray(result.authenticated_events)) {
        evidence.append(el("p", result.requests_used + " Stripe requests · " + result.authenticated_events.length + " authenticated notifications received"));
      }
      evidence.append(disclose("Stripe records and execution trace (JSON)", result));
    } catch (error) {
      summary.textContent = "Genuine Stripe sandbox verification · Could not load";
      setStatus(status, error.message, true);
    } finally {
      refresh.disabled = false;
    }
  }
  refresh.addEventListener("click", load);
  load(); // Read saved local evidence only; this endpoint never calls Stripe.
  return section;
}

function schedules(finding) {
  const wrapper = el("div", undefined, "schedules");
  for (const [title, actions] of [["Original", finding.original.actions], ["Minimized", finding.minimized.actions]]) {
    const group = el("div");
    const list = el("ol");
    actions.forEach((action, i) => {
      const item = el("li");
      item.append(title === "Original" && finding.removed_indices.includes(i) ? el("del", action) : action);
      list.append(item);
    });
    group.append(el("h3", title + " · " + actions.length), list);
    wrapper.append(group);
  }
  return wrapper;
}

function showFailure(finding, demoComparison) {
  const panel = byId("finding");
  const run = finding.minimized;
  const outcome = run.invariants.find(row => row.id === finding.invariant);
  const attempts = el("p", finding.attempts + " minimization attempts" +
    (finding.minimization_budget_exhausted ? " · budget reached" : ""));
  const command = commandBlock(publicDemo ? "faultline demo" : "faultline reproduce " + finding.id, "replay command");
  const [title, consequence] = impact(outcome);
  const comparisons = el("div");
  const comparisonEvidence = el("div");
  function showComparison(cases) {
    comparisons.replaceChildren(outcomeVisual(cases), detailSection("Detailed outcome comparison", outcomeTable(cases)));
    if (Object.keys(cases).length < 2) return;
    comparisonEvidence.replaceChildren(disclose("Compared invariant results",
      Object.fromEntries(Object.entries(cases).map(([target, value]) => [
        target, value.invariants.find(row => row.id === finding.invariant)
      ]))));
  }
  const cases = {[run.target]: run};
  if (demoComparison) cases.resilient = demoComparison;
  showComparison(cases);
  const compare = el("button", "Compare both sample stores");
  const regression = link("Download generated regression test (pytest)", "/api/failures/" + finding.id + "/regression");
  const tools = el("div", undefined, "toolbar");
  if (!demoComparison && !publicDemo) tools.append(compare);

  compare.addEventListener("click", async () => {
    compare.disabled = true;
    try {
      const cases = await api("/api/failures/" + finding.id + "/compare");
      showComparison(cases);
    } catch (error) {
      comparisons.replaceChildren(outcomeTable(cases), el("p", error.message, "fact"));
    } finally {
      compare.disabled = false;
    }
  });
  const technical = el("details", undefined, "technical");
  technical.append(el("summary", "Technical evidence"),
    detailSection("Causal execution graph", trace(causalSteps(run.trace, outcome), outcome)),
    disclose("Provider and merchant records (JSON)", run.observations),
    disclose("Detailed invariant results", run.invariants),
    comparisonEvidence,
    disclose("Full causal trace (JSON)", run.trace),
    el("h3", publicDemo ? "Run this demo locally" : "Replay command"), command);
  if (!publicDemo) technical.append(regression);
  const count = finding.original.actions.length + " → " + run.actions.length + " steps after minimization";
  const minimized = el("details");
  minimized.append(el("summary", count), schedules(finding), attempts);
  panel.hidden = false;
  const findingTitle = el("h2", title, "finding-title");
  findingTitle.id = "finding-title";
  panel.setAttribute("aria-labelledby", findingTitle.id);
  panel.replaceChildren(el("p", "Confirmed simulated failure", "run-label"), findingTitle, el("p", consequence),
    el("h3", "Expected vs. actual outcomes"), el("p", outcomeText(outcome)),
    el("p", "Fulfillment means the store records that it has delivered or shipped an order. These counts represent simulated records.", "hint"), comparisons, tools,
    el("h3", "What happened, step by step"), chronologicalTimeline(run, outcome),
    el("h3", "What to investigate"), el("p", outcome.id === "exactly_once_fulfillment" && outcome.expected === 0 ? "Consider checking that the provider confirms successful payment and the order matches before recording fulfillment." : suggestedFixes[outcome.id] ?? "Review the recorded payment and application state against the expected outcome."),
    el("p", "These are possible approaches. Confirm a fix against your application's actual behavior and regression tests.", "hint"),
    minimized, ...(publicDemo ? [] : [sandboxEvidence(finding)]), technical);
}

function showRun(run) {
  const summary = byId("summary");
  const metrics = el("div", undefined, "metrics");
  for (const [label, value] of [
    ["Sequences tested", run.summary.paths], ["Unique states", run.summary.states],
    ["States pruned", run.summary.pruned], [publicDemo ? "Findings" : "Saved findings", run.findings.length]
  ]) {
    const metric = el("div", undefined, "metric");
    metric.append(el("strong", value), label);
    metrics.append(metric);
  }
  const choices = el("div", undefined, "finding-list");
  const toolbar = el("div", undefined, "toolbar");
  if (publicDemo) toolbar.append(link("View simulation report (JSON)", "/api/demo"));
  else toolbar.append(link("Export JSON", "/api/reports/" + run.id),
    link("HTML report", "/api/reports/" + run.id + "?format=html"));
  const info = (storeNames[run.target] ?? human(run.target)) + " · " + human(run.algorithm) + " · seed " + run.seed + " · " +
    human(run.summary.reason);
  const details = el("details");
  details.append(el("summary", "Run details and exports"), el("p", info),
    el("p", "A path is one sequence of operations. Breadth-first exploration tries shorter sequences first; seeded random exploration makes reproducible choices."),
    disclose("Exploration configuration (JSON)", {algorithm: run.algorithm, seed: run.seed, budget: run.budget, summary: run.summary}), toolbar);
  const resultTitle = el("h2", run.comparison ? "Demo result" : "Run results");
  resultTitle.id = "results-title";
  summary.classList.remove("empty-state");
  summary.replaceChildren(resultTitle,
    el("p", (publicDemo ? "Public synthetic simulation" : "Local simulation") + " · " + (storeNames[run.target] ?? human(run.target))),
    el("p", run.findings.length ? "Faultline found " + run.findings.length + (run.findings.length === 1 ? " reproducible failure." : " reproducible failures.") + (run.findings.length > 1 ? " Select a finding to inspect it." : "") : "No failures were observed within this test budget. Other sequences may still reveal issues."), metrics, details);
  byId("finding").hidden = true;
  if (!run.findings.length) {
    summary.append(el("h3", "No failures observed within this run’s limits"));
    return;
  }
  const buttons = run.findings.map(finding => {
    const outcome = finding.minimized.invariants.find(row => row.id === finding.invariant);
    const button = el("button", impact(outcome)[0] + " · " + (actionLabels[finding.minimized.actions.at(-1)] ?? human(finding.minimized.actions.at(-1))));
    button.title = human(finding.invariant);
    button.append(el("small", human(finding.invariant) + " · " + finding.minimized.actions.length + " steps", "run-id"));
    button.type = "button";
    button.addEventListener("click", () => {
      for (const choice of choices.children) choice.setAttribute("aria-pressed", String(choice === button));
      showFailure(finding, run.comparison);
    });
    return button;
  });
  choices.append(...buttons);
  if (buttons.length > 1) summary.append(el("h3", "Confirmed findings"), choices);
  buttons[0].click();
}

function resultMessage(title, message, error = false) {
  byId("finding").hidden = true;
  const heading = el("h2", title);
  heading.id = "results-title";
  byId("summary").replaceChildren(heading, el("p", message, error ? "status-error" : "pending-message"));
  setStatus(byId("status"), message, error);
}

let historyRequest = 0;
async function showHistory(autoOpen = false) {
  const history = byId("history");
  const warning = byId("history-error");
  const requestId = ++historyRequest;
  let rows;
  try {
    rows = await api("/api/runs");
  } catch {
    if (requestId !== historyRequest) return;
    if (autoOpen) history.replaceChildren();
    warning.textContent = "Could not refresh saved runs. Reload the page to retry.";
    warning.hidden = false;
    return;
  }
  if (requestId !== historyRequest) return;
  warning.hidden = true;
  history.replaceChildren();
  const metrics = byId("overview-metrics");
  metrics.replaceChildren(...[["Recent saved runs", rows.length], ["Sequences in recent runs", rows.reduce((sum, row) => sum + row.summary.paths, 0)], ["Findings in recent runs", rows.reduce((sum, row) => sum + row.findings.length, 0)]].map(([label, value]) => {
    const item = el("div", undefined, "metric"); item.append(el("strong", value), label); return item;
  }));
  if (!rows.length) history.append(el("p", "No saved tests yet. Try the demo to create one.", "hint"));
  for (const row of rows) {
    const button = el("button", (storeNames[row.target] ?? human(row.target)) + " · " + row.findings.length + (row.findings.length === 1 ? " finding" : " findings"));
    const timestamp = new Date(row.created_at);
    const date = Number.isNaN(timestamp.getTime()) ? "" : timestamp.toLocaleString() + " · ";
    button.append(el("small", date + row.id.slice(0, 8), "run-id"));
    button.title = row.id;
    button.addEventListener("click", async event => {
      if (event.isTrusted) showView("results");
      const request = ++selection;
      history.querySelectorAll("button").forEach(item => item.setAttribute("aria-pressed", String(item === button)));
      if (event.isTrusted || location.hash === "#results") resultMessage("Loading saved test…", "Retrieving saved evidence.");
      try {
        const data = await api("/api/runs/" + row.id);
        if (selection === request) { showRun(data); if (event.isTrusted || location.hash === "#results") setStatus(byId("status"), "Saved test loaded."); }
      } catch (error) {
        if (selection === request) {
          button.setAttribute("aria-pressed", "false");
          resultMessage("Saved test could not load", error.message, true);
        }
      }
    });
    history.append(button);
  }
  if (autoOpen && rows.length && selection === 0) history.firstChild.click();
}

async function fetchDemo() {
  return publicDemo ? api("/api/demo") : api("/api/demo", {
    method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify({})
  });
}

async function launch(path, payload, pending) {
  const status = byId("status");
  const request = ++selection;
  const buttons = [byId("demo"), byId("explore").querySelector("button")];
  buttons.forEach(button => { button.disabled = true; });
  showView("results");
  resultMessage("Running experiment…", pending);
  byId("summary").setAttribute("aria-busy", "true");
  try {
    const run = path === "/api/demo" ? await fetchDemo() : await api(path, {
      method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify(payload)
    });
    if (selection === request) {
      showRun(run);
      focusSection(byId("summary"));
      setStatus(status, run.comparison ? "Demo complete. Comparison saved." : "Run saved.");
    }
    void showHistory();
  } catch (error) {
    if (selection === request) resultMessage("Experiment could not complete", error.message, true);
  } finally {
    byId("summary").removeAttribute("aria-busy");
    buttons.forEach(button => { button.disabled = false; });
  }
}

if (publicDemo) {
  byId("demo").addEventListener("click", async () => {
    const button = byId("demo");
    button.disabled = true;
    showView("results");
    const request = ++selection;
    resultMessage("Running sample simulation…", "Exploring and comparing sample stores.");
    byId("summary").setAttribute("aria-busy", "true");
    try {
      const run = await fetchDemo();
      if (selection !== request) return;
      showRun(run);
      setStatus(byId("status"), "Sample simulation complete. Comparison ready.");
      focusSection(byId("summary"));
    } catch (error) {
      if (selection === request) resultMessage("Demo could not load", "Return to Overview and try again in a moment.", true);
    } finally {
      byId("summary").removeAttribute("aria-busy");
      button.disabled = false;
    }
  });
} else {
byId("demo").addEventListener("click", () =>
  launch("/api/demo", {}, "Trying payment interruptions, shortening a failing sequence, and comparing the two stores…"));

const depthInput = byId("explore").elements.namedItem("depth");
const faultInput = byId("explore").elements.namedItem("faults");
function updateFaultLimit() {
  if (!depthInput.validity.valid) return;
  faultInput.max = depthInput.value;
  if (faultInput.valueAsNumber > depthInput.valueAsNumber) faultInput.value = depthInput.value;
}
depthInput.addEventListener("change", updateFaultLimit);
updateFaultLimit();

byId("explore").addEventListener("submit", event => {
  event.preventDefault();
  const data = new FormData(event.currentTarget);
  launch("/api/explorations", {
    target: data.get("target"), algorithm: data.get("algorithm"),
    seed: Number(data.get("seed")), depth: Number(data.get("depth")),
    paths: Number(data.get("paths")), faults: Number(data.get("faults")),
    enabled_faults: data.has("duplicatesOnly") ? ["duplicate"] : null
  }, "Trying payment sequences within your selected limits…");
});

void showHistory(true);

}
const integrationCheck = byId("connection-check");
const integrationRun = byId("integration-run");
const integrationDiscover = byId("integration-discover");
const integrationResult = byId("integration-result");

function describeCheck(row) {
  const key = String(row.status).toLowerCase();
  const [label, explanation] = statusInfo[key] ?? ["Unknown", "The returned status is not recognized."];
  const item = el("li");
  const state = el("span", label, "check-state");
  state.dataset.status = key;
  const body = el("div");
  const name = el("strong", checkNames[row.check] ?? human(row.check));
  name.title = row.check;
  const stage = row.stage ? (row.stage === "repeat_webhook_acceptance" ? "After repeated notification. " : "After first notification. ") : "";
  body.append(name, el("p", stage + (key === "pass" ? "" : explanation) + (row.detail ? " " + row.detail : ""), "check-description"));
  item.append(state, body);
  return item;
}

function checkList(rows) {
  const list = el("ul", undefined, "check-list");
  list.append(...rows.map(describeCheck));
  return list;
}

const repairHints = {
  configuration: "Review faultline.yaml and run faultline init for an isolated local project.",
  operator_authorization: "Check that the operator explicitly authorized the local test instance.",
  isolated_local_target: "Check the loopback health route and the isolated test-mode marker.",
  webhook_route: "Check the configured notification route and POST method.",
  test_signing_secret: "Verify both processes use the same private test signing secret, without sharing its value.",
  adapter_shape: "Review the trusted Python adapter and supported hook signatures.",
  sandbox_configuration: "Check sandbox-only configuration and explicit opt-in locally.",
  connection: "Check the configured loopback address, running test instance and local networking.",
  webhook_acceptance: "Review webhook signature verification, event parsing and handler response codes.",
  repeat_webhook_acceptance: "Review handling of the same event ID delivered repeatedly and ensure it is safe to acknowledge.",
  read_payment: "Compare the stored payment amount, currency, identifier and status against the synthetic provider expectation.",
  read_order: "Review the order-state transition after a successful notification.",
  read_fulfillments: "Review the fulfillment side effect and its uniqueness by order ID.",
  read_refunds: "Review the recorded refund balance against expected provider facts.",
  payment_record_consistency: "Review payment persistence and the adapter's read-only probe.",
  execution: "Check the test instance, adapter errors, request budget and scoped cleanup locally.",
  worker: "Check the local worker, adapter execution time and scoped cleanup locally.",
  discovery: "Check explicit authorization, full simulation mode, declared operations and verified scoped reset.",
  request: "Check local dashboard availability, start it with faultline dashboard --project . from the app directory, and verify that no other experiment is running."
};

function safeRepairValue(value) {
  if (typeof value === "boolean" || (Number.isSafeInteger(value) && Math.abs(value) <= 1000000)) return String(value);
  if (["paid", "pending", "awaiting_event", "failed", "succeeded", "other", "other status", "invalid count"].includes(value)) return value;
  return "unavailable";
}

function repairContext(data, action) {
  const status = data.connection ?? data;
  const rows = [...(status.checks ?? []), ...(data.results ?? [])];
  const actionable = rows.filter(row => ["fail", "inconclusive", "skipped"].includes(String(row.status).toLowerCase()));
  if (!actionable.length && !data.findings?.length) return null;
  const lines = ["Help diagnose and fix these Faultline connected-application findings.",
    "Use the application's source and local tests to establish the root cause. Suggest targeted changes and a regression test. Preserve webhook signature verification, sandbox-only credentials, local isolation, request limits and scoped reset. Never use live payments or expose secrets.",
    "", "Faultline run: " + ({check: "connection validation", test: "fixed notification checks", discover: "bounded automated discovery"}[action] ?? "connected application check")];
  if (["fastapi", "flask", "django", "other"].includes(status.framework)) lines.push("Framework: " + status.framework);
  if (["simulation", "sandbox"].includes(status.mode)) lines.push("Mode: " + (status.mode === "simulation" ? "local synthetic payment simulation" : "Stripe sandbox event replay"));
  if (["basic", "full"].includes(status.level)) lines.push("Adapter level: " + status.level);
  lines.push("", "Checks requiring attention:");
  for (const row of actionable) {
    const check = row.check;
    const operation = typeof check === "string" && check.startsWith("operation:") ? check.slice(10) : null;
    const name = Object.hasOwn(checkNames, check) || Object.hasOwn(repairHints, check) || Object.hasOwn(suggestedFixes, check) ? check :
      operation && Object.hasOwn(actionLabels, operation) ? "operation:" + operation : "unrecognized_check";
    const outcome = String(row.status).toLowerCase();
    let line = `- ${outcome.toUpperCase()} ${name}`;
    if (["webhook_acceptance", "repeat_webhook_acceptance"].includes(row.stage)) line += " (after " + row.stage + ")";
    if (Number.isInteger(row.http_status) && row.http_status >= 100 && row.http_status <= 599) line += ": HTTP " + row.http_status;
    if (Object.hasOwn(row, "expected")) line += "; expected " + safeRepairValue(row.expected) + ", observed " + safeRepairValue(row.observed);
    const hint = repairHints[name] ?? suggestedFixes[name];
    if (hint) line += ". Investigate: " + hint;
    lines.push(line);
  }
  for (const finding of data.findings ?? []) {
    if (!Object.hasOwn(suggestedFixes, finding.invariant) && !Object.hasOwn(repairHints, finding.invariant)) continue;
    const actions = finding.minimized?.actions;
    const outcome = finding.minimized?.invariants?.find(row => row.id === finding.invariant && row.status === "fail");
    if (!outcome || !Array.isArray(actions) || actions.length > 8 || !actions.every(op => Object.hasOwn(actionLabels, op))) continue;
    lines.push("", "Confirmed discovery failure: " + finding.invariant,
      "Minimized sequence: " + actions.join(" → "),
      "Expected: " + safeRepairValue(outcome.expected) + "; observed: " + safeRepairValue(outcome.observed),
      "Local replay: faultline discover --authorize-discovery --replay " + actions.join(" "));
  }
  const unsupported = rows.filter(row => String(row.status).toLowerCase() === "unsupported").length;
  lines.push("", "Unsupported checks: " + unsupported + " (coverage gaps). Inconclusive and skipped checks require further verification. Do not infer defects from those outcomes.",
    "Review the actual application and validate any proposed fix in the isolated environment. This prompt intentionally omits raw payloads, paths, identifiers and credentials.");
  return lines.join("\n");
}

function repairPanel(data, action) {
  const prompt = repairContext(data, action);
  if (!prompt) return null;
  const wrapper = el("section", undefined, "context-note repair-context");
  const button = el("button", "Copy for LLM", "secondary");
  button.type = "button";
  button.dataset.copy = prompt;
  button.dataset.copyKind = "repair";
  wrapper.append(el("h3", "Get help fixing these issues"), el("p", "Copy a sanitized prompt with the failed checks, possible causes and available replay evidence. Review it before sharing with an LLM."), button,
    detailSection("Preview repair prompt", el("pre", prompt)));
  return wrapper;
}

function discoveryDetails(data) {
  const output = [];
  const exploration = data.exploration;
  if (!exploration) {
    output.push(el("p", "Discovery did not complete. Review the checks below."));
    return output;
  }
  const metrics = el("div", undefined, "metrics");
  for (const [label, value] of [["Sequences tested", exploration.paths], ["Observed states", exploration.observed_states], ["Failing sequences", exploration.failing_paths], ["Local requests", data.requests_used]]) {
    const metric = el("div", undefined, "metric");
    metric.append(el("strong", value), label);
    metrics.append(metric);
  }
  output.push(metrics);
  const findings = data.findings ?? [];
  output.push(el("p", findings.length ? `${findings.length} confirmed failure${findings.length === 1 ? "" : "s"}.` : exploration.failing_paths ? "Some failures were observed but none could be confirmed within the remaining budget." : "No failures were observed in the explored sequences. Other sequences may still reveal issues."));
  output.push(el("p", "Search stopped: " + human(exploration.reason) + ". Synthetic payments only; no Stripe requests.", "hint"));
  const reached = [...new Set((data.executions ?? []).flatMap(item => item.actions ?? []))];
  if (reached.length) output.push(el("p", "Operations reached: " + reached.map(action => actionLabels[action] ?? human(action)).join(", ") + "."));
  for (const finding of findings) {
    const invariant = finding.minimized.invariants.find(row => row.id === finding.invariant && row.status === "fail");
    const title = invariant ? impact(invariant)[0] : human(finding.invariant);
    const block = el("div", undefined, "issue-ending");
    block.append(el("strong", title), el("p", finding.original.actions.length + " → " + finding.minimized.actions.length + " steps after minimization"),
      el("p", finding.minimized.actions.map(action => actionLabels[action] ?? human(action)).join(" → ")),
      disclose("Confirmed failure evidence (JSON)", finding));
    if (invariant) block.append(el("p", "Expected: " + JSON.stringify(invariant.expected) + " · Observed: " + JSON.stringify(invariant.observed)));
    output.push(block);
  }
  output.push(detailSection("Explored sequences and observations", ...((data.executions ?? []).map(item => disclose(item.actions.length ? item.actions.map(action => actionLabels[action] ?? human(action)).join(" → ") : "Initial state", item)))));
  return output;
}

function showIntegration(data, action = "check") {
  const status = data.connection ?? data;
  const diagnostics = status.checks ?? [];
  const outcomes = data.results ?? [];
  const output = [];
  const failed = diagnostics.some(row => row.status.toLowerCase() === "fail");
  const uncertain = diagnostics.some(row => row.status.toLowerCase() !== "pass");
  if (status.framework) {
    output.push(el("h3", failed ? "Connection needs attention" : uncertain ? "Connection partly verified" : "Connection ready", failed ? "status-error" : uncertain ? "" : "status-ready"));
    output.push(el("p", (status.mode === "simulation" ? "Local simulation" : "Stripe sandbox event replay") + " · " + status.framework + " · " + status.address));
    output.push(el("p", status.level === "full" ? "Full mode can inspect application records through configured read-only hooks." : "Basic mode checks notification acceptance. It cannot establish payment or fulfillment records."));
  } else {
    output.push(el("h3", "Connection could not be verified", "status-error"));
    output.push(el("p", "Confirm the local server is running, the project is configured, and the test signing secret is set."));
  }
  const repair = repairPanel(data, action);
  if (repair) output.push(repair);

  if (outcomes.length) {
    const tally = el("div", undefined, "result-tally");
    for (const [key, [label]] of Object.entries(statusInfo)) {
      const count = outcomes.filter(row => row.status.toLowerCase() === key).length;
      if (!count && !["pass", "fail", "unsupported", "inconclusive"].includes(key)) continue;
      const item = el("span");
      item.append(el("strong", count), " " + label.toLowerCase());
      tally.append(item);
    }
    if (action === "discover") output.push(el("h3", "Discovery results"), ...discoveryDetails(data));
    output.push(el("h3", action === "discover" ? "Discovery checks" : "Test results"), tally, el("p", "Passing checks met their expected results in this run. Unsupported or inconclusive checks provide no passing evidence."), checkList(outcomes.filter(row => !["unsupported", "skipped"].includes(row.status.toLowerCase()))));
    const unsupported = outcomes.filter(row => ["unsupported", "skipped"].includes(row.status.toLowerCase()));
    if (unsupported.length) output.push(detailSection("Unsupported or unverified checks (" + unsupported.length + ")", checkList(unsupported)));
  }
  if (diagnostics.length) output.push(detailSection("Connection checks (" + diagnostics.length + ")", checkList(diagnostics)));
  const discoveryReady = status.mode === "simulation" && status.level === "full" && !uncertain &&
    status.discovery?.scoped_reset && status.discovery.reset_hooks && status.discovery.declaration_valid &&
    ["order", "charge", "deliver"].every(op => status.discovery.declared_operations.includes(op));
  if (discoveryReady) {
    output.push(el("h3", "Explore combinations of supported operations"),
      el("p", "Run Discovery explores up to 24 sequences on the isolated application, with verified cleanup and no Stripe payments. Clicking it authorizes this local experiment."),
      commandBlock("faultline discover --authorize-discovery --algorithm bfs", "connected discovery command"));
  }
  if (status.mode === "sandbox") {
    output.push(el("p", "Stripe sandbox mode requires an existing test event. Choose its event ID privately and run the separate CLI command from your project."),
      commandBlock("faultline test --stripe-event EVENT_ID", "sandbox replay command"));
  }
  if (data.report) output.push(el("p", "Saved local report: " + data.report, "hint"));
  if (data.sandbox_status === "not_run") output.push(el("p", "Stripe sandbox verification was not run.", "hint"));
  if (data.sandbox_status === "inconclusive") output.push(el("p", "Sandbox status is inconclusive; no verification is established.", "hint"));
  if (data.sandbox_status === "stripe_event_retrieved_locally_resigned") output.push(el("p", "A genuine Stripe test event was retrieved and locally re-signed for delivery."));
  output.push(disclose("Technical connection and test details (JSON)", data));
  integrationResult.replaceChildren(...output);
  integrationRun.disabled = !status.framework || failed || status.mode === "sandbox";
  integrationDiscover.disabled = !discoveryReady;
}

async function integrationRequest(action) {
  integrationCheck.disabled = true;
  integrationRun.disabled = true;
  integrationDiscover.disabled = true;
  integrationResult.setAttribute("aria-busy", "true");
  const message = action === "discover" ? "Exploring combinations of payment operations and verifying scoped cleanup…" :
    action === "test" ? "Sending signed test notifications and checking the application…" : "Checking the local connection and test configuration…";
  integrationResult.replaceChildren(el("p", message));
  try {
    const options = {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(action === "discover" ? {authorize: true} : {})};
    const path = action === "check" ? "/api/integration" : "/api/integration/" + action;
    showIntegration(await api(path, action === "check" ? undefined : options), action);
  } catch (error) {
    const repair = repairPanel({results: [{check: "request", status: "inconclusive", http_status: error.httpStatus}]}, action);
    integrationResult.replaceChildren(el("h3", "Connection needs attention", "status-error"), el("p", error.message), repair);
  } finally {
    integrationResult.removeAttribute("aria-busy");
    integrationCheck.disabled = false;
  }
}
if (!publicDemo) {
integrationCheck.addEventListener("click", () => integrationRequest("check"));
integrationRun.addEventListener("click", () => integrationRequest("test"));
integrationDiscover.addEventListener("click", () => integrationRequest("discover"));
byId("connect").addEventListener("click", () => {
  showView("connection");
});

}

document.addEventListener("click", async event => {
  const button = event.target.closest("button[data-copy]");
  if (!button) return;
  const text = button.dataset.copy;
  try {
    await navigator.clipboard.writeText(text);
    button.textContent = "Copied";
    byId("copy-status").textContent = button.dataset.copyKind === "repair" ? "Repair prompt copied to clipboard." : "Command copied to clipboard.";
  } catch {
    const repair = button.closest(".repair-context");
    if (repair) repair.querySelector("details").open = true;
    const code = repair ? repair.querySelector("pre") : button.parentElement.querySelector("code");
    const selection = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(code);
    selection.removeAllRanges();
    selection.addRange(range);
    button.textContent = "Selected";
    byId("copy-status").textContent = (repair ? "Repair prompt" : "Command") + " selected. Use your keyboard copy shortcut.";
  }
});

api("/api/scenarios").then(scenarios => {
  const library = byId("scenario-list");
  library.replaceChildren(...Object.entries(scenarios).map(([key, actions]) => {
    const [title, what, why, check] = scenarioInfo[key] ?? [human(key), "A built-in payment sequence.", "Unexpected events can affect payments.", "Applicable payment and store checks."];
    const details = el("details");
    const summary = el("summary", title, "scenario-title");
    summary.title = key;
    const content = el("div", undefined, "scenario-description");
    for (const [label, description] of [["What happens", what], ["Why it matters", why], ["What Faultline checks", check]]) {
      const paragraph = el("p");
      paragraph.append(el("strong", label), el("br"), description);
      content.append(paragraph);
    }
    content.append(disclose("Technical replay sequence", actions.join(" → ")));
    details.append(summary, content);
    return details;
  }));
}).catch(error => { setStatus(byId("scenario-list"), error.message, true); });


{
  api(publicDemo ? "/api/verified-sandbox" : "/assets/public-stripe-evidence.json").then(data => {
    const section = byId("verified-stripe-result");
    const retry = data.retry;
    const currency = retry.cases.vulnerable.provider_records[0].currency;
    const table = el("table", undefined, "comparison");
    const header = table.createTHead().insertRow();
    for (const title of ["Sample store", "Expected captures", "Actual Stripe captures", "Expected total", "Actual captured total", "Outcome"]) {
      const cell = el("th", title); cell.scope = "col"; header.append(cell);
    }
    const body = table.createTBody();
    for (const [target, record] of Object.entries(retry.cases)) {
      const row = body.insertRow();
      const name = el("th", storeNames[target]); name.scope = "row";
      const total = record.provider_records.reduce((sum, payment) => sum + payment.amount, 0);
      const failed = record.invariant_status === "fail";
      row.append(name, el("td", "1"), el("td", record.capture_count, failed ? "fact" : ""),
        el("td", money(retry.expected_amount, currency)), el("td", money(total, currency), failed ? "fact" : ""),
        el("td", failed ? "Duplicate payment detected" : "Passed", failed ? "fact" : ""));
    }
    const scroll = el("div", undefined, "table-scroll"); scroll.append(table);
    const comparison = el("div", undefined, "outcome-grid");
    const maximum = Math.max(...Object.values(retry.cases).map(record => record.capture_count));
    for (const [target, record] of Object.entries(retry.cases)) {
      const card = el("div", undefined, "outcome-card");
      const failed = record.invariant_status === "fail";
      const total = record.provider_records.reduce((sum, payment) => sum + payment.amount, 0);
      const amount = el("div", undefined, "amount-comparison");
      amount.append(el("span", "Actual captured total"), el("strong", money(total, currency), failed ? "fact" : ""), el("small", money(retry.expected_amount, currency) + " expected"));
      const bar = el("div", undefined, "outcome-bar");
      const fill = el("span", undefined, failed ? "bad" : "");
      fill.style.width = (100 * record.capture_count / maximum) + "%";
      bar.append(fill);
      card.append(el("h3", storeNames[target]), amount, bar, el("p", record.capture_count + (record.capture_count === 1 ? " captured payment" : " captured payments"), failed ? "fact" : "status-ready"));
      comparison.append(card);
    }
    const pay = data.pay_rails;
    const store = data.independent_store;
    const details = detailSection("How the Stripe experiment was verified",
      el("p", "The first Stripe test payment succeeded. Faultline suppressed the response at the application boundary, then retried. The vulnerable sample created a second payment; the resilient sample used stable idempotency keys."),
      el("p", "Faultline independently retrieved genuine PaymentIntent and Charge records and checked captured amounts and statuses. " + retry.authenticated_webhook_events + " authenticated Stripe webhook events were matched. The historical experiment used " + retry.stripe_requests + " Stripe API requests."),
      el("p", "The recorded sequence was " + retry.actions.join(" → ") + ". The public site creates no Stripe payments."),
      disclose("Sanitized recorded evidence (JSON)", data));
    if (retry.status !== "sandbox_verified" || retry.cases.vulnerable.capture_count !== 2 ||
        retry.cases.resilient.capture_count !== 1 || Object.values(retry.cases).some(record =>
          record.provider_records.length !== record.capture_count ||
          record.provider_records.some(payment => payment.status !== "succeeded" ||
            payment.amount !== retry.expected_amount || payment.currency !== currency))) {
      throw new Error("Unexpected recorded comparison");
    }
    const trace = el("ol", undefined, "payment-trace");
    for (const [label, explanation] of [
      ["Customer pays", "Stripe accepts " + money(retry.expected_amount, currency) + " for one order."],
      ["Response lost", "Faultline hides the confirmation from the store."],
      ["Store retries", "A new payment key charges again. Reusing the original key returns the first payment."]
    ]) {
      const step = el("li");
      step.append(el("strong", label), el("p", explanation));
      trace.append(step);
    }
    const inspect = el("button", "View Stripe evidence →", "inspect-record");
    inspect.dataset.view = "evidence";
    const source = el("div", undefined, "record-source");
    source.append(el("span", "Recorded Stripe sandbox test · " + retry.recorded_date), inspect);
    byId("proof").replaceChildren(source, el("h1", "One order. Two payments."),
      el("p", "Faultline tested how two sample stores handle the same lost payment response. Only one charged twice."),
      trace, comparison);
    byId("field-notes").replaceChildren(el("h2", "Independent integrations"),
      el("p", "Pay for Rails kept one charge after a repeated notification. The FastAPI demo store fulfilled once. Both passed the scenarios tested."),
      el("p", "No previously unknown external defect was found. See Stripe evidence for coverage and limitations.", "hint"));
    section.replaceChildren(scroll, details,
      el("h3", "Independent payment applications"),
      el("p", "Pay for Rails passed the tested scenario. One " + money(pay.provider.amount, pay.provider.currency) + " sandbox charge remained after repeat notification handling; local records matched the provider."),
      el("p", "The independent FastAPI demo store recorded one " + money(store.amount_received, store.currency) + " successful test payment and " + store.fulfillment_count + " fulfillment after repeated notification delivery. Checkout retry returned the same PaymentIntent."),
      el("p", "The Pay experiment did not cover " + pay.unsupported.map(human).join(", ") + ". The demo store's Stripe event was retrieved and locally re-signed. Refunds, concurrent delivery and recovery were outside that store test. These findings apply to the tested scenarios, and no previously unknown external defect was discovered.", "hint"));
  }).catch(() => {
    for (const id of ["proof", "verified-stripe-result"]) {
      byId(id).replaceChildren(el("p", "Recorded Stripe results unavailable. Reload to retry. The simulation is still available.", "status-error"));
    }
  });
}
/* The introduction uses the same demo endpoint and result renderer as the workbench. */
const tour = byId("onboarding");
const tourContent = byId("tour-content");
const tourPreference = "faultline-introduction-complete-v1";
let tourStep = 0;
let purchaseStep = 0;
let normalStage = 0;
let tourRun = null;
let tourError = "";
let tourRunning = false;
const tourTitles = [
  "What happens when a payment goes wrong?",
  "One purchase. Two charges.",
  "Find the problem before your customers do.",
  "Find your first payment bug.",
  "Choose how you want to test.",
  "You're ready to explore Faultline."
];
const tourDescriptions = [
  "Faultline helps businesses discover problems in their payment systems before they affect real customers.",
  "A payment can succeed even when the store never receives its confirmation. Follow what happens if the store tries again.",
  "Faultline deliberately recreates payment interruptions in a controlled testing environment and checks the resulting records.",
  "Run an actual experiment against a sample store with known bugs. Faultline explores possible interruptions and shortens any sequence that causes a failure.",
  "Choose the environment that matches what you're testing. Each has different evidence and requirements.",
  "You can now run experiments, examine findings and connect an isolated local application from the dashboard."
];

function tourButton(label, action, primary = false) {
  const button = el("button", label, primary ? "primary" : "");
  button.type = "button";
  button.addEventListener("click", action);
  return button;
}

function tourBox(title, subtitle, className = "") {
  const box = el("div", undefined, "tour-box " + className);
  box.append(el("h3", title), el("p", subtitle));
  return box;
}

function purchaseDiagram() {
  const visual = el("div", undefined, "tour-diagram");
  visual.append(el("p", "Illustrative purchase · No real money", "tour-kicker"));
  const flow = el("div", undefined, "purchase-flow");
  const actors = [["Customer", "Places an order", "$49.99"], ["Online store", "Requests a payment", "Order #1042"], ["Payment processor", "Confirms the payment", "Approved"]];
  for (const [index, actor] of actors.entries()) {
    const node = tourBox(actor[0], actor[1], "purchase-node");
    node.append(el("strong", index <= normalStage ? actor[2] : "Waiting", "purchase-value"));
    if (index === normalStage) node.classList.add("active-stage");
    flow.append(node);
    if (index < actors.length - 1) {
      const arrow = el("span", "→", "purchase-arrow");
      arrow.setAttribute("aria-hidden", "true"); flow.append(arrow);
    }
  }
  const returnLine = el("div", "←  Confirmation returns to the store", "confirmation-line");
  const stageDescriptions = [
    ["The customer buys a product", "The customer submits an order to the store for $49.99."],
    ["The store asks for payment", "The store tells the payment processor how much the customer owes."],
    ["The store marks the order paid", "Once the payment response arrives, the store can prepare the customer's shipment."]
  ];
  const note = tourBox(...stageDescriptions[normalStage], "tour-confirmation");
  returnLine.hidden = normalStage !== 2;
  const advance = tourButton(normalStage === 2 ? "Replay purchase" : "Follow the purchase", () => { normalStage = (normalStage + 1) % 3; renderTour("normal-next"); });
  advance.id = "normal-next";
  visual.append(flow, returnLine, note, advance);
  return visual;
}

const purchaseEvents = [
  ["Customer checks out", "The order costs $49.99. No payment has been captured yet."],
  ["The payment succeeds", "The processor captures $49.99, but the store loses the successful response."],
  ["The store retries", "It sends a new payment request instead of checking the original one."],
  ["A second charge succeeds", "Two successful payments now exist for one purchase. The customer paid $99.98."]
];
function purchaseExperiment() {
  const visual = el("div", undefined, "tour-diagram");
  visual.append(el("p", "Illustrative scenario · No real money", "tour-kicker"));
  const events = el("ol", undefined, "purchase-events");
  purchaseEvents.forEach(([title, description], index) => {
    const item = el("li", undefined, index === purchaseStep ? "current" : index < purchaseStep ? "complete" : "");
    const marker = el("span", String(index + 1), "step-dot");
    const copy = el("div"); copy.append(el("strong", title), el("p", description));
    if (index === purchaseStep) item.setAttribute("aria-current", "step");
    item.append(marker, copy);
    events.append(item);
  });
  const actual = purchaseStep === 0 ? 0 : purchaseStep === 3 ? 9998 : 4999;
  const figures = el("div", undefined, "tour-figures");
  for (const [label, amount, fault] of [["Expected charge", 4999, false], ["Actual charged", actual, purchaseStep === 3], ["Additional charge", Math.max(0, actual - 4999), purchaseStep === 3]]) {
    const figure = el("div"); figure.append(el("span", label), el("strong", money(amount), fault ? "fact" : "")); figures.append(figure);
  }
  const controls = el("div", undefined, "toolbar");
  const replay = tourButton("Replay scenario", () => { purchaseStep = 0; renderTour("purchase-replay"); }); replay.id = "purchase-replay";
  const advance = tourButton(purchaseStep === 3 ? "Scenario complete" : "Next event", () => { purchaseStep++; renderTour("purchase-next"); }, true);
  advance.id = "purchase-next"; advance.disabled = purchaseStep === 3;
  controls.append(advance, replay);
  visual.append(events, figures, controls);
  return visual;
}

function solutionDiagram() {
  const visual = el("div", undefined, "tour-diagram");
  visual.append(el("p", "How Faultline investigates", "tour-kicker"));
  const list = el("ol", undefined, "solution-flow");
  for (const [title, body] of [
    ["Connect an application", "Use a sample store or a compatible local test application."],
    ["Simulate failures", "Repeat notifications or interrupt payment confirmations."],
    ["Discover problems", "Compare what the store and payment processor recorded."],
    ["Understand the cause", "Reduce the problem to a short, reproducible sequence."]
  ]) {
    const item = el("li"); item.append(el("strong", title), el("small", body)); list.append(item);
  }
  visual.append(list, tourBox("Examples of payment rules", "A purchase should charge once. A paid order should ship once. Supported recovery paths should maintain correct records."));
  return visual;
}

function experimentDiagram() {
  const visual = el("div", undefined, "tour-diagram");
  visual.append(el("p", "Actual simulation · Synthetic payments", "tour-kicker"));
  if (!tourRun) {
    visual.append(tourBox("Sample store with known bugs", "Faultline will explore bounded payment sequences, check payment rules and compare the same failure against a safeguarded sample store."));
    const button = tourButton(tourRunning ? "Running experiment…" : "Run experiment", runTourExperiment, true);
    button.disabled = tourRunning;
    visual.append(button);
    if (tourRunning) visual.append(el("p", "Waiting for the simulation engine to return its actual report.", "pending-message"));
    if (tourError) visual.append(el("p", tourError, "fact"));
    return visual;
  }
  const run = tourRun;
  const figures = el("div", undefined, "tour-figures");
  for (const [label, value] of [["Sequences explored", run.summary.paths], ["Unique states", run.summary.states], ["Confirmed findings", run.findings.length]]) {
    const figure = el("div"); figure.append(el("span", label), el("strong", String(value))); figures.append(figure);
  }
  visual.append(figures);
  if (run.findings.length) {
    const finding = run.findings[0];
    const outcome = finding.minimized.invariants.find(row => row.id === finding.invariant);
    const [title, description] = impact(outcome);
    const result = tourBox(title, description, "tour-failure");
    if (typeof outcome.expected === "number" && typeof outcome.observed === "number") {
      const comparison = el("div", undefined, "tour-compare");
      for (const [label, value, isActual] of [["Expected", outcome.expected, false], ["Actual", outcome.observed, true]]) {
        const column = el("div"); column.append(el("span", label), el("strong", String(value), isActual && outcome.expected !== outcome.observed ? "fact" : "")); comparison.append(column);
      }
      result.append(comparison);
    }
    result.append(el("p", outcomeText(outcome)), el("p", suggestedFixes[outcome.id] ?? "Review the recorded payment and order state before changing the integration.", "hint"));
    visual.append(result);
    const sequence = el("ol", undefined, "tour-replay");
    for (const action of finding.minimized.actions) sequence.append(el("li", actionLabels[action] ?? human(action)));
    visual.append(el("p", "Shortest reproduced sequence", "tour-kicker"), sequence, detailSection("Full failure timeline and technical evidence", chronologicalTimeline(finding.minimized, outcome), schedules(finding), disclose("Invariant records", finding.minimized.invariants)));
  } else visual.append(tourBox("No failure observed", "The engine found no confirmed failure in this run's limits. Other sequences may reveal issues."));
  visual.append(tourButton("Run experiment again", runTourExperiment));
  return visual;
}

async function runTourExperiment() {
  if (tourRunning) return;
  tourRunning = true; tourRun = null; tourError = "";
  const request = ++selection;
  byId("demo").disabled = true;
  resultMessage("Running sample simulation…", "Exploring and comparing sample stores.");
  renderTour("tour-heading");
  try {
    const run = await fetchDemo();
    tourRun = run;
    if (request === selection) {
      showRun(run);
      setStatus(byId("status"), "Sample simulation complete. Comparison ready.");
    }
    if (!publicDemo) void showHistory();
  } catch (error) {
    tourError = error.message;
    if (request === selection) resultMessage("Demo could not load", tourError, true);
  }
  finally {
    tourRunning = false;
    byId("demo").disabled = false;
    if (!tour.hidden && tourStep === 3) renderTour();
  }
}

function modesDiagram() {
  const visual = el("div", undefined, "tour-diagram tour-modes");
  const modes = [
    ["Simulation", "Run a sample-store experiment with synthetic payments.", "No credentials required · Recommended first test"],
    ["Stripe sandbox", "Verify supported scenarios using genuine Stripe test records.", "Requires a local setup and Stripe test credentials · Opt-in only"],
    ["Connect your application", "Test a compatible, authorized local application.", "Requires an isolated test instance and configured adapter"]
  ];
  for (const [title, description, requirement] of modes) {
    const box = tourBox(title, description); box.append(el("small", requirement, "hint")); visual.append(box);
  }
  if (publicDemo) visual.append(el("p", "The hosted demo supports simulation and displays historical Stripe evidence. The other modes require the local tool.", "hint"));
  return visual;
}
function startDiagram() {
  const visual = el("div", undefined, "tour-diagram");
  const actions = [
    ["Explore the interactive demo", tourRun ? "Inspect the real experiment and its full report." : "Run a real sample experiment and view the report.", () => {
      if (tourRun || tourRunning) finishTour("results");
      else { finishTour("overview"); byId("demo").click(); }
    }],
    ["Connect my application", publicDemo ? "Open the local installation and connection guide." : "Open the local connection walkthrough.", () => {
      if (publicDemo) { finishTour("overview"); location.href = "https://github.com/DrudanTX/faultline#connect-an-application"; }
      else finishTour("connection");
    }],
    ["Open the full dashboard", "Explore the recorded evidence, scenarios and test configuration.", () => finishTour("overview")]
  ];
  for (const [title, description, action] of actions) {
    const row = tourButton("", action);
    row.classList.add("tour-action-row");
    row.setAttribute("aria-label", title);
    const copy = el("span"); copy.append(el("strong", title), el("small", description));
    row.append(copy, el("span", "→", "tour-action-arrow"));
    visual.append(row);
  }
  return visual;
}
function renderTour(focusId) {
  const copy = el("div", undefined, "tour-copy");
  const heading = el("h1", tourTitles[tourStep]); heading.tabIndex = -1; heading.id = "tour-heading";
  copy.append(heading, el("p", tourDescriptions[tourStep], "lead"));
  if (tourStep === 0) copy.append(el("p", "A customer's payment passes through the store and the payment processor. Each side records its own part of the purchase."));
  if (tourStep === 1) copy.append(el("p", "The processor can work correctly while a store's retry logic causes an extra charge."));
  if (tourStep === 2) copy.append(el("p", "Faultline tests a business's payment integration and handling of interruptions."));
  if (tourStep === 3) copy.append(el("p", "No Stripe credentials needed. Results come from the actual simulation engine."));
  const visuals = [purchaseDiagram, purchaseExperiment, solutionDiagram, experimentDiagram, modesDiagram, startDiagram];
  tourContent.dataset.step = String(tourStep + 1);
  tourContent.replaceChildren(copy, visuals[tourStep]());
  byId("tour-step-count").textContent = "Step " + (tourStep + 1) + " of 6";
  byId("tour-progress").value = tourStep + 1;
  byId("tour-back").disabled = tourStep === 0;
  byId("tour-next").textContent = tourStep === 5 ? "Finish" : "Continue";
  byId("tour-announcement").textContent = tourStep === 1 ? purchaseEvents[purchaseStep][0] : tourStep === 3 && tourRun ? "Experiment complete. " + tourRun.findings.length + " confirmed findings." : tourTitles[tourStep];
  if (focusId) byId(focusId)?.focus({preventScroll: true});
}
function goTour(direction) {
  if (tourStep + direction < 0) return;
  if (tourStep + direction >= tourTitles.length) { finishTour(); return; }
  tourStep += direction; renderTour("tour-heading"); window.scrollTo(0, 0);
}
function finishTour(destination = location.hash.slice(1)) {
  if (!byId(destination)?.hasAttribute("data-screen")) destination = "overview";
  try { localStorage.setItem(tourPreference, "yes"); } catch {}
  tour.hidden = true;
  byId("dashboard-shell").hidden = false;
  showView(destination);
  const section = byId(destination) ?? byId("overview");
  section.tabIndex = -1;
  section.focus({preventScroll: true});
}
function startTour() {
  tour.classList.remove("quick-start");
  tourStep = 0; purchaseStep = 0; normalStage = 0;
  if (!tourRunning) { tourRun = null; tourError = ""; }
  tour.hidden = false; byId("dashboard-shell").hidden = true;
  renderTour("tour-heading"); window.scrollTo(0, 0);
}
byId("tour-back").addEventListener("click", () => goTour(-1));
byId("tour-next").addEventListener("click", () => goTour(1));
byId("tour-skip").addEventListener("click", () => finishTour());
byId("restart-tour").addEventListener("click", startTour);
document.querySelector(".skip-link").addEventListener("click", event => {
  if (!tour.hidden) { event.preventDefault(); finishTour(); }
});
document.addEventListener("keydown", event => {
  if (tour.hidden || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  if (tour.classList.contains("quick-start")) {
    if (event.key === "Escape" || (event.key === "Enter" && event.target.id === "tour-heading")) {
      event.preventDefault();
      finishTour();
    }
    return;
  }
  if (event.key === "Enter" && event.target.id === "tour-heading") { event.preventDefault(); goTour(1); }
  if (event.key === "Escape") { event.preventDefault(); finishTour(); }
  if (event.key === "ArrowLeft" || event.key === "ArrowRight") { event.preventDefault(); goTour(event.key === "ArrowLeft" ? -1 : 1); }
});
let tourCompleted = false;
try { tourCompleted = localStorage.getItem(tourPreference) === "yes"; } catch {}
if (!tourCompleted) {
  tour.classList.add("quick-start");
  tour.hidden = false;
  byId("dashboard-shell").hidden = true;
  const copy = el("div", undefined, "tour-copy");
  const heading = el("h1", "What if a payment succeeds but the store never finds out?");
  heading.tabIndex = -1;
  heading.id = "tour-heading";
  copy.append(heading, el("p", "Faultline tests how checkout handles interruptions and shows you the steps that caused a failure.", "lead"),
    tourButton("Explore Faultline", () => finishTour(), true));
  const sample = el("div", undefined, "receipt");
  const list = el("ol");
  for (const [label, value] of [["Customer pays", "$49.99"], ["Response lost", "No confirmation"], ["Store retries", "New payment key"], ["Customer charged twice", "$99.98"]]) {
    const row = el("li");
    row.append(el("span", label), el("strong", value));
    list.append(row);
  }
  sample.append(el("small", "Illustrative checkout · One order"), list);
  tourContent.replaceChildren(copy, sample);
  heading.focus({preventScroll:true});
}
