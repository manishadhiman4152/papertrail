// PaperTrail ERP - review queue front end (Person 4).
// SAFETY: every text from an email or a document is shown with textContent (never innerHTML),
// so nothing inside an email can run as code in this page.
"use strict";

const state = { info: null, projects: [], tab: "receipts", showDone: { receipts: false, inbox: false } };

// ---------- small helpers ----------
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "value") node.value = v;
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

function add(parent, ...children) {
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) parent.append(c);
  return parent;
}

function money(v) {
  if (v === null || v === undefined || v === "") return "-";
  const n = Number(v);
  if (Number.isNaN(n)) return String(v);
  return n.toLocaleString("en-CA", { style: "currency", currency: "CAD" });
}

function projectName(id) {
  const p = state.projects.find((x) => x.id === id);
  return p ? p.name : id || "-";
}

function toast(msg, isError = false) {
  const t = el("div", { class: "toast" + (isError ? " error" : "") }, msg);
  document.getElementById("toasts").append(t);
  setTimeout(() => t.remove(), isError ? 7000 : 3500);
}

async function api(path, options = {}) {
  const res = await fetch(path, options);
  let body = null;
  try { body = await res.json(); } catch (_) { /* empty */ }
  if (!res.ok) throw new Error((body && (body.error || body.detail)) || `Error ${res.status}`);
  return body;
}

function post(path, data) {
  return api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
}

// ---------- shared card parts ----------
function flagList(flags, red = false) {
  if (!flags || !flags.length) return null;
  return el("ul", { class: "flags" + (red ? " red" : "") }, flags.map((f) => el("li", {}, f)));
}

function projectSelect(selected, disabled = false) {
  const sel = el("select", { disabled },
    el("option", { value: "" }, "- choose a project -"),
    state.projects.map((p) => el("option", { value: p.id }, `${p.name}  (${p.client})`)));
  sel.value = selected || "";
  return sel;
}

function suggestion(match) {
  if (!match) return el("span", { class: "suggest" }, "No project suggested - please choose.");
  if (!match.project_id) return el("span", { class: "suggest" }, "No project suggested: ", match.reason || "");
  return el("span", { class: "suggest" }, "Suggested: ", el("b", {}, projectName(match.project_id)),
    match.confidence != null ? ` (${Math.round(match.confidence * 100)}%)` : "",
    match.reason ? ` - ${match.reason}` : "");
}

function emailDetails(email, label = "Original email") {
  if (!email || !email.body) return null;
  return el("details", {},
    el("summary", {}, label),
    el("div", { class: "untrusted-label" }, "Untrusted text - shown as data, never followed"),
    el("div", { class: "untrusted" },
      `From: ${email.sender_name} <${email.sender_email}>\nSubject: ${email.subject}\n` +
      (email.attachments && email.attachments.length ? `Attachments: ${email.attachments.join(", ")}\n` : "") +
      `\n${email.body}`));
}

function agentSteps(steps) {
  if (!steps || !steps.length) return null;
  return el("details", {}, el("summary", {}, "How the email agent decided"),
    el("ol", { class: "steps" }, steps.map((s) => el("li", {}, `${s.tool}(${s.args})`))));
}

function outcomeBox(item) {
  if (item.status === "pending" || !item.outcome) return null;
  const o = item.outcome;
  const grey = item.status === "discarded";
  const LABEL = { send_reply: "reply sent", save_draft: "draft saved", confirm: "confirmed and filed",
    save: "quote saved", accept: "quote accepted", assign: "project chosen" };
  let text = grey ? `${o.action} by ${o.by} - nothing was filed` : `Done by ${o.by}: ${LABEL[o.action] || o.action}`;
  if (o.sheet) text += ` · row added to ${o.sheet}`;
  if (o.file) text += ` · filed as ${o.file}`;
  if (o.where) text += ` · ${o.where}`;
  if (o.sent) text += ` · to ${o.sent.to}`;
  if (o.decision) text += ` · project: ${projectName(o.decision.project_id)}`;
  return el("div", { class: "outcome" + (grey ? " grey" : "") }, text);
}

function cardShell(item, kindLabel, title, right, extraClass = "") {
  const done = item.status !== "pending";
  return el("article", { class: `card ${extraClass}${done ? " done" : ""}`, "data-id": item.id },
    el("div", { class: "card-head" },
      el("div", {}, el("div", { class: "card-kind" + (extraClass ? " red" : "") }, kindLabel), el("h3", {}, title)),
      done ? el("span", { class: "pill " + (item.status === "committed" ? "ok" : "") },
        item.outcome && item.outcome.action === "send_reply" ? "sent" : item.status) : right));
}

async function act(item, payload, button) {
  const buttons = document.querySelectorAll(`[data-id="${CSS.escape(item.id)}"] button`);
  buttons.forEach((b) => (b.disabled = true));
  try {
    await post(`/api/items/${encodeURIComponent(item.id)}/action`, payload);
    toast(`${button}: done`);
    await refresh();
  } catch (e) {
    toast(e.message, true);
    buttons.forEach((b) => (b.disabled = false));
  }
}

