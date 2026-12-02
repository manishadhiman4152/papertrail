// PaperTrail ERP - review queue front end (Person 4, Manisha).
// SAFETY: every text from an email or a document is shown with textContent (never innerHTML),
// so nothing inside an email can run as code in this page.
"use strict";

const state = { info: null, projects: [], tab: "dashboard", showDone: { receipts: false, inbox: false } };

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
  const target = parent.body || parent;
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) target.append(c);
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
function flagSeverity(text, red) {
  const t = text.toLowerCase();
  if (t.includes("aimed at an ai") || t.includes("do not act") || t.includes("flagged")) return ["err", "Guard"];
  if (red || t.includes("duplicate") || t.includes("not filed") || t.includes("failed") || t.includes("did not match")
      || t.includes("missing") || t.includes("by hand")) return ["err", "Check"];
  if (t.startsWith("excluded") || t.includes("learned") || t.includes("only page 1")) return ["info", "Note"];
  return ["warn", "Warning"];
}

function flagList(flags, red = false, passedText = null) {
  if (!flags || !flags.length) {
    return passedText ? el("ul", { class: "flags" }, el("li", { class: "flag ok" }, el("b", {}, "Passed"), el("span", {}, passedText))) : null;
  }
  return el("ul", { class: "flags" }, flags.map((f) => {
    const [sev, label] = flagSeverity(f, red);
    return el("li", { class: `flag ${sev}` }, el("b", {}, label), el("span", {}, f));
  }));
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
  if (o.closed_quote) text += " · the accepted quote is now closed";
  return el("div", { class: "outcome" + (grey ? " grey" : "") }, text);
}

