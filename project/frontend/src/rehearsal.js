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
const approve = byId("approve");
const assignment = byId("assignment");
const architect = byId("architect");
const error = byId("error");
const chat = byId("chat");
const localDate = new Intl.DateTimeFormat("es-CR", {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "America/Costa_Rica",
});
const money = new Intl.NumberFormat("es-CR", {style: "currency", currency: "USD"});
const APPROVAL_LABELS = {
  confirm_client: "Confirmar código",
  confirm_slot: "Confirmar cita",
  review: "Aprobar presentación",
  script: "Aprobar guion y entregar",
  confirm_creation: "Confirmar apertura",
};
// Visible checkpoints of each agent so the audience can follow the demo.
const STEPS = {
  agent1: [
    ["Cliente", ["identify", "confirm_client"]],
    ["Verificación", ["verify"]],
    ["Horario", ["slot", "confirm_slot"]],
    ["Reunión", ["meeting"]],
    ["Revisión", ["review", "script"]],
  ],
  agent2: [
    ["Junta", ["board"]],
    ["Apertura", ["direction", "confirm_creation"]],
    ["Arquitectura", []],
  ],
};
const started = new Map();
let currentState;
let lastReply = "";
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
  if (author !== "Tú") lastReply = text;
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
  for (const need of draft.needs) list.append(element("li", typeof need === "string" ? need : need.text));
  byId("package").replaceChildren(element("p", draft.summary), list);
  const slides = element("details");
  slides.append(element("summary", "Vista previa de la presentación"));
  for (const slide of draft.presentation) {
    const bullets = element("ul");
    for (const bullet of slide.bullets) bullets.append(element("li", bullet));
    slides.append(element("h4", slide.title), bullets);
  }
  byId("package").append(slides);
  if (!draft.speaker_notes) return;
  const notes = element("details");
  notes.append(element("summary", "Guion de presentación"), element("pre", draft.speaker_notes));
  byId("package").append(notes);
}

function agentName(state) {
  return ["board", "direction"].includes(state.stage) || state.outcome
    ? "Agente 2: Apertura" : "Agente 1: Engagement";
}

function activityLabel(state) {
  return state.schedule_model && ["slot", "confirm_slot"].includes(state.stage)
    ? `Ollama (${state.schedule_model})` : agentName(state);
}

function showBoard(state) {
  byId("board").hidden = !state.board;
  if (!state.board) return;
  const count = state.board.filter((member) => member.choice).length;
  const complete = count === state.board.length;
  byId("vote-count").textContent = `${count} de ${state.board.length} votos registrados`;
  // Once every member voted, keep only the tally so the chat gets the space back.
  byId("votes").hidden = complete;
  const rows = state.board.map(({id, name, choice}) => {
    const row = element("li");
    row.append(element("strong", name));
    if (choice) {
      row.append(element("span", choice === "approve" ? "Sí" : "No", "vote-status"));
    } else {
      for (const [label, value] of [["Sí", "yes"], ["No", "no"]]) {
        const button = element("button", label);
        button.type = "button";
        button.dataset.member = id;
        button.dataset.vote = value;
        button.setAttribute("aria-label", `${name}: votar ${label}`);
        row.append(button);
      }
    }
    return row;
  });
  byId("votes").replaceChildren(...rows);
}

function showSteps(state) {
  const second = ["board", "direction"].includes(state.stage) || state.outcome;
  const steps = STEPS[second ? "agent2" : "agent1"];
  let current = steps.findIndex(([, stages]) => stages.includes(state.stage));
  if (state.receipt || state.stage === "completed") current = steps.length;
  if (current < 0 && second && state.confirmation) current = 1;
  byId("steps").replaceChildren(...steps.map(([label], index) => {
    const step = element("li", label);
    step.dataset.state = index < current ? "done" : index === current ? "current" : "pending";
    if (index === current) step.setAttribute("aria-current", "step");
    return step;
  }));
}