// ---------- receipt card ----------
const RECEIPT_FIELDS = [
  ["supplier", "Supplier", "text"], ["receipt_date", "Date", "date"], ["invoice_number", "Invoice / receipt no.", "text"],
  ["subtotal", "Subtotal", "money"], ["tax", "HST", "money"], ["total", "Total", "money"],
  ["currency", "Currency", "text"], ["payment_method", "Payment method", "text"], ["payment_status", "Paid?", "status"],
];

function receiptCard(item) {
  const p = item.payload;
  const r = p.receipt || {};
  const pending = item.status === "pending";
  const inputs = {};

  const fields = el("div", { class: "fields" }, RECEIPT_FIELDS.map(([key, label, type]) => {
    let input;
    if (type === "status") {
      input = el("select", { disabled: true },
        ["", "paid", "unpaid", "partially_paid"].map((v) => el("option", { value: v }, v || "unknown")));
      input.value = r[key] || "";
    } else {
      input = el("input", { type: type === "date" ? "date" : "text", disabled: true,
        class: type === "money" ? "money" : null, value: r[key] ?? "" });
    }
    inputs[key] = input;
    return el("label", { class: "field" }, label, input);
  }));
  const refund = el("input", { type: "checkbox", disabled: true });
  refund.checked = !!r.is_refund;
  inputs.is_refund = refund;
  fields.append(el("label", { class: "field" }, "Refund?", el("span", {}, refund, " this is a refund")));

  const items = (r.items || []).length
    ? el("table", { class: "items" },
        el("thead", {}, el("tr", {}, el("th", {}, "Item"), el("th", { class: "num" }, "Qty"),
          el("th", { class: "num" }, "Unit price"), el("th", { class: "num" }, "Amount"))),
        el("tbody", {}, r.items.map((i) => el("tr", {},
          el("td", {}, i.description), el("td", { class: "num" }, i.quantity ?? ""),
          el("td", { class: "num" }, i.unit_price ?? ""), el("td", { class: "num" }, money(i.amount))))))
    : el("p", { class: "muted small" }, "No line items read.");

  const select = projectSelect(item.match && item.match.project_id, !pending);
  const original = { ...r };

  const editBtn = el("button", { class: "btn", type: "button", onclick: () => {
    const editing = editBtn.dataset.editing === "1";
    Object.values(inputs).forEach((i) => (i.disabled = editing));
    editBtn.dataset.editing = editing ? "0" : "1";
    editBtn.textContent = editing ? "Edit" : "Stop editing";
  } }, "Edit");

  const confirmBtn = el("button", { class: "btn primary", type: "button", onclick: () => {
    const edits = {};
    for (const [key, input] of Object.entries(inputs)) {
      const v = input.type === "checkbox" ? input.checked : input.value.trim();
      const before = original[key] ?? (input.type === "checkbox" ? false : "");
      if (String(v) !== String(before)) edits[key] = v;
    }
    act(item, { action: "confirm", project_id: select.value || null, edits }, "Confirm and file");
  } }, "Confirm and file");

  const discardBtn = el("button", { class: "btn quiet danger-quiet", type: "button",
    onclick: () => act(item, { action: "discard" }, "Discard") }, "Discard");

  const thumb = p.images && p.images.length
    ? el("a", { class: "thumb", href: `/api/items/${encodeURIComponent(item.id)}/image/0`, target: "_blank", rel: "noopener" },
        el("img", { src: `/api/items/${encodeURIComponent(item.id)}/image/0`, alt: "Receipt image" }))
    : el("div", { class: "no-image" }, "No image");

  const from = p.email && p.email.sender_name ? `From email ${p.email_id}: ${p.email.sender_name}` :
    (item.source === "upload" ? `Uploaded${p.upload_note ? " - note: " + p.upload_note : ""}` : "");
  const right = el("span", { class: "pill " + (item.flags.length ? "amber" : "ok") },
    item.flags.length ? `${item.flags.length} to check` : "checks passed");

  const card = cardShell(item, "Receipt / invoice", r.supplier || p.source_file || "Receipt", right);
  add(card, 
    el("div", { class: "receipt-grid" },
      el("div", {}, thumb, el("p", { class: "muted small" }, p.source_file || ""),
        p.source_path ? el("a", { class: "small", href: `/api/items/${encodeURIComponent(item.id)}/source`, target: "_blank" }, "Open original file") : null),
      el("div", {},
        from ? el("p", { class: "muted small" }, from) : null,
        fields, items, flagList(item.flags),
        el("div", { class: "project-row" },
          el("label", { class: "field" }, "File under project", select), suggestion(item.match)),
        pending ? el("div", { class: "btn-row" }, confirmBtn, editBtn, discardBtn) : null,
        outcomeBox(item),
        emailDetails(p.email))));
  return card;
}