function cardShell(item, kindLabel, title, right, extraClass = "") {
  const done = item.status !== "pending";
  const guard = extraClass === "flagcard";
  const tag = done
    ? el("span", { class: item.status === "committed" ? "done-tag" : "muted small" },
        item.outcome && item.outcome.action === "send_reply" ? "Sent" : item.status === "committed" ? "Done" : "Discarded")
    : guard ? el("span", { class: "guard-tag" }, "Do not act") : el("span", { class: "decide-tag" }, "Needs your decision");
  const p = item.payload || {};
  const src = item.source === "upload" ? `Upload · ${p.source_file || ""}`
    : item.source === "manual" ? "Typed in" : p.email_id ? `Email ${p.email_id}${p.source_file ? " · " + p.source_file : ""}` : "";
  const body = el("div", { class: "card-b" }, el("h3", {}, title));
  const card = el("article", { class: `card ${extraClass}${done ? " done" : guard ? "" : " ready"}`, "data-id": item.id },
    el("div", { class: "card-h" }, tag, el("span", { class: "pill " + (guard ? "red" : "cls") }, kindLabel),
      done ? null : right, el("span", { class: "src" }, src)),
    body);
  card.body = body;
  return card;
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

  // Is this the invoice for an accepted quote? Filing it closes that quote.
  const norm = (x) => String(x || "").toLowerCase().replace(/[^a-z0-9]/g, "");
  const quoteSel = el("select", { disabled: !pending });
  const quoteHelp = el("span", { class: "suggest" });
  // shown only when the chosen project has an accepted quote that this invoice could close
  const quoteField = el("label", { class: "field" }, "This invoice is for", quoteSel);
  const fillQuotes = () => {
    const open = ((state.info && state.info.open_quotes) || []).filter((q) => q.project === select.value);
    quoteSel.replaceChildren(el("option", { value: "" }, "- not for a quote -"),
      ...open.map((q) => el("option", { value: q.review_id }, `${q.supplier} \u00b7 ${q.description} \u00b7 ${money(q.total)}`)));
    const same = open.filter((q) => norm(q.supplier).slice(0, 6) === norm(r.supplier).slice(0, 6));
    const best = same.find((q) => Number(q.total) === Number(r.total)) || same[0];
    quoteSel.value = best ? best.review_id : "";
    quoteField.hidden = !open.length;
    quoteHelp.textContent = best ? "Suggested: accepted quote from the same supplier - filing this invoice will close it"
      : open.length ? "Pick the quote if this invoice is for one; filing it closes that quote"
      : "No accepted quotes on this project, so this is filed as a normal expense. " +
        "(When a project has an accepted quote, you can mark this invoice as its invoice here.)";
  };
  select.addEventListener("change", fillQuotes);
  fillQuotes();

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
    act(item, { action: "confirm", project_id: select.value || null, edits, closes_quote: quoteSel.value || null }, "Confirm and file");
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
        fields, items, flagList(item.flags, false, "Amounts add up, no duplicate found, project suggestion below."),
        el("div", { class: "project-row" },
          el("label", { class: "field" }, "File under project", select), suggestion(item.match)),
        pending ? el("div", { class: "project-row quote-row" },
          quoteField, quoteHelp) : null,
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
    p.source_path ? el("a", { class: "small", href: `/api/items/${encodeURIComponent(item.id)}/source`, target: "_blank", rel: "noopener" },
      `Open the quote file (${p.source_file})`) : null,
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
  fillBtn.className = "btn auto";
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

// ---------- new enquiry: someone who is not a client yet ----------
function enquiryCard(item) {
  const p = item.payload;
  const q = p.enquiry || {};
  const d = p.draft;
  const e = p.email || {};
  const pending = item.status === "pending";
  const demo = state.info && state.info.demo;
  const sendOn = state.info && (state.info.demo || state.info.gmail_send);
  const card = cardShell(item, "New enquiry", e.subject || "New enquiry", el("span", { class: "pill" }, "not a client yet"));
  const textarea = d ? el("textarea", { disabled: !pending }) : null;
  if (textarea) textarea.value = d.body || "";
  const row = (label, value) => value ? [el("dt", {}, label), el("dd", {}, value)] : [];
  const confirmBox = el("div", { class: "send-confirm", hidden: true },
    el("div", {}, el("b", {}, `Send this reply to ${e.sender_email || "the sender"}?`),
      " It cannot be undone." + (demo ? " (Demo: nothing really leaves.)" : "")),
    el("div", { class: "btn-row" },
      el("button", { class: "btn primary", onclick: () => act(item, { action: "send_reply", reply_body: textarea.value,
        confirm_send: true }, "Send") }, "Yes, send it"),
      el("button", { class: "btn quiet", onclick: () => { confirmBox.hidden = true; sendBtn.disabled = false; } }, "Cancel")));
  const sendBtn = d ? el("button", { class: "btn primary", onclick: () => {
    if (/\{[a-z_]+\}/.test(textarea.value)) { toast("The reply still has blanks like {name} - fill them in first", true); return; }
    confirmBox.hidden = false; sendBtn.disabled = true;
  } }, demo ? "Send (demo)" : "Send") : null;
  if (sendBtn && !sendOn) { sendBtn.disabled = true; sendBtn.title = "Sending is turned off: set PAPERTRAIL_GMAIL_SEND=1 in .env"; }
  const lastName = (q.contact_name || e.sender_name || "").trim().split(/\s+/).slice(-1)[0] || "";
  const workWords = (q.work || "").split(/[:,;(]/)[0].trim().split(/\s+/).slice(0, 5).join(" ");
  const projectBtn = el("button", { class: "btn", type: "button", onclick: () => startProjectFrom({
    name: [lastName, workWords].filter(Boolean).join(" - ").slice(0, 80),
    client: q.contact_name || e.sender_name || "", client_email: e.sender_email || "", contract: "",
    aliases: [q.address, lastName].filter(Boolean).join(", ") }) }, "Start a New project...");
  add(card,
    el("p", { class: "summary" }, p.summary || ""),
    el("dl", { class: "kv" },
      ...row("Contact", `${q.contact_name || e.sender_name || ""} <${e.sender_email || ""}>`), ...row("Phone", q.phone),
      ...row("Wants", q.work), ...row("Address", q.address), ...row("When", q.timing), ...row("Budget", q.budget),
      ...row("Received", (e.received_at || "").replace("T", " "))),
    el("p", { class: "muted small" }, "Copied from the email as written. A price is your decision after the visit - the reply never gives one."),
    emailDetails(e, "Read the full email"),
    d ? el("div", { class: "draft" },
      el("h2", {}, "Reply draft"),
      el("dl", { class: "kv" }, el("dt", {}, "To"), el("dd", {}, `${d.to}  (always the sender - cannot be changed)`),
        el("dt", {}, "Subject"), el("dd", {}, d.subject),
        ...row("Written by", d.written_by)),
      el("label", { class: "field wide" }, "Edit before sending", textarea),
      flagList(d.flags)) : el("p", { class: "muted" }, "No reply draft for this email."),
    pending ? el("div", { class: "btn-row" },
      sendBtn,
      d ? el("button", { class: "btn", onclick: () => act(item, { action: "save_draft", reply_body: textarea.value }, "Save as draft") },
        state.info && state.info.gmail_drafts ? "Save to Gmail Drafts" : "Save as draft") : null,
      d ? el("button", { class: "btn", onclick: async () => {
        try { await navigator.clipboard.writeText(textarea.value); toast("Reply copied"); }
        catch (_) { textarea.select(); toast("Select the text and copy it with Ctrl+C", true); }
      } }, "Copy reply") : null,
      projectBtn,
      el("button", { class: "btn quiet danger-quiet", onclick: () => act(item, { action: "dismiss" }, "Not interested") }, "Not interested"),
      sendBtn && sendBtn.disabled ? el("span", { class: "muted small" }, sendBtn.title) : null) : null,
    pending && d ? confirmBox : null,
    outcomeBox(item), agentSteps(p.agent_steps));
  return card;
}

// ---------- suspicious / ask-project / payment cards ----------
function flagCard(item) {
  const p = item.payload;
  const card = cardShell(item, "Suspicious email", (p.email && p.email.subject) || "Suspicious email",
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

const RENDER = { receipt: receiptCard, quote: quoteCard, email: emailCard, enquiry: enquiryCard, flag: flagCard, ask_project: askCard, payment: paymentCard };
const INBOX_SECTIONS = [
  ["flag", "Suspicious - do not act"], ["enquiry", "New enquiries - not clients yet"], ["ask_project", "Choose a project"],
  ["payment", "Payments to confirm"], ["quote", "Quotes"], ["email", "Client messages"],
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

// ---------- charts (SVG built with DOM calls: nothing is parsed as HTML) ----------
const SVGNS = "http://www.w3.org/2000/svg";
function svg(tag, attrs = {}, ...kids) {
  const n = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) n.setAttribute(k, v);
  kids.flat().forEach((c) => c !== null && c !== undefined && n.append(c instanceof Node ? c : document.createTextNode(String(c))));
  return n;
}
const STATUS = { "on track": "good", "finished": "good", "at risk": "warning", "finished late": "warning", "behind": "critical" };
const STATUS_ICON = { good: "✓", warning: "⚠", critical: "●" };

function statusPill(status) {
  if (!status) return el("span", { class: "muted small" }, "no timeline");
  const tone = STATUS[status] || "warning";
  return el("span", { class: `status ${tone}` }, `${STATUS_ICON[tone]} ${status[0].toUpperCase()}${status.slice(1)}`);
}

function breakdown(rows, head, sub) {
  // rows: [{label, value}] with values > 0: a plain table of amounts and shares (no chart)
  const total = rows.reduce((a, b) => a + b.value, 0);
  return el("div", { class: "breakdown" },
    head ? el("div", { class: "breakdown-head" }, head) : null,
    sub ? el("div", { class: "tile-help" }, sub) : null,
    el("table", { class: "breakdown-table" }, rows.map((x) => el("tr", {},
      el("td", { class: "breakdown-name" }, x.label),
      el("td", { class: "num money" }, money(x.value)),
      el("td", { class: "num muted" }, `${((x.value / total) * 100).toFixed(1)}%`)))));
}

function contractBreakdown(s) {
  const contract = Number(s.contract), spent = Math.max(0, Number(s.spent)), quotes = Number(s.accepted_quotes);
  if (!contract) return el("p", { class: "muted small" }, "No contract on this project, so there is nothing to split.");
  const left = contract - spent - quotes;
  const rows = [{ label: "Spent so far", value: spent }, { label: "Accepted quotes (still to pay)", value: quotes }];
  if (left > 0) rows.push({ label: "Left = margin if no more costs", value: left });
  const shown = rows.filter((x) => x.value > 0);
  if (!shown.length) return el("p", { class: "muted small" }, "Nothing spent or committed yet.");
  return breakdown(shown, left >= 0 ? `${money(left)} of ${money(contract)} left` : `Over the contract by ${money(-left)}`,
    left >= 0 ? `${((left / contract) * 100).toFixed(1)}% of the contract is still margin` : "costs + accepted quotes exceed the contract");
}

function supplierBreakdown(byVendor, spent) {
  const pos = byVendor.filter((v) => Number(v.total) > 0);
  if (!pos.length) return el("p", { class: "muted small" }, "No receipts filed yet.");
  const top = pos.slice(0, 8).map((v) => ({ label: v.vendor, value: Number(v.total) }));
  const rest = pos.slice(8).reduce((a, v) => a + Number(v.total), 0);
  if (rest > 0) top.push({ label: `Other (${pos.length - 8} suppliers)`, value: rest });
  return breakdown(top, money(spent), `spent with ${pos.length} supplier${pos.length > 1 ? "s" : ""}`);
}

// ---------- timeline ----------
const fmtDay = (iso) => new Date(iso + "T00:00:00").toLocaleDateString("en-CA", { day: "numeric", month: "short" });

function timelineChart(t) {
  const D = (iso) => new Date(iso + "T00:00:00").getTime();
  const lo = D(t.start);
  const hiRaw = Math.max(D(t.promised_end), D(t.today), t.forecast_end ? D(t.forecast_end) : 0,
    ...t.milestones.map((m) => D(m.done || m.planned)));
  const hi = hiRaw + (hiRaw - lo) * 0.04;
  const W = 1000, L = 20, Rr = 20, x = (iso) => L + ((D(iso) - lo) / (hi - lo)) * (W - L - Rr);
  const y = 70, H = 150;
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "timeline", role: "img",
    "aria-label": `Timeline from ${t.start} to ${t.promised_end}, ${t.done} of ${t.total} milestones done, status ${t.status}` });

  // month ticks
  const d0 = new Date(lo); const ticks = [];
  for (let d = new Date(d0.getFullYear(), d0.getMonth() + 1, 1); d.getTime() <= hi; d.setMonth(d.getMonth() + 1)) ticks.push(new Date(d));
  ticks.forEach((d) => {
    const iso = d.toISOString().slice(0, 10), xx = x(iso);
    g.append(svg("line", { x1: xx, x2: xx, y1: 28, y2: 112, class: "tl-grid" }),
      svg("text", { x: xx + 4, y: 140, class: "tl-axis" }, d.toLocaleDateString("en-CA", { month: "short", year: d.getMonth() === 0 ? "numeric" : undefined })));
  });
  // planned window + elapsed
  g.append(svg("rect", { x: x(t.start), y: y - 6, width: x(t.promised_end) - x(t.start), height: 12, rx: 6, class: "tl-track" }));
  const elapsedEnd = D(t.today) < D(t.promised_end) ? t.today : t.promised_end;
  if (D(t.today) > lo) g.append(svg("rect", { x: x(t.start), y: y - 6, width: Math.max(0, x(elapsedEnd) - x(t.start)), height: 12, rx: 6, class: "tl-elapsed" }));
  if (D(t.today) > D(t.promised_end)) g.append(svg("rect", { x: x(t.promised_end), y: y - 6, width: x(t.today) - x(t.promised_end), height: 12, rx: 6, class: "tl-over" }));

  // promised, forecast, today markers
  const flag = (iso, cls, label, row) => g.append(
    svg("line", { x1: x(iso), x2: x(iso), y1: 22, y2: 112, class: cls }),
    svg("text", { x: x(iso), y: row, class: `tl-label ${cls}-text`, "text-anchor": x(iso) > W - 140 ? "end" : "middle" }, label));
  flag(t.promised_end, "tl-promised", `Promised ${fmtDay(t.promised_end)}`, 16);
  if (t.forecast_end && t.slip_days > 0) flag(t.forecast_end, "tl-forecast", `Forecast ${fmtDay(t.forecast_end)}`, 126);
  flag(t.today, "tl-today", `Today ${fmtDay(t.today)}`, t.forecast_end && Math.abs(x(t.forecast_end) - x(t.today)) < 90 && t.slip_days > 0 ? 16 : 126);
  g.append(svg("text", { x: x(t.start), y: 100, class: "tl-axis" }, `Start ${fmtDay(t.start)}`));

  // milestones: numbered markers at the planned date; a late finish is drawn as a line to the done date
  t.milestones.forEach((m, k) => {
    const cx = x(m.planned);
    const title = svg("title", {}, `${k + 1}. ${m.name} - planned ${m.planned}` +
      (m.done ? `, done ${m.done}` : "") + ` (${m.state}${m.days_late > 0 ? `, ${m.days_late} days` : ""})`);
    if (m.state === "done late") g.append(svg("line", { x1: cx, x2: x(m.done), y1: y, y2: y, class: "tl-late" }));
    g.append(svg("circle", { cx, cy: y, r: 9, class: `tl-m ${m.state.replace(/ /g, "-")}` }, title),
      svg("text", { x: cx, y: y + 4, "text-anchor": "middle", class: `tl-num ${m.state.replace(/ /g, "-")}` }, k + 1));
  });
  return g;
}

function milestoneState(m) {
  const map = { "done on time": ["good", "✓ Done on time"], "done late": ["warning", `⚠ Done ${m.days_late} day${m.days_late === 1 ? "" : "s"} late`],
    "overdue": ["critical", `● Overdue ${m.days_late} day${m.days_late === 1 ? "" : "s"}`], "upcoming": ["", "○ Upcoming"] };
  const [tone, label] = map[m.state] || ["", m.state];
  return el("span", { class: `status ${tone}` }, label);
}

async function saveSchedule(id, data) {
  try {
    await api(`/api/projects/${encodeURIComponent(id)}/schedule`,
      { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
    toast("Timeline saved");
    loadProject(id);
  } catch (e) { toast(e.message, true); }
}

function scheduleEditor(id, t) {
  const startIn = el("input", { type: "date", value: t ? t.start : "" });
  const endIn = el("input", { type: "date", value: t ? t.promised_end : "" });
  const rows = el("tbody", {});
  const addRow = (m = { name: "", planned: "", done: "" }) => {
    const tr = el("tr", {},
      el("td", {}, el("input", { type: "text", value: m.name, placeholder: "e.g. Framing", maxlength: 120, class: "ms-name" })),
      el("td", {}, el("input", { type: "date", value: m.planned, class: "ms-planned" })),
      el("td", {}, el("input", { type: "date", value: m.done || "", class: "ms-done" })),
      el("td", {}, el("button", { class: "btn quiet danger-quiet", type: "button", onclick: () => tr.remove() }, "Remove")));
    rows.append(tr);
  };
  (t ? t.milestones : []).forEach(addRow);
  if (!t) { addRow(); addRow(); }
  return el("div", { class: "editor" },
    el("div", { class: "fields" },
      el("label", { class: "field" }, "Start date", startIn),
      el("label", { class: "field" }, "Promised finish (to the client)", endIn)),
    el("table", { class: "table editor-table" },
      el("thead", {}, el("tr", {}, el("th", {}, "Milestone"), el("th", {}, "Planned date"), el("th", {}, "Done on (leave empty if not done)"), el("th", {}, ""))),
      rows),
    el("div", { class: "btn-row" },
      el("button", { class: "btn", type: "button", onclick: () => addRow() }, "+ Add milestone"),
      el("button", { class: "btn primary", type: "button", onclick: () => saveSchedule(id, {
        start: startIn.value, promised_end: endIn.value,
        milestones: [...rows.querySelectorAll("tr")].map((tr) => ({
          name: tr.querySelector(".ms-name").value, planned: tr.querySelector(".ms-planned").value,
          done: tr.querySelector(".ms-done").value || null })).filter((m) => m.name || m.planned) }) }, "Save timeline"),
      el("button", { class: "btn quiet", type: "button", onclick: () => loadProject(id) }, "Cancel")));
}

function timelineSection(id, t) {
  const body = el("div", {});
  const editBtn = el("button", { class: "btn", type: "button", onclick: () => {
    body.replaceChildren(scheduleEditor(id, t)); editBtn.hidden = true; } }, t ? "Edit timeline" : "Add timeline");
  const head = el("div", { class: "section-head" }, el("h2", {}, "Project timeline"),
    el("div", { class: "section-head-right" }, t ? statusPill(t.status) : null, editBtn));
  if (!t) {
    body.append(el("p", { class: "muted" }, "No timeline yet. Add the start date, the finish date promised to the client and the main milestones, then tick them off as the work is done."));
    return el("section", { class: "box" }, head, body);
  }
  const markDone = (k) => saveSchedule(id, { start: t.start, promised_end: t.promised_end,
    milestones: t.milestones.map((m, i) => ({ name: m.name, planned: m.planned, done: i === k ? t.today : m.done })) });
  const facts = el("div", { class: "tl-facts" },
    el("div", {}, el("b", {}, `${t.done} of ${t.total}`), " milestones done", el("div", { class: "tile-help" }, `plan expected ${t.planned_by_today} by today`)),
    el("div", {}, el("b", {}, `${t.time_pct}%`), " of the time used", el("div", { class: "tile-help" }, t.days_left >= 0 ? `${t.days_left} days to the promised date` : `${-t.days_left} days past the promised date`)),
    el("div", {}, el("b", {}, t.running_late_days ? `${t.running_late_days} days late` : "On schedule"), el("div", { class: "tile-help" }, "how late the work is running now")),
    el("div", {}, el("b", {}, t.forecast_end ? fmtDay(t.forecast_end) + " " + t.forecast_end.slice(0, 4) : "-"), " forecast finish",
      el("div", { class: "tile-help" }, t.slip_days > 0 ? `${t.slip_days} days after the promise` : "on or before the promise")),
    t.next ? el("div", {}, el("b", {}, "Next: "), t.next.name, el("div", { class: "tile-help" }, `planned ${t.next.planned}`)) : null);
  body.append(facts, el("div", { class: "tl-wrap" }, timelineChart(t)),
    el("div", { class: "tl-key" },
      el("span", {}, el("i", { class: "key good" }), "done on time"), el("span", {}, el("i", { class: "key warning" }), "done late"),
      el("span", {}, el("i", { class: "key critical" }), "overdue"), el("span", {}, el("i", { class: "key open" }), "upcoming"),
      el("span", {}, el("i", { class: "key line-promised" }), "promised date"), el("span", {}, el("i", { class: "key line-forecast" }), "forecast finish"),
      el("span", {}, el("i", { class: "key line-today" }), "today")),
    table([["n", "#", null, (r) => String(t.milestones.indexOf(r) + 1)], ["name", "Milestone"], ["planned", "Planned"],
      ["done", "Done", null, (r) => r.done || "-"], ["state", "Status", null, milestoneState],
      ["act", "", null, (r) => r.done ? "" : el("button", { class: "btn small-btn", type: "button",
        onclick: () => markDone(t.milestones.indexOf(r)) }, "Mark done today")]], t.milestones, "No milestones."));
  return el("section", { class: "box" }, head, body);
}

async function loadProject(id) {
  const box = document.getElementById("project-view");
  document.getElementById("dash-all").hidden = true;
  box.hidden = false;
  let d;
  try { d = await api(`/api/projects/${encodeURIComponent(id)}`); }
  catch (e) { box.replaceChildren(el("p", {}, e.message)); return; }
  const s = d.summary, i = d.insights, p = d.project;
  const tile = (label, value, help) => el("div", { class: "tile" }, el("div", { class: "tile-label" }, label),
    el("div", { class: "tile-value" + (Number(value) < 0 ? " neg" : ""), title: money(value) }, money(value)), el("div", { class: "tile-help" }, help));
  const section = (title, ...kids) => el("section", { class: "box" }, el("h2", {}, title), ...kids);

  box.replaceChildren(
    el("a", { href: "#dashboard", class: "back" }, "← All projects"),
    el("div", { class: "panel-head" },
      el("div", {}, el("h1", {}, p.name),
        el("div", { class: "muted small" }, [p.client, p.address, p.client_email].filter(Boolean).join(" · "))),
      d.schedule ? statusPill(d.schedule.status) : null),
    el("div", { class: "tiles" },
      tile("Contract", s.contract, "agreed price"), tile("Received", s.received, "payments in"),
      tile("Pending", s.pending, "still to collect"), tile("Spent", s.spent, `${i.receipt_count} receipts & invoices`),
      tile("Profit so far", s.profit, "received - spent")),
    el("div", { class: "insights three" },
      bar("Collected from client", i.collected_pct, `${money(s.received)} of ${money(s.contract)}`),
      bar("Costs vs contract", i.spent_of_contract_pct, `${money(s.spent)} spent of ${money(s.contract)}`,
        Number(i.spent_of_contract_pct) > 80 ? "warn" : ""),
      bar("Costs vs money received", i.spent_of_received_pct,
        Number(i.spent_of_received_pct) > 100 ? "spending more than has come in" : "share of payments already spent",
        Number(i.spent_of_received_pct) > 100 ? "danger" : "")),
    section("Ask about this project", askPanel(p.id)),
    timelineSection(p.id, d.schedule),
    el("div", { class: "two-col" },
      section("Contract: spent, committed and left", contractBreakdown(s)),
      section("Spending by supplier", supplierBreakdown(d.by_vendor, Number(s.spent)))),
    section(`Bills still to pay (${i.unpaid_count})`,
      table([["vendor", "Supplier"], ["invoice_no", "Invoice"], ["date", "Date"],
        ["total", "Amount", "num", (r) => money(r.total)], ["receipt_link", "File", null, (r) => fileLink(r.receipt_link)]],
        d.unpaid, "Nothing unpaid.")),
    d.waiting.length ? section(`Waiting for your review (${d.waiting.length})`,
      el("ul", { class: "waiting" }, d.waiting.map((w) => el("li", {},
        el("a", { href: `#${w.tab}` }, w.title || w.id), el("span", { class: "muted small" }, ` · ${w.kind}${w.flags ? ` · ${w.flags} to check` : ""}`))))) : null,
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
          x.approved_by || x.by || x.sent_by ? `by ${x.approved_by || x.by || x.sent_by}` : null].filter(Boolean).join(" · ");
      }]], d.activity, "Nothing yet.")),
  );
}