function showStatus(state, animate = false) {
  showSteps(state);
  const previous = currentState;
  currentState = state;
  renderMap(state, {animate});
  byId("case").textContent = state.case_id ? `Expediente ${state.case_id.slice(0, 8)}` : "";
  byId("case").title = state.case_id || "";
  byId("speaker").textContent = agentName(state);
  const live = state.mode === "live";
  byId("client").hidden = live || !["identify", "confirm_client"].includes(state.stage);
  byId("mail-panel").hidden = live;
  byId("activity").hidden = !live;
  if (live) byId("activity-agent").textContent = activityLabel(state);
  if (live) {
    // The chat already shows the reply; only surface updates that arrive by polling.
    byId("live-status").textContent = state.reply === lastReply ? "" : state.reply;
    const meet = byId("meet");
    meet.hidden = !state.meet_url?.startsWith("https://meet.google.com/");
    if (!meet.hidden) meet.href = state.meet_url;
    byId("documents").replaceChildren(...state.documents.map(({name}) => {
      const row = element("li");
      const link = element("a", name);
      link.href = `/rehearsal/documents/${encodeURIComponent(name)}`;
      row.append(link);
      return row;
    }));
    byId("live-panel").hidden = !byId("live-status").textContent && meet.hidden && !state.documents.length;
  } else {
    byId("live-panel").hidden = true;
  }
  byId("client-code").textContent = state.demo_client_code;
  renderRecords(byId("mail"), state.mail.map((mail) => {
    const code = mail.subject === "Código de verificación";
    return {title: mail.subject, text: code ? mail.body : localDate.format(new Date(mail.body)), code};
  }), "Sin mensajes");
  // Each revision repeats a handoff; show only the latest one per route.
  const latest = new Map(state.handoffs.map((handoff) => [`${handoff.from_phase}:${handoff.to_phase}`, handoff]));
  renderRecords(byId("handoffs"), [...latest.values()].map((handoff) => {
    const from = PHASE_NAMES[handoff.from_phase] || handoff.from_phase;
    const to = PHASE_NAMES[handoff.to_phase] || handoff.to_phase;
    const revision = handoff.revision ? `, revisión ${handoff.revision}` : "";
    return {
      title: `${from} → ${to}`,
      text: (handoff.accepted_at ? "Acuse registrado" : "Entregado") + revision,
    };
  }), "Sin traspasos registrados");
  showPackage(state.package);
  const reviewing = (stage) => stage === "review" || stage === "script";
  if (reviewing(state.stage)) byId("review").open = true;
  else if (previous && reviewing(previous.stage)) byId("review").open = false;
  showBoard(state);
  assignment.hidden = state.architects.length === 0;
  if (!assignment.hidden) {
    const options = state.architects.map(({login, name}) => {
      const option = element("option", `${name} (@${login})`);
      option.value = login;
      return option;
    });
    architect.replaceChildren(...options);
  }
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
      ["Issue", `#${receipt.architecture_issue.number}: ${receipt.architecture_issue.title}`],
      ["Repositorio de prueba", receipt.repository.full_name],
      ["Revisión", receipt.approved_package.revision],
      ["Archivos", receipt.inputs.length],
    ]);
    byId("issue").textContent = state.issue_body;
    if (!previous?.receipt) byId("receipt").open = true;
  }
  field.placeholder = {
    identify: "Escribe el código de cliente",
    verify: live ? "Código recibido por correo" : "Código de la bandeja",
    slot: "Ej. el lunes a las 10:30",
    meeting: "Una necesidad del negocio por línea",
    review: "Para modificarlo, escribe el resumen revisado",
    script: "Para modificarlo, escribe el guion revisado",
  }[state.stage] || "Escribe tu respuesta";
  form.hidden = ["board", "completed"].includes(state.stage) || (live && state.stage === "meeting") || !assignment.hidden;
  field.disabled = form.hidden;
  send.disabled = field.disabled;
  const approvalLabel = (live && state.stage === "review" ? "Aprobar insumos" : APPROVAL_LABELS[state.stage]) || (plan && APPROVAL_LABELS.confirm_creation);
  approve.hidden = !approvalLabel;
  approve.textContent = approvalLabel || "";
}

async function initialize() {
  try {
    const response = await fetch("/rehearsal/state", {cache: "no-store"});
    if (!response.ok || !response.headers.get("content-type")?.includes("application/json")) return;
    const state = await response.json();
    document.getElementById("offline").hidden = true;
    panel.hidden = false;
    append(agentName(state), state.reply);
    showStatus(state);
    if (state.mode === "live") setInterval(refreshLive, 2500);
  } catch {
    document.getElementById("offline").textContent = "No se pudo conectar con el ensayo. Comprueba el servidor local y recarga.";
  }
}