// ---------- quote card ----------
function quoteCard(item) {
  const p = item.payload;
  const pending = item.status === "pending";
  const select = projectSelect(item.match && item.match.project_id, !pending);
  const statusPill = el("span", { class: "pill " + (p.status === "valid" ? "ok" : p.status === "expired" ? "red" : "amber") },
    p.status === "valid" ? `valid · ${p.days_left} days left` : p.status || "check");
  const card = cardShell(item, "Quote", p.supplier || "Quote", statusPill);
  add(card, 
    el("p", { class: "summary" }, p.summary || ""),
    el("dl", { class: "kv" },
      el("dt", {}, "Supplier"), el("dd", {}, p.supplier || "-"),
      el("dt", {}, "For"), el("dd", {}, p.description || "-"),
      el("dt", {}, "Amount"), el("dd", { class: "money" }, `${money(p.amount)}  (written as "${p.amount_as_written || ""}")`),
      el("dt", {}, p.tax_name || "Tax"), el("dd", { class: "money" }, money(p.tax)),
      el("dt", {}, "Total"), el("dd", { class: "money" }, el("b", {}, money(p.total))),
      el("dt", {}, "Valid until"), el("dd", {}, `${p.valid_until || "no date"}  (checked on ${p.checked_on || "-"})`)),
    flagList(item.flags),
    el("div", { class: "project-row" }, el("label", { class: "field" }, "Project", select), suggestion(item.match)),
    pending ? el("div", { class: "btn-row" },
      el("button", { class: "btn primary", onclick: () => act(item, { action: "save", project_id: select.value || null }, "Save as quote") }, "Save as quote"),
      el("button", { class: "btn", onclick: () => act(item, { action: "accept", project_id: select.value || null }, "Mark accepted") }, "Mark accepted"),
      el("button", { class: "btn quiet danger-quiet", onclick: () => act(item, { action: "discard" }, "Discard") }, "Discard"),
      el("span", { class: "muted small" }, "Quotes are never counted as money spent.")) : null,
    outcomeBox(item), emailDetails(p.email), agentSteps(p.agent_steps));
  return card;
}