async function loadDashboard() {
  document.getElementById("dash-all").hidden = false;
  document.getElementById("project-view").hidden = true;
  const d = await api("/api/dashboard");
  const t = d.totals;
  const tile = (label, value, help) => el("div", { class: "tile" }, el("div", { class: "tile-label" }, label),
    el("div", { class: "tile-value" + (Number(value) < 0 ? " neg" : ""), title: money(value) }, money(value)), el("div", { class: "tile-help" }, help));
  document.getElementById("tiles").replaceChildren(
    tile("Contracts", t.contract, "all projects"), tile("Received", t.received, "payments in"),
    tile("Pending", t.pending, "contract - received"), tile("Spent", t.spent, "filed receipts & invoices"),
    tile("Profit so far", t.profit, "received - spent"));
  const cols = [["name", "Project", false], ["client", "Client", false], ["contract", "Contract", true],
    ["received", "Received", true], ["pending", "Pending", true], ["spent", "Spent", true],
    ["profit", "Profit", true], ["unpaid_bills", "Bills still to pay", true], ["accepted_quotes", "Accepted quotes", true],
    ["schedule", "Timeline", false]];
  const sched = d.schedule || {};
  document.getElementById("dash-table").replaceChildren(
    el("thead", {}, el("tr", {}, cols.map(([, label, num]) => el("th", { class: num ? "num" : null }, label)))),
    el("tbody", {}, d.projects.map((p) => el("tr", {}, cols.map(([k, , num]) =>
      el("td", { class: (num ? "num" : "") + (num && Number(p[k]) < 0 ? " neg" : "") },
        k === "name" ? el("a", { href: `#project/${encodeURIComponent(p.project_id)}`, class: "project-link" }, p[k])
          : k === "schedule" ? (sched[p.project_id] ? el("div", {}, statusPill(sched[p.project_id].status),
              el("div", { class: "tile-help" }, `due ${sched[p.project_id].promised_end}`)) : el("span", { class: "muted small" }, "-"))
          : num ? money(p[k]) : p[k]))))),
    el("tfoot", {}, el("tr", {}, el("td", {}, "Total"), el("td", {}, ""),
      cols.slice(2).map(([k, , num]) => el("td", { class: num ? "num" : "" }, num ? money(t[k]) : "")))));

  // flow strip, decisions, recent activity
  const c = (state.info && state.info.counts) || { receipts: 0, inbox: 0 };
  const [expenses, log] = await Promise.all([api("/api/ledger/Expenses"), api("/api/log?limit=6")]);
  const behind = Object.values(sched).filter((x) => x.status === "behind").length;
  const active = d.projects.filter((x) => Number(x.contract) > 0).length;
  document.getElementById("dash-eyebrow").textContent =
    new Date().toLocaleDateString("en-CA", { weekday: "short", month: "short", day: "numeric", year: "numeric" }) +
    ` · ${active} active project${active === 1 ? "" : "s"}`;
  const step = (cls, k, v, dsc, goto) => el("button", { class: cls, type: "button", onclick: () => goTo(goto) },
    el("span", { class: "k" }, k), el("span", { class: "v" }, String(v)), el("span", { class: "d" }, dsc));
  document.getElementById("flow").replaceChildren(
    step("a", "Email agent", c.inbox, "emails · quotes · payments", "inbox"),
    step("a", "Receipt pipeline", c.receipts, "read · checked · matched", "receipts"),
    step("h", "Review", c.receipts + c.inbox, "waiting for your click", c.receipts ? "receipts" : "inbox"),
    step("a", "Committed", expenses.length, "expense rows, append-only", "expenses"),
    step(behind ? "g" : "a", "Timelines", behind, behind ? "project(s) behind" : "nothing behind", "dashboard"));
  const dec = [["receipts", "Receipts to confirm", c.receipts], ["inbox", "Emails, quotes and payments to review", c.inbox]]
    .filter((x) => x[2]);
  document.getElementById("decisions").replaceChildren(dec.length
    ? el("ul", { class: "decisions" }, dec.map(([tab, label, n]) => el("li", {},
        el("button", { type: "button", onclick: () => goTo(tab) }, el("span", {}, label), el("span", { class: "num" }, String(n))))))
    : el("p", { class: "muted" }, "Nothing waiting. Upload a receipt or run the email agent."));
  document.getElementById("recent").replaceChildren(logList(log));
}

