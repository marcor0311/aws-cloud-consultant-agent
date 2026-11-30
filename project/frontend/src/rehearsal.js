import {renderMap} from "./operations-map.js";

const PHASE_NAMES = {
  scheduling: "Agenda",
  initial_meeting: "Reunión",
  preparation: "Preparación",
  manager_review: "Revisión de Stuart",
  "stage-1": "Engagement",
  "stage-2": "Dirección",
  "stage-3": "Arquitectura",
  "stage-4": "FinOps",
  "stage-5": "Ingeniería",
  "stage-6": "Informe ejecutivo",
  "project-opening": "Apertura",
  architecture: "Arquitectura",
  finops: "FinOps",
  engineering: "Ingeniería",
  "executive-report": "Informe ejecutivo",
};

const byId = (id) => document.getElementById(`rehearsal-${id}`);
const panel = document.getElementById("rehearsal");
const form = byId("form");
const field = byId("message");
const send = byId("send");
const error = byId("error");
const chat = byId("chat");
const localDate = new Intl.DateTimeFormat("es-CR", {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "America/Costa_Rica",
});
const money = new Intl.NumberFormat("es-CR", {style: "currency", currency: "USD"});
let currentState;
let waiting = false;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function append(author, text) {
  const line = element("p", "", "message");
  line.dataset.author = author;
  line.append(element("strong", author), document.createTextNode(text));
  chat.append(line);
  chat.scrollTop = chat.scrollHeight;
}

function renderRecords(list, items, empty) {
  list.replaceChildren();
  if (!items.length) {
    list.append(element("li", empty, "empty"));
    return;
  }
  for (const {title, text, code} of items) {
    const row = element("li");
    row.append(element("strong", title), element(code ? "code" : "small", text));
    list.append(row);
  }
}

function renderFields(list, rows) {
  list.replaceChildren();
  for (const [title, value] of rows) {
    list.append(element("dt", title), element("dd", String(value)));
  }
}

function showPackage(draft) {
  byId("review").hidden = !draft;
  if (!draft) return;
  const list = element("ul");
  for (const need of draft.needs) list.append(element("li", need.text));
  byId("package").replaceChildren(element("p", draft.summary), list);
  if (!draft.speaker_notes) return;
  const notes = element("details");
  notes.append(element("summary", "Guion de presentación"), element("pre", draft.speaker_notes));
  byId("package").append(notes);
}

function agentName(state) {
  return state.stage === "direction" || state.outcome ? "Agente 2 · Apertura" : "Agente 1 · Engagement";
}

function showStatus(state, animate = false) {
  currentState = state;
  renderMap(state, {animate});
  byId("case").textContent = state.case_id ? `Expediente ${state.case_id.slice(0, 8)}` : "";
  byId("case").title = state.case_id || "";
  byId("speaker").textContent = agentName(state);
  renderRecords(byId("mail"), state.mail.map((mail) => {
    const code = mail.subject === "Código de verificación";
    return {title: mail.subject, text: code ? mail.body : localDate.format(new Date(mail.body)), code};
  }), "Sin mensajes");
  renderRecords(byId("handoffs"), state.handoffs.map((handoff) => {
    const from = PHASE_NAMES[handoff.from_phase] || handoff.from_phase;
    const to = PHASE_NAMES[handoff.to_phase] || handoff.to_phase;
    const revision = handoff.revision ? ` · revisión ${handoff.revision}` : "";
    return {
      title: `${from} → ${to}`,
      text: (handoff.accepted_at ? "Acuse registrado" : "Entregado") + revision,
    };
  }), "Sin traspasos registrados");
  showPackage(state.package);
  const plan = state.confirmation;
  byId("confirmation").hidden = !plan;
  if (plan) {
    renderFields(byId("plan"), [
      ["Proyecto", plan.project],
      ["Posición", plan.queue_position],
      ["Presupuesto", money.format(plan.budget_usd)],
      ["Revisión", plan.revision],
      ["Repositorio", plan.repository],
      ["Archivos", plan.files.join(", ")],
      ["Issue", plan.architecture_issue.title],
      ["Arquitecto", plan.architect],
    ]);
  }
  const receipt = state.receipt;
  byId("receipt").hidden = !receipt;
  if (receipt) {
    renderFields(byId("delivery"), [
      ["Arquitecto", receipt.architecture_issue.assignee],
      ["Issue", `#${receipt.architecture_issue.number} · ${receipt.architecture_issue.title}`],
      ["Repositorio", receipt.repository.full_name],
      ["Revisión", receipt.approved_package.revision],
      ["Archivos", receipt.inputs.length],
    ]);
  }
  field.placeholder = {
    schedule: "Ej. el lunes a las 10:30",
    verify: "Código de la bandeja",
    meeting: "Una necesidad del negocio por línea",
  }[state.stage] || "Escribe tu respuesta";
  field.disabled = state.stage === "completed";
  send.disabled = field.disabled;
}

async function initialize() {
  try {
    const response = await fetch("/rehearsal/state", {cache: "no-store"});
    if (!response.ok || !response.headers.get("content-type")?.includes("application/json")) return;
    const state = await response.json();
    document.getElementById("offline").hidden = true;
    document.getElementById("mode").textContent = "Ensayo local";
    panel.hidden = false;
    append(agentName(state), state.reply);
    showStatus(state);
  } catch {
    document.getElementById("offline").textContent = "No se pudo conectar con el ensayo. Comprueba el servidor local y recarga.";
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = field.value.trim();
  if (!text || waiting || !currentState || send.disabled) return;
  waiting = true;
  send.disabled = true;
  field.readOnly = true;
  renderMap(currentState, {busy: true});
  error.hidden = true;
  try {
    const response = await fetch("/rehearsal/chat", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({text}),
    });
    if (!response.ok) {
      const detail = await response.json().catch(() => ({}));
      throw new Error(detail.detail || "No se pudo procesar el mensaje.");
    }
    const state = await response.json();
    const isCode = currentState.stage === "verify" && text.toLowerCase() !== "reenviar";
    append("Tú", isCode ? "••••••" : text);
    append(agentName(state), state.reply);
    field.value = "";
    showStatus(state, true);
  } catch (failure) {
    error.textContent = failure.message;
    error.hidden = false;
    send.disabled = false;
    renderMap(currentState);
  } finally {
    waiting = false;
    field.readOnly = false;
    field.focus();
  }
});

initialize();