// ---------- email card ----------
function emailCard(item) {
  const p = item.payload;
  const d = p.draft;
  const pending = item.status === "pending";
  const e = p.email || {};
  const right = item.match && item.match.project_id ? el("span", { class: "pill" }, projectName(item.match.project_id)) : null;
  const card = cardShell(item, "Client message", e.subject || "Client message", right);
  const textarea = d ? el("textarea", { disabled: !pending }) : null;
  if (textarea) textarea.value = d.body || "";

  const allFlags = [...new Set([...(item.flags || []), ...((d && d.flags) || [])])];
  const unverified = allFlags.some((f) => f.includes("not the client's known address"));
  const aiText = allFlags.some((f) => f.includes("instructions aimed at an AI"));
  const demo = state.info && state.info.demo;
  const sendOn = state.info && (state.info.demo || state.info.gmail_send);

  // ---- send: two clicks, reply only to the sender ----
  const blanksNote = el("span", { class: "send-warn" });
  const checkBox = el("input", { type: "checkbox" });
  const confirmBox = el("div", { class: "send-confirm", hidden: true },
    el("div", {}, el("b", {}, `Send this reply to ${e.sender_email || "the sender"}?`),
      " It cannot be undone." + (demo ? " (Demo: nothing really leaves.)" : "")),
    unverified ? el("div", { class: "small" }, "Sender checked: ", checkBox.checked ? "yes" : "no") : null,
    el("div", { class: "btn-row" },
      el("button", { class: "btn primary", onclick: () => act(item, { action: "send_reply", reply_body: textarea.value,
        confirm_send: true, sender_checked: checkBox.checked }, "Send") }, "Yes, send it"),
      el("button", { class: "btn quiet", onclick: () => { confirmBox.hidden = true; sendBtn.disabled = false; } }, "Cancel")));

  const blanks = () => (textarea ? (textarea.value.match(/\{[a-z_]+\}/g) || []) : []);

  // ---- "what to do" panel under the warnings: check the sender, then fill the amounts ----
  const firstName = (e.sender_name || "the client").split(" ")[0];
  const fillBtn = el("button", { class: "btn", type: "button", disabled: unverified, onclick: async () => {
    try {
      const r = await post(`/api/items/${encodeURIComponent(item.id)}/fill-amounts`,
        { body: textarea.value, sender_checked: checkBox.checked });
      textarea.value = r.body;
      textarea.dispatchEvent(new Event("input"));
      toast("Filled from the project records: " + Object.entries(r.values).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(", "));
    } catch (err) { toast(err.message, true); }
  } }, "Fill in the amounts from the project records");
  const fillRow = el("div", { class: "todo-step" },
    el("span", { class: "step-no" }, unverified ? "2" : "1"),
    el("div", {},
      el("div", {}, el("b", {}, "Missing amounts. "),
        "The draft has blanks like {contract_total}. The figures come from the project records ",
        `(${projectName(item.match && item.match.project_id)} on the Dashboard), never from the AI. `,
        "Fill them in, or delete those words from the draft."),
      el("div", { class: "btn-row" }, fillBtn)));
  checkBox.addEventListener("change", () => {
    fillBtn.disabled = !checkBox.checked;
    confirmBox.querySelector(".small") && (confirmBox.querySelector(".small").textContent = "Sender checked: " + (checkBox.checked ? "yes" : "no"));
  });
  const checkRow = unverified ? el("div", { class: "todo-step" },
    el("span", { class: "step-no" }, "1"),
    el("div", {},
      el("div", {}, el("b", {}, "Check the sender. "),
        `${e.sender_email} is not the address on file for ${firstName}. Make sure it is really them `,
        "(for example, call or text them, or check an earlier email from this address)."),
      el("label", { class: "check" }, checkBox, ` I checked: this is really ${firstName}`))) : null;
  const todo = (unverified || blanks().length) && pending
    ? el("div", { class: "todo" }, el("div", { class: "todo-title" }, "Before sending"), checkRow,
        blanks().length ? fillRow : null)
    : null;
  const sendBtn = d ? el("button", { class: "btn primary", onclick: () => {
    const b = blanks();
    if (b.length) { toast(`Fill in or delete ${[...new Set(b)].join(", ")} first - see "Before sending" on the card`, true); return; }
    if (unverified && !checkBox.checked) { toast(`Tick "I checked: this is really ${firstName}" first - see "Before sending" on the card`, true); return; }
    confirmBox.hidden = false; sendBtn.disabled = true;
  } }, demo ? "Send (demo)" : "Send") : null;
  const refreshBlanks = () => {
    const b = [...new Set(blanks())];
    blanksNote.textContent = b.length ? `Blanks to fill before sending: ${b.join(", ")} - see "Before sending" below` : "";
  };
  if (textarea) { textarea.addEventListener("input", refreshBlanks); refreshBlanks(); }
  if (sendBtn && (aiText || !sendOn)) {
    sendBtn.disabled = true;
    sendBtn.title = aiText ? "This email contains instructions aimed at an AI - reply from Gmail yourself"
      : "Sending is turned off: set PAPERTRAIL_GMAIL_SEND=1 in .env";
  }

  add(card,
    el("p", { class: "summary" }, p.summary || ""),
    el("dl", { class: "kv" }, el("dt", {}, "From"), el("dd", {}, `${e.sender_name || ""} <${e.sender_email || ""}>`),
      el("dt", {}, "Received"), el("dd", {}, (e.received_at || "-").replace("T", " "))),
    emailDetails(e, "Read the full email"),
    d ? el("div", { class: "draft" },
      el("h2", {}, "Reply draft"),
      el("dl", { class: "kv" }, el("dt", {}, "To"), el("dd", {}, `${d.to}  (always the sender - cannot be changed)`),
        el("dt", {}, "Subject"), el("dd", {}, d.subject),
        el("dt", {}, "Figures"), el("dd", {}, Object.keys(d.filled_by_code || {}).length ?
          "amounts filled in by code from the project records" : "no amounts in this draft")),
      el("label", { class: "field wide" }, "Edit before sending", textarea),
      blanksNote,
      flagList(d.flags),
      todo) : el("p", { class: "muted" }, "No reply draft for this email."),
    pending ? el("div", { class: "btn-row" },
      sendBtn,
      d ? el("button", { class: "btn", onclick: () => act(item, { action: "save_draft", reply_body: textarea.value }, "Save as draft") },
        state.info && state.info.gmail_drafts ? "Save to Gmail Drafts" : "Save as draft") : null,
      d ? el("button", { class: "btn", onclick: async () => {
        try { await navigator.clipboard.writeText(textarea.value); toast("Reply copied"); }
        catch (_) { textarea.select(); toast("Select the text and copy it with Ctrl+C", true); }
      } }, "Copy reply") : null,
      el("button", { class: "btn", onclick: () => openPaymentForm(item) }, "Record a payment..."),
      el("button", { class: "btn quiet danger-quiet", onclick: () => act(item, { action: "dismiss" }, "Dismiss") }, "Dismiss"),
      sendBtn && sendBtn.disabled ? el("span", { class: "muted small" }, sendBtn.title) : null) : null,
    pending && d ? confirmBox : null,
    outcomeBox(item), agentSteps(p.agent_steps));
  return card;
}

// ---------- suspicious / ask-project / payment cards ----------
function flagCard(item) {
  const p = item.payload;
  const card = cardShell(item, "Suspicious - do not act", (p.email && p.email.subject) || "Suspicious email",
    el("span", { class: "pill red" }, "blocked"), "flagcard");
  add(card, 
    el("p", { class: "summary" }, p.summary || ""),
    el("dl", { class: "kv" }, el("dt", {}, "Why"), el("dd", {}, p.reason || "-"),
      el("dt", {}, "From"), el("dd", {}, p.email ? `${p.email.sender_name} <${p.email.sender_email}>` : "-")),
    flagList(item.flags, true),
    item.status === "pending" ? el("div", { class: "btn-row" },
      el("button", { class: "btn", onclick: () => act(item, { action: "dismiss" }, "Dismiss") }, "Dismiss (nothing is filed)"),
      el("span", { class: "muted small" }, "Nothing in this email can be filed, paid or forwarded from here.")) : null,
    outcomeBox(item), emailDetails(p.email), agentSteps(p.agent_steps));
  return card;
}