// ---------- activity log ----------
function logKind(action) {
  const a = action.toLowerCase();
  if (a.includes("discard") || a.includes("dismiss") || a.includes("chosen")) return "human";
  if (a.includes("filed") || a.includes("recorded") || a.includes("quote") || a.includes("sent") || a.includes("saved")
      || a.includes("closed")) return "commit";
  return "code";
}

function logList(rows) {
  if (!rows.length) return el("p", { class: "muted" }, "Nothing logged yet.");
  const fmt = (x) => {
    if (!x || typeof x !== "object") return String(x ?? "");
    return [x.vendor || x.supplier, x.invoice_no, x.total != null ? money(x.total) : x.amount != null ? money(x.amount) : null,
      x.project ? projectName(x.project) : x.project_id ? projectName(x.project_id) : null, x.to ? `to ${x.to}` : null,
      x.where || null, x.approved_by || x.by || x.sent_by || x.decided_by ? `by ${x.approved_by || x.by || x.sent_by || x.decided_by}` : null]
      .filter(Boolean).join(" · ") || (x.review_id || "");
  };
  return el("ul", { class: "log" }, rows.map((r) => el("li", {},
    el("time", {}, r.created_at.replace("T", " ").slice(5, 16)),
    el("span", { class: `tag ${logKind(r.action)}` }, r.action),
    el("span", { class: "m" }, fmt(r.details)))));
}