async function refreshLive() {
  if (waiting || !currentState?.case_id) return;
  try {
    const response = await fetch("/rehearsal/state", {cache: "no-store"});
    if (!response.ok || waiting) return;
    const state = await response.json();
    if (!waiting && JSON.stringify(state) !== JSON.stringify(currentState)) showStatus(state, true);
  } catch {
    byId("live-status").textContent = "Conexión interrumpida. Volviendo a consultar el expediente…";
  }
}

function showActivity({title, status, detail}) {
  byId("activity-empty").hidden = true;
  const list = byId("events");
  const latest = list.lastElementChild;
  const row = latest?.dataset.title === title && latest.dataset.status === "running"
    ? latest : element("li");
  row.dataset.title = title;
  row.dataset.status = status;
  if (status === "running") started.set(title, performance.now());
  const elapsed = status !== "running" && started.has(title)
    ? ` en ${((performance.now() - started.get(title)) / 1000).toFixed(1)} s` : "";
  const heading = element("div", "", "activity-heading");
  heading.append(
    element("strong", title),
    element("span", {running: "En curso…", done: `Completado${elapsed}`, failed: `Error${elapsed}`}[status]),
  );
  row.replaceChildren(heading, element("small", detail));
  if (row !== latest) list.append(row);
}

async function readTurn(response) {
  if (!response.headers.get("content-type")?.includes("application/x-ndjson")) return response.json();
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "";
  try {
    while (true) {
      const {value, done} = await reader.read();
      if (done) break;
      const lines = (pending + value).split("\n");
      pending = lines.pop();
      for (const line of lines) {
        if (!line) continue;
        const event = JSON.parse(line);
        if (event.type === "activity") showActivity(event);
        if (event.type === "result") return event.state;
        if (event.type === "error") throw new Error(event.detail);
      }
    }
    throw new Error("La conexión se cerró antes de recibir el resultado.");
  } finally {
    await reader.cancel().catch(() => {});
  }
}

async function turn(endpoint, payload, label) {
  if (waiting || !currentState) return;
  waiting = true;
  send.disabled = true;
  approve.disabled = true;
  field.readOnly = true;
  renderMap(currentState, {busy: true});
  error.hidden = true;
  const stream = currentState.mode === "live" && endpoint === "chat";
  if (stream) {
    byId("events").replaceChildren();
    byId("activity-empty").hidden = true;
  }
  const progress = byId("progress");
  progress.textContent = currentState.stage === "meeting" ? "Generando los insumos…" : "Procesando…";
  progress.hidden = stream;
  try {
    const response = await fetch(`/rehearsal/${endpoint}`, {
      method: "POST",
      headers: {"Content-Type": "application/json", ...(stream ? {Accept: "application/x-ndjson"} : {})},
      body: JSON.stringify(currentState.mode === "live" && currentState.stage === "review"
        ? {...payload, revision: currentState.revision} : payload),
    });
    if (!response.ok) {
      const detail = await response.json().catch(() => ({}));
      throw new Error(detail.detail || "No se pudo procesar el mensaje.");
    }
    const state = await readTurn(response);
    append("Tú", currentState.mode === "live" && currentState.stage === "verify" && label.toLowerCase() !== "reenviar" ? "Código ingresado" : label);
    append(agentName(state), state.reply);
    field.value = "";
    showStatus(state, true);
  } catch (failure) {
    error.textContent = failure.message === "Error executing tool consultar_horarios"
      ? "La consulta de Google Calendar falló. Inténtalo de nuevo."
      : failure.message;
    error.hidden = false;
    send.disabled = form.hidden;
    renderMap(currentState);
  } finally {
    waiting = false;
    approve.disabled = false;
    progress.hidden = true;
    field.readOnly = false;
    if (!form.hidden) field.focus();
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = field.value.trim();
  if (!text || send.disabled) return;
  const isCode = currentState.stage === "verify" && text.toLowerCase() !== "reenviar";
  turn("chat", {text}, isCode ? "••••••" : text);
});

approve.addEventListener("click", () => turn("chat", {text: "sí"}, approve.textContent));

byId("votes").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-member]");
  if (!button) return;
  turn("vote", {member: button.dataset.member, approve: button.dataset.vote === "yes"}, button.getAttribute("aria-label"));
});

assignment.addEventListener("submit", (event) => {
  event.preventDefault();
  if (architect.value) turn("chat", {text: architect.value}, architect.selectedOptions[0].textContent);
});

initialize();