function askCard(item) {
  const p = item.payload;
  const pending = item.status === "pending";
  const select = projectSelect("", !pending);
  const card = cardShell(item, "Which project?", (p.email && p.email.subject) || "Choose a project",
    el("span", { class: "pill amber" }, "needs you"));
  add(card, 
    el("p", { class: "summary" }, p.summary || ""),
    el("p", { class: "muted" }, "The agent could not tell the project: ", p.reason || ""),
    el("div", { class: "project-row" }, el("label", { class: "field" }, "Project", select),
      pending ? el("button", { class: "btn primary", onclick: () => act(item, { action: "assign", project_id: select.value || null }, "Assign project") }, "Assign project") : null,
      pending ? el("button", { class: "btn quiet danger-quiet", onclick: () => act(item, { action: "dismiss" }, "Dismiss") }, "Dismiss") : null),
    el("p", { class: "muted small" }, "The receipt card for this email will use your choice."),
    outcomeBox(item), emailDetails(p.email), agentSteps(p.agent_steps));
  return card;
}

function paymentCard(item) {
  const p = item.payload;
  const pending = item.status === "pending";
  const select = projectSelect(item.match && item.match.project_id, !pending);
  const amount = el("input", { type: "text", value: p.amount || "", disabled: !pending, class: "money" });
  const date = el("input", { type: "date", value: p.date || "", disabled: !pending });
  const card = cardShell(item, "Payment received", projectName(item.match && item.match.project_id),
    el("span", { class: "pill" }, money(p.amount)));
  add(card, 
    el("div", { class: "fields" },
      el("label", { class: "field" }, "Amount", amount), el("label", { class: "field" }, "Date", date),
      el("label", { class: "field" }, "Method", el("input", { type: "text", value: p.method || "", disabled: true })),
      el("label", { class: "field wide" }, "Note", el("input", { type: "text", value: p.note || "", disabled: true }))),
    el("div", { class: "project-row" }, el("label", { class: "field" }, "Project", select)),
    pending ? el("div", { class: "btn-row" },
      el("button", { class: "btn primary", onclick: () => {
        const edits = {};
        if (amount.value.trim() !== String(p.amount)) edits.amount = amount.value.trim();
        if (date.value !== p.date) edits.date = date.value;
        act(item, { action: "confirm", project_id: select.value || null, edits }, "Confirm payment");
      } }, "Confirm payment"),
      el("button", { class: "btn quiet danger-quiet", onclick: () => act(item, { action: "discard" }, "Discard") }, "Discard")) : null,
    outcomeBox(item));
  return card;
}

const RENDER = { receipt: receiptCard, quote: quoteCard, email: emailCard, flag: flagCard, ask_project: askCard, payment: paymentCard };
const INBOX_SECTIONS = [
  ["flag", "Suspicious - do not act"], ["ask_project", "Choose a project"], ["payment", "Payments to confirm"],
  ["quote", "Quotes"], ["email", "Client messages"],
];

// ---------- tabs ----------
async function loadList(tab) {
  const list = document.getElementById(`list-${tab}`);
  const items = await api(`/api/items?tab=${tab}&done=${state.showDone[tab]}`);
  list.replaceChildren();
  if (!items.length) {
    list.append(el("div", { class: "empty" }, tab === "receipts"
      ? "No receipts waiting. Upload one, or click \"Load new items\" after the pipeline has run."
      : "Inbox is clear. Click \"Load new items\" after the email agent has run."));
    return;
  }
  if (tab === "inbox") {
    for (const [kind, title] of INBOX_SECTIONS) {
      const group = items.filter((i) => i.kind === kind);
      if (!group.length) continue;
      list.append(el("div", { class: "section-title" }, `${title} (${group.length})`));
      group.forEach((i) => list.append(RENDER[i.kind](i)));
    }
  } else {
    items.forEach((i) => list.append(RENDER[i.kind](i)));
  }
}

// ---------- one project ----------
const pct = (v) => (v === null || v === undefined ? "-" : `${v}%`);

function bar(label, value, help, tone = "") {
  const fill = el("div", { class: "bar-fill " + tone });
  fill.style.width = `${Math.max(0, Math.min(100, Number(value) || 0))}%`;   // CSSOM: allowed by the CSP
  return el("div", { class: "insight" },
    el("div", { class: "insight-top" }, el("span", {}, label), el("b", {}, pct(value))),
    el("div", { class: "bar" }, fill),
    el("div", { class: "tile-help" }, help));
}

function table(cols, rows, empty) {
  if (!rows.length) return el("p", { class: "muted small pad" }, empty);
  return el("table", { class: "table" },
    el("thead", {}, el("tr", {}, cols.map(([, label, cls]) => el("th", { class: cls || null }, label)))),
    el("tbody", {}, rows.map((r) => el("tr", {}, cols.map(([key, , cls, fn]) =>
      el("td", { class: cls || null }, fn ? fn(r) : (r[key] ?? "")))))));
}

const fileLink = (link) => link
  ? el("a", { href: `/api/files/filed?path=${encodeURIComponent(link)}`, target: "_blank", rel: "noopener" }, "open")
  : el("span", { class: "muted" }, "-");