// ---------- sheets ----------
async function loadSheet(tab) {
  if (tab === "expenses") {
    const sel = document.getElementById("exp-filter");
    const keep = sel.value;
    sel.replaceChildren(el("option", { value: "" }, "All projects"),
      ...state.projects.map((x) => el("option", { value: x.id }, x.name)));
    sel.value = keep;
    const rows = (await api("/api/ledger/Expenses")).filter((r) => !sel.value || r.project === sel.value)
      .sort((a, b) => String(b.date).localeCompare(String(a.date)));
    const sum = (k) => rows.reduce((a, r) => a + (Number(r[k]) || 0) * (r.is_refund && k === "total" ? -1 : 1), 0);
    document.getElementById("exp-table").replaceChildren(
      el("thead", {}, el("tr", {}, ["Date", "Vendor", "Invoice", "Project", "Subtotal", "HST", "Total", "Status", "File"]
        .map((h, i) => el("th", { class: i >= 4 && i <= 6 ? "num" : null }, h)))),
      el("tbody", {}, rows.length ? rows.map((r) => el("tr", {},
        el("td", { class: "mono" }, r.date || ""), el("td", {}, r.vendor || ""), el("td", { class: "mono" }, r.invoice_no || ""),
        el("td", {}, projectName(r.project)), el("td", { class: "num" }, money(r.subtotal)), el("td", { class: "num" }, money(r.hst)),
        el("td", { class: "num" }, el("b", {}, (r.is_refund ? "-" : "") + money(r.total))),
        el("td", {}, el("span", { class: `pill ${r.payment_status || ""}` }, r.payment_status || "-")),
        el("td", { class: "path" }, r.receipt_link ? el("a", { href: `/api/files/filed?path=${encodeURIComponent(r.receipt_link)}`, target: "_blank", rel: "noopener" }, r.receipt_link) : "-")))
        : el("tr", {}, el("td", { colspan: 9, class: "muted" }, "No expense rows yet. Confirm a receipt to add one."))),
      el("tfoot", {}, el("tr", {}, el("td", { colspan: 4 }, `${rows.length} rows`), el("td", { class: "num" }, money(sum("subtotal"))),
        el("td", { class: "num" }, money(sum("hst"))), el("td", { class: "num" }, money(sum("total"))), el("td", { colspan: 2 }, ""))));
  }
  if (tab === "quotes") {
    const rows = await api("/api/ledger/Quotes");
    document.getElementById("quote-table").replaceChildren(
      el("thead", {}, el("tr", {}, ["Supplier", "For", "Project", "Amount", "Total", "Valid until", "Status", "Closed by"]
        .map((h, i) => el("th", { class: i === 3 || i === 4 ? "num" : null }, h)))),
      el("tbody", {}, rows.length ? rows.map((r) => el("tr", {}, el("td", {}, r.supplier || ""), el("td", { class: "muted" }, r.description || ""),
        el("td", {}, projectName(r.project)), el("td", { class: "num" }, money(r.amount)), el("td", { class: "num" }, el("b", {}, money(r.total))),
        el("td", { class: "mono" }, r.valid_until || "-"), el("td", {}, el("span", { class: `pill ${r.status}` }, r.status || "-")),
        el("td", { class: "mono" }, r.closed_by_invoice || "")))
        : el("tr", {}, el("td", { colspan: 8, class: "muted" }, "No quotes saved yet."))));
  }
  if (tab === "payments") {
    const rows = (await api("/api/ledger/Payments")).sort((a, b) => String(b.date).localeCompare(String(a.date)));
    document.getElementById("pay-table").replaceChildren(
      el("thead", {}, el("tr", {}, ["Date", "Project", "Method", "Note", "Amount"].map((h, i) => el("th", { class: i === 4 ? "num" : null }, h)))),
      el("tbody", {}, rows.length ? rows.map((r) => el("tr", {}, el("td", { class: "mono" }, r.date || ""), el("td", {}, projectName(r.project)),
        el("td", {}, r.method || ""), el("td", { class: "muted" }, r.note || ""), el("td", { class: "num" }, el("b", {}, money(r.amount)))))
        : el("tr", {}, el("td", { colspan: 5, class: "muted" }, "No payments confirmed in the app yet."))));
  }
}

// ---------- Ask the documents (RAG, read-only) ----------
const ASK_EXAMPLES = {
  project: ["What is included in the price?", "What does the contract say about change orders?",
            "How long is the warranty?", "How much is still to collect?"],
  all: ["What is the restocking fee at Kitchener Lumber?", "How do we confirm new bank details?",
        "What is the total of the Northline quote Q-774?"],
};
const KIND_LABEL = { contract: "Contract", document: "Project document", policy: "Company document",
  email: "Email", attachment: "Email attachment", filed: "Filed document" };

function citationItem(c) {
  const passage = el("div", { class: "passage", hidden: true }, c.text);
  const scope = c.project_id ? projectName(c.project_id) : (c.kind === "policy" ? "Company-wide" : "Not linked to a project");
  return el("li", { class: "cite" + (c.cited ? " used" : "") },
    el("div", { class: "cite-h" },
      el("span", { class: "cite-n num" }, `[${c.n}]`),
      el("b", {}, c.title),
      el("span", { class: "muted small" }, ` · ${c.section} · ${KIND_LABEL[c.kind] || c.kind} · ${scope}`),
      c.kind === "email" ? null : el("span", { class: "muted small mono-path" }, ` · ${c.source}`),
      c.cited ? null : el("span", { class: "muted small" }, " · also found, not used in the answer")),
    el("p", { class: "snippet muted" }, c.snippet),
    el("div", { class: "row" },
      el("button", { class: "btn ghost small-btn", type: "button", onclick: (e) => {
        passage.hidden = !passage.hidden; e.target.textContent = passage.hidden ? "Show passage" : "Hide passage"; } }, "Show passage"),
      c.kind === "email" ? el("a", { href: "#inbox", class: "small" }, `Open the inbox (${c.source})`)
        : el("a", { href: `/api/ask/source/${encodeURIComponent(c.id)}`, target: "_blank", rel: "noopener", class: "small" }, "Open file")),
    passage);
}

function renderAnswer(r) {
  const meta = [`Answered by: ${r.answered_by}`, `search: ${r.search}`, `scope: ${r.scope.label}`];
  const out = [
    el("div", { class: "answer" + (r.found ? "" : " none") },
      el("p", { class: "eyebrow" }, r.found ? "Answer" : "Not found"),
      el("p", { class: "answer-text" }, r.answer),
      el("p", { class: "muted small" }, meta.join(" · "))),
  ];
  if (r.ledger) {
    const f = r.ledger.figures;
    out.push(el("div", { class: "ask-ledger" },
      el("p", { class: "eyebrow" }, `From the ledger · ${r.ledger.name} · exact, by code`),
      el("div", { class: "kv-row" }, ["contract", "received", "pending", "spent", "unpaid_bills"].map((k) =>
        el("div", {}, el("span", { class: "muted small" }, k === "pending" ? "still to collect" : k.replace("_", " ")),
          el("b", { class: "num" }, money(f[k])))))));
  }
  if (r.notes && r.notes.length) out.push(flagList(r.notes));
  if (r.citations.length) {
    out.push(el("div", {}, el("p", { class: "eyebrow" }, `Sources (${r.citations.length})`),
      el("ol", { class: "cites" }, r.citations.map(citationItem))));
  }
  if (r.set_aside && r.set_aside.length) {
    out.push(el("div", {}, el("p", { class: "eyebrow" }, "Set aside: contains text aimed at an AI (shown as data, not used)"),
      el("ul", { class: "flags" }, r.set_aside.map((c) => el("li", { class: "flag err" }, el("b", {}, "Guard"),
        el("span", {}, `${c.title} · ${c.section}: "${c.flags.join('", "')}"`))))));
  }
  return out;
}

function askPanel(fixedProject = null) {
  const input = el("input", { type: "text", class: "ask-input", maxlength: 500, "aria-label": "Your question",
    placeholder: fixedProject ? "e.g. Is the vanity included in the price?" : "e.g. What is the restocking fee at Kitchener Lumber?" });
  const scope = fixedProject ? null : el("select", { class: "btn", "aria-label": "Scope" },
    el("option", { value: "" }, "All projects"),
    state.projects.filter((p) => p.id !== "overhead").map((p) => el("option", { value: p.id }, p.name)));
  const mode = el("select", { class: "btn", "aria-label": "Search mode", title: "How the documents are searched" },
    el("option", { value: "auto" }, "Best available search"), el("option", { value: "keyword" }, "Keyword only (offline)"),
    el("option", { value: "embeddings" }, "Embeddings only"), el("option", { value: "hybrid" }, "Hybrid"));
  const out = el("div", { class: "ask-out", "aria-live": "polite" });
  const btn = el("button", { class: "btn auto", type: "submit" }, "Ask");
  async function run() {
    const q = input.value.trim();
    if (!q) { input.focus(); return; }
    btn.disabled = true; btn.textContent = "Searching...";
    try {
      const r = await post("/api/ask", { question: q, project_id: fixedProject || (scope && scope.value) || null, mode: mode.value });
      out.replaceChildren(...renderAnswer(r));
    } catch (e) { out.replaceChildren(el("p", { class: "muted" }, e.message)); }
    finally { btn.disabled = false; btn.textContent = "Ask"; }
  }
  const examples = ASK_EXAMPLES[fixedProject ? "project" : "all"];
  return el("div", { class: "ask" },
    el("form", { class: "ask-form", onsubmit: (e) => { e.preventDefault(); run(); } }, input, scope, mode, btn),
    el("div", { class: "chips" }, el("span", { class: "muted small" }, "Try:"),
      examples.map((q) => el("button", { class: "chip", type: "button", onclick: () => { input.value = q; run(); } }, q))),
    el("p", { class: "muted small" }, "Read-only: answers come from contracts, emails and filed documents, with their sources. " +
      "Amounts owed come from the ledger. Nothing is filed or sent from here."),
    out);
}