async function loadProject(id) {
  const box = document.getElementById("project-view");
  document.getElementById("dash-all").hidden = true;
  box.hidden = false;
  let d;
  try { d = await api(`/api/projects/${encodeURIComponent(id)}`); }
  catch (e) { box.replaceChildren(el("p", {}, e.message)); return; }
  const s = d.summary, i = d.insights, p = d.project;
  const tile = (label, value, help) => el("div", { class: "tile" }, el("div", { class: "tile-label" }, label),
    el("div", { class: "tile-value" + (Number(value) < 0 ? " neg" : "") }, money(value)), el("div", { class: "tile-help" }, help));
  const vendorRows = d.by_vendor.map((v) => {
    const fill = el("div", { class: "bar-fill" });
    fill.style.width = `${Math.max(0, Math.min(100, Number(v.share) || 0))}%`;
    return el("div", { class: "vendor" }, el("div", { class: "insight-top" }, el("span", {}, v.vendor),
      el("b", { class: "money" }, money(v.total))), el("div", { class: "bar" }, fill));
  });
  const section = (title, ...kids) => el("section", { class: "box" }, el("h2", {}, title), ...kids);

  box.replaceChildren(
    el("a", { href: "#dashboard", class: "back" }, "\u2190 All projects"),
    el("div", { class: "panel-head" },
      el("div", {}, el("h1", {}, p.name),
        el("div", { class: "muted small" }, [p.client, p.address, p.client_email].filter(Boolean).join(" \u00b7 ")))),
    el("div", { class: "tiles" },
      tile("Contract", s.contract, "agreed price"), tile("Received", s.received, "payments in"),
      tile("Pending", s.pending, "still to collect"), tile("Spent", s.spent, `${i.receipt_count} receipts & invoices`),
      tile("Profit so far", s.profit, "received - spent")),
    el("div", { class: "insights" },
      bar("Collected from client", i.collected_pct, `${money(s.received)} of ${money(s.contract)}`),
      bar("Costs vs contract", i.spent_of_contract_pct, `${money(s.spent)} spent of ${money(s.contract)}`,
        Number(i.spent_of_contract_pct) > 80 ? "warn" : ""),
      bar("Costs vs money received", i.spent_of_received_pct,
        Number(i.spent_of_received_pct) > 100 ? "spending more than has come in" : "share of payments already spent",
        Number(i.spent_of_received_pct) > 100 ? "danger" : ""),
      el("div", { class: "insight" },
        el("div", { class: "insight-top" }, el("span", {}, "Margin so far"), el("b", { class: Number(i.margin_pct) < 0 ? "neg" : "" }, pct(i.margin_pct))),
        el("div", { class: "tile-help" }, `Accepted quotes ${money(s.accepted_quotes)} \u00b7 contract left after spent + accepted quotes: `,
          el("b", {}, i.margin_after_quotes === null ? "-" : money(i.margin_after_quotes))),
        el("div", { class: "tile-help" }, `HST paid on receipts: ${money(i.hst_paid)}`),
        el("div", { class: "tile-help" }, `Last receipt: ${i.last_expense || "-"} \u00b7 last payment: ${i.last_payment || "-"}`))),
    el("div", { class: "two-col" },
      section("Where the money went", vendorRows.length ? el("div", { class: "vendors" }, vendorRows)
        : el("p", { class: "muted small" }, "No receipts filed yet.")),
      section(`Bills still to pay (${i.unpaid_count})`,
        table([["vendor", "Supplier"], ["invoice_no", "Invoice"], ["date", "Date"],
          ["total", "Amount", "num", (r) => money(r.total)], ["receipt_link", "File", null, (r) => fileLink(r.receipt_link)]],
          d.unpaid, "Nothing unpaid."))),
    d.waiting.length ? section(`Waiting for your review (${d.waiting.length})`,
      el("ul", { class: "waiting" }, d.waiting.map((w) => el("li", {},
        el("a", { href: `#${w.tab}` }, w.title || w.id), el("span", { class: "muted small" }, ` \u00b7 ${w.kind}${w.flags ? ` \u00b7 ${w.flags} to check` : ""}`))))) : null,
    section("Receipts & invoices", table([["date", "Date"], ["vendor", "Supplier"], ["invoice_no", "Invoice"],
      ["subtotal", "Subtotal", "num", (r) => money(r.subtotal)], ["hst", "HST", "num", (r) => money(r.hst)],
      ["total", "Total", "num", (r) => (r.is_refund ? "-" : "") + money(r.total)],
      ["payment_status", "Paid?", null, (r) => r.payment_status || "-"],
      ["category", "Type"], ["receipt_link", "File", null, (r) => fileLink(r.receipt_link)]], d.expenses, "No receipts filed yet.")),
    el("div", { class: "two-col" },
      section("Quotes", table([["supplier", "Supplier"], ["description", "For"], ["total", "Total", "num", (r) => money(r.total)],
        ["valid_until", "Valid until"], ["status", "Status"], ["quote_file", "File", null, (r) => fileLink(r.quote_file)]],
        d.quotes, "No quotes saved.")),
      section("Payments received", table([["date", "Date"], ["amount", "Amount", "num", (r) => money(r.amount)],
        ["method", "Method"], ["note", "Note"]], d.payments,
        "No payments recorded in the app yet (the registry's starting amount is included in Received)."))),
    section("Activity on this project", table([["created_at", "When", null, (r) => r.created_at.replace("T", " ").slice(0, 19)],
      ["action", "Action"], ["details", "Details", null, (r) => {
        const x = r.details || {};
        return [x.vendor || x.supplier, x.invoice_no, x.total != null ? money(x.total) : x.amount != null ? money(x.amount) : null,
          x.approved_by || x.by || x.sent_by ? `by ${x.approved_by || x.by || x.sent_by}` : null].filter(Boolean).join(" \u00b7 ");
      }]], d.activity, "Nothing yet.")),
  );
}