async function loadAsk() {
  const box = document.getElementById("ask-box");
  if (!box.dataset.ready) { box.replaceChildren(askPanel(null)); box.dataset.ready = "1"; }
  try {
    const s = await api("/api/ask/status");
    // which search is used, in plain words; the technical reason is in the tooltip
    const meaning = s.embeddings === "ready" ? "search by meaning: on"
      : s.embeddings === "not tried" ? "search by meaning: checked at the first question"
      : "search: keywords (search by meaning is off - see the README)";
    const line = document.getElementById("ask-status");
    line.textContent = `${s.documents} documents, ${s.chunks} passages indexed` +
      (s.flagged ? ` · ${s.flagged} passages with text aimed at an AI are never used` : "") + ` · ${meaning}`;
    line.title = s.embeddings === "ready" ? "Embeddings are used together with keyword search (hybrid)."
      : `Embeddings: ${s.embeddings}. Keyword search works without them.`;
  } catch (e) { /* status is optional */ }
}

async function loadLog() {
  document.getElementById("log-list").replaceChildren(logList(await api("/api/log?limit=200")));
}

async function refreshCounts() {
  const info = await api("/api/info");
  state.info = info;
  state.projects = info.projects;
  for (const k of ["receipts", "inbox"]) {
    const c = document.getElementById(`count-${k}`);
    c.textContent = info.counts[k];
    c.classList.toggle("has", info.counts[k] > 0);
    c.hidden = info.counts[k] === 0;
  }
  document.getElementById("demo-badge").hidden = !info.demo;
}

const TABS = ["dashboard", "receipts", "inbox", "upload", "expenses", "quotes", "payments", "activity", "ask"];

function goTo(tab) {
  if (tab === "upload") clearPaymentSource(true);
  state.project = null;
  if (location.hash) history.replaceState(null, "", location.pathname);
  showTab(tab);
}

function route() {
  const h = decodeURIComponent(location.hash.slice(1));
  if (h.startsWith("project/")) { state.project = h.slice(8); showTab("dashboard"); return true; }
  state.project = null;
  if (TABS.includes(h)) { showTab(h); return true; }
  return false;
}

async function refresh() {
  try {
    await refreshCounts();
    if (state.tab === "receipts" || state.tab === "inbox") await loadList(state.tab);
    if (state.tab === "dashboard") await (state.project ? loadProject(state.project) : loadDashboard());
    if (state.tab === "activity") await loadLog();
    if (state.tab === "ask") await loadAsk();
    if (["expenses", "quotes", "payments"].includes(state.tab)) await loadSheet(state.tab);
    if (state.tab === "upload") fillPaymentProjects();
  } catch (e) { toast(e.message, true); }
}

function showTab(tab) {
  state.tab = tab;
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".view").forEach((p) => (p.hidden = p.id !== `tab-${tab}`));
  window.scrollTo(0, 0);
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
document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => goTo(b.dataset.tab)));
document.querySelectorAll("[data-goto]").forEach((b) => b.addEventListener("click", () => goTo(b.dataset.goto)));
document.getElementById("exp-filter").addEventListener("change", () => loadSheet("expenses"));

// ---------- New project (Dashboard) and Add a quote (Quotes) ----------
function toggleForm(formId, show) {
  const f = document.getElementById(formId);
  f.hidden = !show;
  if (show) { const first = f.querySelector("input"); if (first) first.focus(); }
  else { f.reset(); f.querySelectorAll(".filled").forEach((x) => x.classList.remove("filled")); }
}
document.getElementById("new-project-btn").addEventListener("click", () => toggleForm("new-project-form", true));
document.getElementById("new-project-cancel").addEventListener("click", () => toggleForm("new-project-form", false));
document.getElementById("new-project-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const data = Object.fromEntries(new FormData(e.target).entries());
  try {
    const p = await post("/api/projects", data);
    toggleForm("new-project-form", false);
    toast(`Project "${p.name}" added - add its timeline on its page`);
    await refreshCounts();
    location.hash = `project/${encodeURIComponent(p.id)}`;
  } catch (err) { toast(err.message, true); }
});

document.getElementById("new-quote-btn").addEventListener("click", () => {
  const sel = document.getElementById("quote-project");
  sel.replaceChildren(el("option", { value: "" }, "- choose later on the card -"),
    ...state.projects.map((x) => el("option", { value: x.id }, `${x.name} (${x.client})`)));
  toggleForm("new-quote-form", true);
});
document.getElementById("new-quote-cancel").addEventListener("click", () => {
  toggleForm("new-quote-form", false); document.getElementById("quote-read").hidden = true;
});

// Choosing the quote file reads it and fills the form (nothing is saved until the card is confirmed)
const QUOTE_FIELD_LABEL = { supplier: "supplier", amount: "amount", tax: "tax", valid_until: "valid until",
  description: "what it is for", project_id: "project" };
document.getElementById("quote-file").addEventListener("change", async (e) => {
  const file = e.target.files && e.target.files[0];
  const box = document.getElementById("quote-read");
  const form = document.getElementById("new-quote-form");
  form.querySelectorAll(".filled").forEach((x) => {       // clear what the previous file filled in
    x.value = x.name === "tax" ? "plus_tax" : ""; x.classList.remove("filled");
  });
  if (!file) { box.hidden = true; return; }
  box.hidden = false; box.classList.remove("warn"); box.replaceChildren(el("span", {}, "Reading the quote..."));
  const fd = new FormData(); fd.append("file", file);
  let r;
  try { r = await api("/api/quotes/read", { method: "POST", body: fd }); }
  catch (err) { box.classList.add("warn"); box.replaceChildren(el("span", {}, `Could not read the file: ${err.message}`)); return; }
  const notes = (r.notes || []).map((n) => el("span", {}, n));
  if (r.kind === "our_quote") {
    box.classList.add("warn");
    const p = r.project || {};
    const summary = [p.client && `client ${p.client}`, p.contract && `price ${money(p.contract)}`, p.name && `job "${p.name}"`]
      .filter(Boolean).join(", ");
    box.replaceChildren(...notes, summary ? el("span", {}, `Read (${r.read_by}): ${summary}.`) : null,
      el("div", { class: "row" },
        el("button", { class: "btn primary", type: "button", onclick: () => startProjectFrom(p) }, "Start a New project with these details"),
        el("button", { class: "btn ghost", type: "button", onclick: () => { box.hidden = true; } }, "It is a supplier quote - keep this form")));
    return;
  }
  const filled = [];
  for (const [name, value] of Object.entries(r.fields || {})) {
    const input = form.elements[name];
    if (!input || !value) continue;
    if (name === "project_id" && ![...input.options].some((o) => o.value === value)) continue;
    input.value = value; input.classList.add("filled"); filled.push(QUOTE_FIELD_LABEL[name] || name);
  }
  if (!filled.length) box.classList.add("warn");
  box.replaceChildren(
    el("span", {}, filled.length ? `Filled from the file (${r.read_by}): ${filled.join(", ")}. Check every field before creating the card.`
      : `Nothing could be read from this file (${r.read_by}): type the details.`), ...notes);
  if (notes.length) box.classList.add("warn");
});