async function loadDashboard() {
  document.getElementById("dash-all").hidden = false;
  document.getElementById("project-view").hidden = true;
  const d = await api("/api/dashboard");
  const t = d.totals;
  const tile = (label, value, help) => el("div", { class: "tile" }, el("div", { class: "tile-label" }, label),
    el("div", { class: "tile-value" + (Number(value) < 0 ? " neg" : "") }, money(value)), el("div", { class: "tile-help" }, help));
  document.getElementById("tiles").replaceChildren(
    tile("Contracts", t.contract, "all projects"), tile("Received", t.received, "payments in"),
    tile("Pending", t.pending, "contract - received"), tile("Spent", t.spent, "filed receipts & invoices"),
    tile("Profit so far", t.profit, "received - spent"));
  const cols = [["name", "Project", false], ["client", "Client", false], ["contract", "Contract", true],
    ["received", "Received", true], ["pending", "Pending", true], ["spent", "Spent", true],
    ["profit", "Profit", true], ["unpaid_bills", "Bills still to pay", true], ["accepted_quotes", "Accepted quotes", true]];
  document.getElementById("dash-table").replaceChildren(
    el("thead", {}, el("tr", {}, cols.map(([, label, num]) => el("th", { class: num ? "num" : null }, label)))),
    el("tbody", {}, d.projects.map((p) => el("tr", {}, cols.map(([k, , num]) =>
      el("td", { class: (num ? "num" : "") + (num && Number(p[k]) < 0 ? " neg" : "") },
        k === "name" ? el("a", { href: `#project/${encodeURIComponent(p.project_id)}`, class: "project-link" }, p[k])
          : num ? money(p[k]) : p[k]))))),
    el("tfoot", {}, el("tr", {}, el("td", {}, "Total"), el("td", {}, ""),
      cols.slice(2).map(([k]) => el("td", { class: "num" }, money(t[k]))))));
}

async function loadLog() {
  const rows = await api("/api/log?limit=200");
  const fmt = (d) => typeof d === "object" && d ? Object.entries(d).map(([k, v]) => `${k}: ${v}`).join(" · ") : String(d ?? "");
  document.getElementById("log-table").replaceChildren(
    el("thead", {}, el("tr", {}, el("th", {}, "When"), el("th", {}, "Action"), el("th", {}, "Details"))),
    el("tbody", {}, rows.length ? rows.map((r) => el("tr", {}, el("td", {}, r.created_at.replace("T", " ").slice(0, 19)),
      el("td", {}, r.action), el("td", {}, fmt(r.details)))) : el("tr", {}, el("td", { colspan: 3 }, "Nothing logged yet."))));
}

async function refreshCounts() {
  const info = await api("/api/info");
  state.info = info;
  state.projects = info.projects;
  for (const k of ["receipts", "inbox"]) {
    const c = document.getElementById(`count-${k}`);
    c.textContent = info.counts[k];
    c.classList.toggle("has", info.counts[k] > 0);
  }
  document.getElementById("demo-badge").hidden = !info.demo;
}

function route() {
  const h = decodeURIComponent(location.hash.slice(1));
  if (h.startsWith("project/")) { state.project = h.slice(8); showTab("dashboard"); return true; }
  state.project = null;
  if (["receipts", "inbox", "upload", "dashboard", "activity"].includes(h)) { showTab(h); return true; }
  return false;
}

async function refresh() {
  try {
    await refreshCounts();
    if (state.tab === "receipts" || state.tab === "inbox") await loadList(state.tab);
    if (state.tab === "dashboard") await (state.project ? loadProject(state.project) : loadDashboard());
    if (state.tab === "activity") await loadLog();
    if (state.tab === "upload") fillPaymentProjects();
  } catch (e) { toast(e.message, true); }
}

function showTab(tab) {
  state.tab = tab;
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".panel").forEach((p) => (p.hidden = p.id !== `tab-${tab}`));
  refresh();
}

// ---------- upload + payment forms ----------
function fillPaymentProjects(selected) {
  const sel = document.getElementById("pay-project");
  const keep = selected ?? sel.value;
  sel.replaceChildren(el("option", { value: "" }, "- choose a project -"),
    ...state.projects.filter((p) => p.id !== "overhead").map((p) => el("option", { value: p.id }, `${p.name} (${p.client})`)));
  sel.value = keep || "";
}