function startProjectFrom(p) {
  toggleForm("new-quote-form", false);
  document.getElementById("quote-read").hidden = true;
  goTo("dashboard");
  setTimeout(() => {
    toggleForm("new-project-form", true);
    const f = document.getElementById("new-project-form");
    for (const [name, value] of Object.entries({ name: p.name, client: p.client, client_email: p.client_email,
      contract: p.contract, aliases: p.aliases })) {
      if (value && f.elements[name]) { f.elements[name].value = value; f.elements[name].classList.add("filled"); }
    }
    toast(p.contract ? "Filled from the quote - add the client's email and check the contract amount"
      : "Filled from the enquiry - add the contract amount once the price is agreed");
  }, 150);
}
document.getElementById("new-quote-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const file = fd.get("file");
  if (!file || !file.name) fd.delete("file");
  try {
    await api("/api/quotes", { method: "POST", body: fd });
    toggleForm("new-quote-form", false);
    toast("Quote card created - confirm it in the Inbox");
    goTo("inbox");
  } catch (err) { toast(err.message, true); }
});

// light / dark (remembered per browser when storage is available)
function applyTheme(theme) {
  if (theme) document.documentElement.setAttribute("data-theme", theme);
  const dark = theme ? theme === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
  document.getElementById("theme-btn").textContent = dark ? "Light" : "Dark";
}
let savedTheme = null;
try { savedTheme = localStorage.getItem("pt-theme"); } catch (_) { /* storage blocked */ }
applyTheme(savedTheme);
document.getElementById("theme-btn").addEventListener("click", () => {
  const dark = document.documentElement.getAttribute("data-theme") === "dark" ||
    (!document.documentElement.getAttribute("data-theme") && window.matchMedia("(prefers-color-scheme: dark)").matches);
  const next = dark ? "light" : "dark";
  applyTheme(next);
  try { localStorage.setItem("pt-theme", next); } catch (_) { /* fine */ }
  if (state.tab === "dashboard" && state.project) loadProject(state.project);
});
// ---------- Figures fit their boxes ----------
// Money tiles and pipeline counts never wrap: each row of tiles gets the largest size (max 22px)
// at which every figure in that row fits on one line.
function fitFigures() {
  document.querySelectorAll(".tiles, .kpis, .flow").forEach((row) => {
    const figs = [...row.querySelectorAll(".tile-value, .v")];
    if (!figs.length || !row.offsetParent) return;
    figs.forEach((f) => { f.style.fontSize = ""; });
    let size = Math.min(...figs.map((f) => parseFloat(getComputedStyle(f).fontSize)));
    const fits = () => figs.every((f) => f.scrollWidth <= f.clientWidth + 1);
    figs.forEach((f) => { f.style.fontSize = size + "px"; });
    while (!fits() && size > 11) {
      size -= 0.5;
      figs.forEach((f) => { f.style.fontSize = size + "px"; });
    }
  });
}
let fitTimer = null;
function fitSoon() { clearTimeout(fitTimer); fitTimer = setTimeout(fitFigures, 30); }
new MutationObserver(fitSoon).observe(document.getElementById("main") || document.body, { childList: true, subtree: true });
window.addEventListener("resize", fitSoon);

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
// ---------- Email agent: runs in the background, the page shows where it is ----------
let agentTimer = null;
let agentSeen = 0;
function agentUi(p) {
  const btn = document.getElementById("agent-btn");
  const stop = document.getElementById("agent-stop");
  const status = document.getElementById("agent-status");
  status.classList.remove("err");
  if (p.running) {
    const where = p.total ? `${p.index} of ${p.total}` : "starting";
    btn.disabled = true; btn.textContent = `Agent working... ${where}`;
    stop.hidden = false; stop.disabled = !!p.stop_requested;
    stop.textContent = p.stop_requested ? "Stopping after this email..." : "Stop after this email";
    const secs = p.current ? Math.round(Date.now() / 1000 - p.current.since) : 0;
    status.hidden = false;
    status.textContent = p.current
      ? `Reading ${p.current.email_id}: ${p.current.subject} (${secs} s) \u00b7 ${p.cards} card(s) made so far` +
        (p.errors.length ? ` \u00b7 ${p.errors.length} problem(s)` : "")
      : "Starting the email agent...";
  } else {
    btn.disabled = false; btn.textContent = "Run email agent";
    stop.hidden = true;
  }
}
async function pollAgent() {
  let p;
  try { p = await api("/api/agent/progress"); } catch (e) { agentTimer = setTimeout(pollAgent, 3000); return; }
  agentUi(p);
  if ((p.processed || []).length !== agentSeen) { agentSeen = (p.processed || []).length; refresh(); }
  if (p.running) { agentTimer = setTimeout(pollAgent, 1500); return; }
  agentTimer = null;
  const status = document.getElementById("agent-status");
  if (p.error) {
    status.hidden = false; status.classList.add("err"); status.textContent = p.error;
    toast(p.error, true);
  } else if (p.started) {
    const parts = [`${p.processed.length} email(s) read`, `${p.cards} card(s) made`];
    if (p.skipped) parts.push(`${p.skipped} already done`);
    if (p.stopped) parts.push("stopped early");
    status.hidden = false;
    status.textContent = "Email agent finished: " + parts.join(" \u00b7 ") +
      (p.errors.length ? ` \u00b7 ${p.errors.length} problem(s): ${p.errors.join("; ")}` : "");
    if (p.errors.length) status.classList.add("err");
    toast(parts.join(" \u00b7 "));
  }
  refresh();
}
document.getElementById("agent-btn").addEventListener("click", async () => {
  const btn = document.getElementById("agent-btn");
  btn.disabled = true; btn.textContent = "Agent working...";
  try {
    const p = await post("/api/agent/start", { source: document.getElementById("agent-source").value });
    agentSeen = 0;
    agentUi(p);
    if (!agentTimer) pollAgent();
  } catch (e) { toast(e.message, true); btn.disabled = false; btn.textContent = "Run email agent"; }
});
document.getElementById("agent-stop").addEventListener("click", async () => {
  try { agentUi(await post("/api/agent/stop", {})); } catch (e) { toast(e.message, true); }
});
api("/api/agent/progress").then((p) => { if (p.running) { agentSeen = (p.processed || []).length; pollAgent(); } }).catch(() => {});
setupUpload();
if (!route()) showTab("dashboard");