function openPaymentForm(item) {
  const p = item.payload;
  const e = p.email || {};
  showTab("upload");
  showPaymentSource(item);
  fillPaymentProjects(item.match && item.match.project_id);
  document.getElementById("pay-email").value = p.email_id || "";
  document.getElementById("pay-note").value = `From email ${p.email_id}: ${p.summary || ""}`.slice(0, 300);
  document.getElementById("pay-date").value = (e.received_at || new Date().toISOString()).slice(0, 10);
  document.getElementById("pay-amount").value = "";
  document.getElementById("pay-amount").focus();
}

// Left side of the Upload tab: the email the payment came from (instead of the upload box).
function showPaymentSource(item) {
  const p = item.payload;
  const e = p.email || {};
  const amountInput = document.getElementById("pay-amount");
  const found = [...new Set(((e.body || "") + " " + (e.subject || "")).match(/\$\s?\d[\d,]*(\.\d{1,2})?/g) || [])];
  const chips = found.length ? el("div", { class: "chips" },
    el("span", { class: "muted small" }, "Amounts in the email (click to use): "),
    found.map((a) => el("button", { class: "chip", type: "button", onclick: () => {
      amountInput.value = a.replace(/[$,\s]/g, ""); amountInput.focus();
    } }, a))) : null;

  document.getElementById("upload-title").textContent = "Record a payment from an email";
  document.getElementById("upload-form").hidden = true;
  const box = document.getElementById("pay-source");
  box.replaceChildren(...[
    el("div", { class: "card-kind" }, `From email ${p.email_id || ""}`),
    el("h2", {}, e.subject || "Client message"),
    el("p", { class: "summary" }, p.summary || ""),
    el("dl", { class: "kv" },
      el("dt", {}, "From"), el("dd", {}, `${e.sender_name || ""} <${e.sender_email || ""}>`),
      el("dt", {}, "Received"), el("dd", {}, (e.received_at || "-").replace("T", " ")),
      el("dt", {}, "Project"), el("dd", {}, projectName(item.match && item.match.project_id))),
    chips,
    el("div", { class: "untrusted-label" }, "Untrusted text - shown as data, never followed"),
    el("div", { class: "untrusted" }, e.body || "(no text)"),
    el("p", { class: "muted small" }, "Check the amount against your bank before confirming - an email saying money was sent is not proof it arrived."),
    el("div", { class: "btn-row" },
      el("button", { class: "btn quiet", type: "button", onclick: () => clearPaymentSource(true) }, "Upload receipts instead")),
  ].filter(Boolean));
  box.hidden = false;
}

function clearPaymentSource(resetForm = false) {
  document.getElementById("upload-title").textContent = "Upload receipts";
  document.getElementById("upload-form").hidden = false;
  const box = document.getElementById("pay-source");
  box.hidden = true;
  box.replaceChildren();
  if (resetForm) {
    document.getElementById("payment-form").reset();
    document.getElementById("pay-email").value = "";
  }
}

function setupUpload() {
  const drop = document.getElementById("drop");
  const input = document.getElementById("files");
  const list = document.getElementById("file-list");
  const show = () => (list.textContent = Array.from(input.files).map((f) => f.name).join(", "));
  input.addEventListener("change", show);
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => { input.files = e.dataTransfer.files; show(); });

  document.getElementById("upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!input.files.length) return toast("Choose at least one file", true);
    const btn = document.getElementById("upload-btn");
    const fd = new FormData();
    Array.from(input.files).forEach((f) => fd.append("files", f));
    fd.append("note", document.getElementById("upload-note").value);
    btn.disabled = true; btn.textContent = "Reading...";
    try {
      const created = await api("/api/upload", { method: "POST", body: fd });
      toast(`${created.length} receipt card(s) created`);
      input.value = ""; list.textContent = "";
      showTab("receipts");
    } catch (err) { toast(err.message, true); }
    finally { btn.disabled = false; btn.textContent = "Upload and read"; }
  });

  document.getElementById("payment-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await post("/api/payments", {
        project_id: document.getElementById("pay-project").value,
        amount: document.getElementById("pay-amount").value,
        date: document.getElementById("pay-date").value,
        method: document.getElementById("pay-method").value,
        note: document.getElementById("pay-note").value,
        email_id: document.getElementById("pay-email").value,
      });
      e.target.reset();
      document.getElementById("pay-email").value = "";
      clearPaymentSource();
      toast("Payment card created - confirm it in the Inbox");
      showTab("inbox");
    } catch (err) { toast(err.message, true); }
  });
}

// ---------- start ----------
document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => {
  if (b.dataset.tab === "upload") clearPaymentSource(true);
  state.project = null;
  if (location.hash) history.replaceState(null, "", location.pathname);
  showTab(b.dataset.tab);
}));
window.addEventListener("hashchange", route);
document.querySelectorAll(".show-done").forEach((c) => c.addEventListener("change", () => {
  state.showDone[c.dataset.tab] = c.checked; refresh();
}));
document.getElementById("sync-btn").addEventListener("click", async () => {
  try {
    const r = await post("/api/sync", {});
    toast(r.added ? `${r.added} new card(s) loaded` : "No new items");
    await refresh();
  } catch (e) { toast(e.message, true); }
});
setupUpload();
if (!route()) refresh();
