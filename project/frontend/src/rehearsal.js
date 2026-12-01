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
    ["Proyecto", ["project_name", "project_company"]],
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

const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, reducedMotion.matches ? 0 : ms));

function scrollToEnd() {
  chat.scrollTo({top: chat.scrollHeight, behavior: reducedMotion.matches ? "auto" : "smooth"});
}

function append(author, text) {
  const line = element("p", "", "message");
  line.dataset.author = author;
  line.append(element("strong", author), document.createTextNode(text));
  chat.append(line);
  if (author !== "Tú") lastReply = text;
  scrollToEnd();
  return line;
}

// Three bouncing dots while the agent "writes", like a messaging app.
function showTyping(author) {
  const bubble = element("p", "", "message typing");
  bubble.dataset.author = author;
  bubble.setAttribute("aria-label", `${author} está escribiendo`);
  const dots = element("span", "", "typing-dots");
  dots.append(element("i"), element("i"), element("i"));
  bubble.append(element("strong", author), dots);
  chat.append(bubble);
  scrollToEnd();
  return bubble;
}

// Keep the dots visible long enough to read as typing, scaled to the reply.
async function reveal(author, text, typing, since) {
  const wanted = Math.min(2200, 700 + text.length * 12);
  await pause(wanted - (performance.now() - since));
  typing?.remove();
  append(author, text);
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
  if (state.report) return "Agente 6: Informe ejecutivo";
  if (state.engineering) return "Agente 5: Ingeniería";
  if (state.finops) return "Agente 4: FinOps";
  if (state.architecture) return "Agente 3: Arquitectura";
  return ["board", "direction"].includes(state.stage) || state.outcome
    ? "Agente 2: Apertura" : "Agente 1: Engagement";
}

function activityLabel(state) {
  return state.schedule_model && ["slot", "confirm_slot"].includes(state.stage)
    ? `Ollama (${state.schedule_model})` : agentName(state);
}

const castVotes = new Set();

// Agent 2 is the board meeting: no chat, one step at a time on the full width.
function showBoard(state) {
  byId("board").hidden = !state.board;
  if (!state.board) return;
  const votes = byId("votes");
  const count = state.board.filter((member) => member.choice).length;
  const rejected = state.board.some((member) => member.choice === "reject");
  const result = rejected ? "rejected" : count === state.board.length ? "approved" : "open";
  byId("vote-count").textContent = result === "open"
    ? `${count} de ${state.board.length} votos`
    : result === "approved" ? "Aprobado por unanimidad" : "La junta no aprobó el proyecto";
  const key = JSON.stringify(state.board);
  if (votes.dataset.key === key) return;
  votes.dataset.key = key;
  votes.className = "board-members";
  votes.dataset.result = result;
  votes.hidden = false;
  const members = state.board.map(({id, name, choice}, index) => {
    const card = element("li", "", "member");
    card.style.setProperty("--i", index);
    if (choice) card.dataset.choice = choice;
    if (choice && !castVotes.has(id)) { card.classList.add("just-voted"); castVotes.add(id); }
    const initials = name.split(" ").map((word) => word[0]).join("").slice(0, 2);
    card.append(element("span", initials, "avatar"), element("strong", name));
    if (choice) {
      card.append(element("span", choice === "approve" ? "A favor" : "En contra", "verdict"));
    } else if (result === "open") {
      const actions = element("span", "", "actions");
      for (const [label, value] of [["Sí", "yes"], ["No", "no"]]) {
        const button = element("button", label);
        button.type = "button";
        button.dataset.member = id;
        button.dataset.vote = value;
        button.setAttribute("aria-label", `${name}: votar ${label}`);
        actions.append(button);
      }
      card.append(actions);
    } else {
      card.append(element("span", "Sin votar", "verdict"));
    }
    return card;
  });
  votes.replaceChildren(...members);
  // The entrance plays once; later votes only flip the card that changed.
  if (!votes.dataset.settled) setTimeout(() => { votes.dataset.settled = "true"; }, 900);
  const banner = byId("board").querySelector(".board-verdict") || element("div", "", "board-verdict");
  banner.hidden = result === "open";
  banner.dataset.result = result;
  banner.replaceChildren();
  if (result !== "open") {
    banner.append(element("span", result === "approved" ? "Aprobado" : "Rechazado", "stamp"));
    if (result === "approved") {
      const confetti = element("span", "", "confetti");
      const colors = ["#34c759", "#0071e3", "#ffcc00", "#ff375f", "#af52de"];
      for (let i = 0; i < 32; i += 1) {
        const piece = element("i");
        const angle = (i / 32) * Math.PI * 2;
        const reach = 90 + (i % 4) * 30;
        piece.style.setProperty("--c", colors[i % colors.length]);
        piece.style.setProperty("--tx", `${Math.cos(angle) * reach * 1.8}px`);
        piece.style.setProperty("--ty", `${Math.sin(angle) * reach}px`);
        piece.style.setProperty("--rot", `${(i % 2 ? 1 : -1) * 540}deg`);
        piece.style.setProperty("--d", `${200 + (i % 5) * 40}ms`);
        confetti.append(piece);
      }
      banner.append(confetti);
    }
  }
  byId("board").append(banner);
}

// The opening summary: the decision at a glance, then what will be created.
function renderOpeningPlan(plan) {
  const sheet = byId("plan");
  sheet.className = "opening-plan";
  const architectName = plan.architect_name || plan.architect;
  const initials = architectName.split(" ").map((word) => word[0]).join("").slice(0, 2);
  const row = (label, ...value) => {
    const line = element("div", "", "plan-row");
    const cell = element("div", "", "plan-value");
    cell.append(...value);
    line.append(element("span", label, "plan-label"), cell);
    return line;
  };
  const text = (value, className) => element("span", value, className);
  const budget = plan.cloud_budget
    ? `${money.format(plan.cloud_budget.monthly_usd)}/mes × ${plan.cloud_budget.months} meses`
    : plan.budget_usd ? money.format(plan.budget_usd) : null;
  const person = element("div", "", "plan-person");
  person.append(
    element("span", initials, "avatar"),
    text(architectName, "plan-strong"),
  );
  sheet.replaceChildren(
    element("h4", plan.project, "plan-project"),
    row("Posición en la cola", text(`#${plan.queue_position}`, "plan-strong")),
    ...(budget ? [row("Consumo AWS aprobado", text(budget, "plan-strong"))] : []),
    row("Arquitecto", person),
    row("Repositorio", text(plan.repository, "plan-strong")),
    row("Issue", text(plan.architecture_issue.title, "plan-strong")),
  );
}

function showOpening(state) {
  const step = state.mode === "live" ? state.opening_step : null;
  const arch = state.architecture;
  const rep = state.report;
  const eng = rep ? null : state.engineering;
  const fin = rep || eng ? null : state.finops;
  document.getElementById("rehearsal").dataset.agent = rep ? "6" : eng ? "5" : fin ? "4" : arch ? "3" : step ? "2" : "1";
  document.querySelector("#rehearsal .contact small").textContent = rep
    ? "Informe y cierre del proyecto" : eng
    ? "Infraestructura con Terraform" : fin
    ? "Estimación de costos AWS" : arch
    ? "Diseño de arquitectura AWS" : step ? "Reunión de junta directiva" : "Chat del expediente";
  // Each stage shows only its own deliverables: later agents hide Architecture's.
  renderArchitecture(fin || eng || rep ? null : arch);
  renderFinOps(fin);
  renderEngineering(eng);
  renderReport(rep);
  byId("queue").hidden = step !== "priority";
  byId("architects").hidden = step !== "architect";
  byId("opening-actions").hidden = step !== "confirm";
  byId("budget").hidden = step !== "budget";
  if (step === "budget") {
    byId("budget-error").hidden = !state.opening_error;
    byId("budget-error").textContent = state.opening_error || "";
  }
  const working = rep ? !rep.decision && !rep.presentation_pending && !rep.closed && rep.status
    : eng ? !eng.decision && eng.status
    : fin ? !fin.decision && fin.status
    : arch ? !arch.decision && arch.status : step === "pending" ? state.reply : "";
  byId("working").hidden = !working;
  // Same elapsed-time counter for Architecture and Engineering while they run.
  architectureStartedAt = !rep && !eng && !fin && arch?.running ? arch.started_at
    : !rep && eng?.running ? eng.started_at : null;
  tickWorkingTimer();
  byId("working-spinner").hidden = rep ? !rep.running : eng ? !eng.running : fin ? !fin.running : arch ? !arch.running : step !== "pending";
  byId("arch-handoff").hidden = Boolean(fin || eng || rep) || !arch?.handoff_pending;
  byId("finops-retry").hidden = !fin?.can_retry;
  byId("engineering-retry").hidden = !eng?.can_retry;
  byId("report-retry").hidden = !rep?.can_retry;
  if (working) {
    let title = "El agente 2 está abriendo el proyecto";
    if (rep) {
      title = rep.running ? "El agente 6 está preparando el informe ejecutivo"
        : rep.failed ? "Falló el informe ejecutivo" : "Informe ejecutivo";
    } else if (eng) {
      title = eng.running ? "El agente 5 está implementando Terraform"
        : eng.failed ? "Falló la implementación"
        : eng.decided === "approved" ? "Entrega técnica aprobada" : "Implementación con Terraform";
    } else if (fin) {
      title = fin.running ? "El agente 4 está estimando los costos"
        : fin.failed ? "Falló la estimación de costos"
        : fin.decided === "approved" ? "Estimación aprobada" : "Estimación de costos";
    } else if (arch) {
      title = arch.running ? "El agente 3 está diseñando la arquitectura"
        : arch.blocked_for_finops ? "Diseño aprobado, bloqueado para FinOps"
        : arch.failed ? "Falló el diseño de arquitectura" : "Diseño de arquitectura";
    }
    byId("working-title").textContent = title;
    byId("working-detail").textContent = working;
  }
  const done = step === "done" || step === "rejected";
  byId("opening-result").hidden = !done;
  if (!step) return;
  // Once approved, the board shrinks to its verdict and the next step takes the stage.
  byId("board").dataset.compact = step !== "board";
  if (step === "priority") {
    const slots = [...state.queue, null].map((title, index) => {
      const slot = element("li");
      const button = element("button", "", "queue-slot");
      button.type = "button";
      button.dataset.position = index + 1;
      button.append(element("span", String(index + 1), "position"),
        element("span", title ? `Antes de ${title}` : state.queue.length ? "Al final de la cola" : "Primero en la cola"));
      slot.append(button);
      if (title) slot.append(element("span", title, "queued"));
      return slot;
    });
    byId("queue-list").replaceChildren(...slots);
  }
  if (step === "architect") {
    byId("architect-error").hidden = !state.opening_error;
    byId("architect-error").textContent = state.opening_error || "";
    byId("architect-cards").replaceChildren(...state.architects.map(({login, name}) => {
      const card = element("li");
      const button = element("button", "", "architect-card");
      button.type = "button";
      button.dataset.login = login;
      const initials = name.split(" ").map((word) => word[0]).join("").slice(0, 2);
      button.append(element("span", initials, "avatar"), element("strong", name));
      card.append(button);
      return card;
    }));
  }
  if (done) {
    byId("opening-result").dataset.result = step;
    byId("opening-result-title").textContent = step === "done" ? "Entregado a Arquitectura" : "Proyecto eliminado";
    const detail = byId("opening-result-detail");
    detail.textContent = state.reply;
    const issue = state.architecture_issue;
    if (step === "done" && issue?.url) {
      const link = element("a", "", "issue-link");
      link.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 0a8 8 0 0 0-2.53 15.59c.4.07.55-.17.55-.38v-1.33c-2.23.48-2.7-1.07-2.7-1.07-.36-.92-.89-1.17-.89-1.17-.73-.5.05-.49.05-.49.8.06 1.23.83 1.23.83.72 1.22 1.88.87 2.33.66.07-.52.28-.87.5-1.07-1.78-.2-3.65-.89-3.65-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82a7.6 7.6 0 0 1 4 0c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.66 3.95.29.25.54.73.54 1.48v2.2c0 .21.15.46.55.38A8 8 0 0 0 8 0z"/></svg>';
      link.append(` Ver issue #${issue.number} en GitHub`);
      link.href = issue.url;
      link.target = "_blank";
      link.rel = "noopener";
      detail.append(" ", link);
    }
  }
}

const STATUS_LABELS = {pending: "Pendiente", running: "Generando…", done: "Listo"};
const filesKeys = {};

function renderArchitectureFiles(arch) {
  renderDeliverables(arch, "architecture", "arch");
}

// Agents 3 and 4 list their deliverables the same way: grouped, viewable, zipped.
function renderDeliverables(work, endpoint, prefix) {
  const root = `/rehearsal/${endpoint}/${encodeURIComponent(work.case_id)}/revisions/${work.revision}`;
  const key = JSON.stringify([root, work.deliverables, work.document_names]);
  if (key === filesKeys[prefix]) return;
  filesKeys[prefix] = key;
  const groups = work.deliverables.map((group) => ({available_files: [], ...group}));
  const grouped = new Set(groups.flatMap(({available_files}) => available_files));
  const remaining = (work.document_names || []).filter((name) => !grouped.has(name));
  if (remaining.length) groups.push({title: "Otros archivos", available_files: remaining, status: "done"});
  const documents = groups.flatMap(({available_files}) => available_files).map((name) => ({
    name,
    url: `${root}/documents/${name.split("/").map(encodeURIComponent).join("/")}`,
  }));
  const zip = byId(`${prefix}-zip`);
  zip.hidden = !documents.length;
  zip.href = `${root}/documents.zip`;

  byId(`${prefix}-list`).replaceChildren(...groups.map(({title, available_files: names, status}) => {
    const item = element("li", "", "insumo");
    item.dataset.state = status === "done" ? "ready" : status === "running" ? "generating" : "pending";
    const body = element("div", "", "insumo-body");
    body.append(element("strong", title));
    if (names.length) {
      for (const name of names) body.append(documentViewButton(name, documents));
    } else {
      body.append(element("small", STATUS_LABELS[status], "arch-file-status"));
    }
    item.append(element("span", "", "insumo-status"), body);
    return item;
  }));
}

// Elapsed time of the running architecture generation, in minutes and seconds.
let architectureStartedAt = null;
function tickWorkingTimer() {
  const timer = byId("working-timer");
  timer.hidden = !architectureStartedAt;
  if (!architectureStartedAt) return;
  const elapsed = Math.max(0, Math.floor(Date.now() / 1000 - architectureStartedAt));
  const minutes = String(Math.floor(elapsed / 60)).padStart(2, "0");
  const seconds = String(elapsed % 60).padStart(2, "0");
  timer.textContent = `Tiempo transcurrido: ${minutes}:${seconds}`;
}
setInterval(tickWorkingTimer, 1000);

// Agent 3 works on its own: the deliverables on the right, only the decision on the left.
function renderArchitecture(arch) {
  byId("arch-decision").hidden = !arch?.decision;
  byId("arch-files").hidden = !arch;
  if (!arch) return;
  byId("live-panel").hidden = false;
  byId("insumos").hidden = true;
  byId("prep").hidden = true;
  byId("live-status").textContent = arch.status;
  renderArchitectureFiles(arch);
  if (!arch.decision) return;
  const architect = arch.decision.architect || "Arquitecto";
  const card = element("li", "", "member");
  card.append(element("span", architect.slice(0, 2).toUpperCase(), "avatar"), element("strong", `@${architect}`));
  const actions = element("span", "", "actions");
  for (const [label, approve] of [["Sí", true], ["No", false]]) {
    const button = element("button", label);
    button.type = "button";
    button.addEventListener("click", () => architectureDecision(approve, card));
    actions.append(button);
  }
  card.append(actions);
  byId("arch-vote").replaceChildren(card);
}

const BUDGET_LABELS = {
  within_budget: "Dentro del presupuesto",
  near_limit: "Cerca del límite",
  over_budget: "Excede el presupuesto",
  not_evaluable: "No evaluable todavía",
};

function amount(value, currency) {
  if (value === null || value === undefined) return "—";
  return new Intl.NumberFormat("es-CR", {style: "currency", currency}).format(Number(value));
}

// Agent 4 mirrors Agent 3: deliverables and budget on the right, only the decision on the left.
function renderFinOps(fin) {
  byId("finops-decision").hidden = !fin?.decision;
  byId("finops-files").hidden = !fin;
  if (!fin) return;
  byId("live-panel").hidden = false;
  byId("insumos").hidden = true;
  byId("prep").hidden = true;
  byId("live-status").textContent = fin.status;
  renderDeliverables(fin, "finops", "finops");
  const budget = byId("finops-budget");
  budget.hidden = !fin.budget;
  if (fin.budget) {
    const {currency, monthly, monthly_budget: limit, result, coverage, pending} = fin.budget;
    budget.dataset.result = result;
    const rows = [
      ["Estimado mensual", amount(monthly, currency)],
      ["Presupuesto mensual", amount(limit, currency)],
      ["Resultado", BUDGET_LABELS[result] || result],
      ["Cobertura", `${Number(coverage)}% de los recursos`],
    ];
    if (pending.length) rows.push(["Pendientes", pending.join(", ")]);
    budget.replaceChildren(...rows.flatMap(([term, value]) => [element("dt", term), element("dd", value)]));
  }
  if (!fin.decision) return;
  const note = byId("finops-note");
  note.hidden = fin.decision.can_approve;
  note.textContent = "La estimación está incompleta o excede el presupuesto: solo puede devolverse a Arquitectura.";
  const analyst = fin.decision.analyst;
  const card = element("li", "", "member");
  card.append(element("span", analyst.slice(0, 2).toUpperCase(), "avatar"), element("strong", `@${analyst}`));
  const actions = element("span", "", "actions");
  for (const [label, approve] of [["Sí", true], ["No", false]]) {
    const button = element("button", label);
    button.type = "button";
    button.disabled = approve && !fin.decision.can_approve;
    button.addEventListener("click", () => {
      card.dataset.choice = approve ? "approve" : "reject";
      card.classList.add("just-voted");
      meetingAction("finops/decision", {member: "finops", approve});
    });
    actions.append(button);
  }
  card.append(actions);
  byId("finops-vote").replaceChildren(card);
}

const CHECK_LABELS = {passed: "Correcta", failed: "Falló", pending: "Pendiente", running: "En curso"};
const PR_LABELS = {open: "Abierto", approved: "Aprobado", merged: "Integrado", closed: "Cerrado"};

function check(label, value, tone) {
  const item = element("li", "", "engineering-check");
  item.dataset.tone = tone;
  item.append(element("span", label, "check-label"), element("strong", value));
  return item;
}

// Agent 5 mirrors Agents 3 and 4: deliverables and checks on the right, the architect decides.
function renderEngineering(eng) {
  byId("engineering-decision").hidden = !eng?.decision;
  byId("engineering-files").hidden = !eng;
  if (!eng) return;
  byId("live-panel").hidden = false;
  byId("insumos").hidden = true;
  byId("prep").hidden = true;
  byId("finops-files").hidden = true;
  byId("live-status").textContent = eng.status;
  renderDeliverables(eng, "engineering", "engineering");
  const checks = byId("engineering-checks");
  const {local, ci, commit, pr} = eng.checks || {};
  const items = [];
  const tone = (state) => state === "passed" ? "ok" : state === "failed" ? "bad" : "wait";
  if (local) items.push(check("Corrida local", CHECK_LABELS[local] || local, tone(local)));
  if (ci) items.push(check("CI", CHECK_LABELS[ci] || ci, tone(ci)));
  if (commit) items.push(check("Commit probado", commit.slice(0, 7), "info"));
  if (pr) {
    const item = check("Pull request", PR_LABELS[pr.state] || pr.state,
      pr.state === "merged" || pr.state === "approved" ? "ok" : pr.state === "closed" ? "bad" : "wait");
    if (pr.url) {
      const link = element("a", `#${pr.number}`, "issue-link");
      link.href = pr.url;
      link.target = "_blank";
      link.rel = "noopener";
      item.append(link);
    }
    items.push(item);
  }
  checks.hidden = !items.length;
  checks.replaceChildren(...items);
  if (!eng.decision) return;
  const note = byId("engineering-note");
  note.hidden = eng.decision.can_approve;
  note.textContent = "Faltan corridas exitosas local y de CI: solo puede devolverse a Ingeniería.";
  const architect = eng.decision.architect || "arquitecto";
  const card = element("li", "", "member");
  card.append(element("span", architect.slice(0, 2).toUpperCase(), "avatar"), element("strong", `@${architect}`));
  const actions = element("span", "", "actions");
  for (const [label, approve] of [["Sí", true], ["No", false]]) {
    const button = element("button", label);
    button.type = "button";
    button.disabled = approve && !eng.decision.can_approve;
    button.addEventListener("click", () => {
      card.dataset.choice = approve ? "approve" : "reject";
      card.classList.add("just-voted");
      meetingAction("engineering/decision", {member: "architect", approve});
    });
    actions.append(button);
  }
  card.append(actions);
  byId("engineering-vote").replaceChildren(card);
}

const REPORT_METRICS = [
  ["lead_time", "Lead time"],
  ["process_time", "Tiempo de proceso"],
  ["wait_time", "Tiempo de espera"],
  ["rework", "Retrabajos"],
];

// Agent 6 mirrors the others: the report on the right; on the left the
// Engagement Manager approves it and then records the presentation to close.
function renderReport(rep) {
  byId("report-decision").hidden = !rep?.decision;
  byId("report-files").hidden = !rep;
  byId("presentation").hidden = !rep?.presentation_pending;
  byId("closed").hidden = !rep?.closed;
  if (!rep) return;
  byId("live-panel").hidden = false;
  byId("insumos").hidden = true;
  byId("prep").hidden = true;
  byId("finops-files").hidden = true;
  byId("engineering-files").hidden = true;
  byId("live-status").textContent = rep.status;
  renderDeliverables(rep, "report", "report");
  const metrics = byId("report-metrics");
  const rows = REPORT_METRICS.filter(([key]) => rep.metrics?.[key] !== undefined && rep.metrics[key] !== null)
    .flatMap(([key, label]) => [element("dt", label), element("dd", String(rep.metrics[key]))]);
  if (rep.partial) rows.push(element("dt", "Alcance"), element("dd", "Informe parcial"));
  metrics.hidden = !rows.length;
  metrics.replaceChildren(...rows);
  if (rep.presentation_pending) {
    byId("presentation-error").hidden = !rep.presentation_error;
    byId("presentation-error").textContent = rep.presentation_error || "";
    const date = byId("presentation-date");
    if (!date.value) date.value = new Date().toISOString().slice(0, 10);
  }
  if (rep.closed) {
    const {date, audience, summary} = rep.closed;
    byId("closed-detail").textContent = summary
      || [date && `Presentado el ${date}`, audience && `a ${audience}`].filter(Boolean).join(" ");
    const pdf = (rep.document_names || []).find((name) => name.endsWith(".pdf"));
    const open = byId("closed-report");
    open.hidden = !pdf;
    open.onclick = () => {
      const root = `/rehearsal/report/${encodeURIComponent(rep.case_id)}/revisions/${rep.revision}`;
      const docs = [{name: pdf, url: `${root}/documents/${encodeURIComponent(pdf)}`}];
      openPreview(pdf, docs);
    };
  }
  if (!rep.decision) return;
  const note = byId("report-note");
  note.hidden = rep.decision.can_approve;
  note.textContent = "El informe es parcial: puede aprobarse como revisión, pero no cierra el proyecto.";
  const manager = rep.decision.manager || "engagement";
  const card = element("li", "", "member");
  card.append(element("span", manager.slice(0, 2).toUpperCase(), "avatar"), element("strong", `@${manager}`));
  const actions = element("span", "", "actions");
  for (const [label, approve] of [["Sí", true], ["No", false]]) {
    const button = element("button", label);
    button.type = "button";
    button.addEventListener("click", () => {
      card.dataset.choice = approve ? "approve" : "reject";
      card.classList.add("just-voted");
      meetingAction("report/decision", {member: "manager", approve});
    });
    actions.append(button);
  }
  card.append(actions);
  byId("report-vote").replaceChildren(card);
}

function architectureDecision(approve, card) {
  card.dataset.choice = approve ? "approve" : "reject";
  card.classList.add("just-voted");
  meetingAction("architecture/decision", {member: "architect", approve});
}

function showSteps(state) {
  if (state.architecture || state.finops || state.engineering || state.report) {
    byId("steps").replaceChildren();
    return;
  }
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
  showContact(state);
  // Draw the project switcher first, so it always works even if the map fails.
  if (state.projects) renderProjects(state);
  const previous = currentState;
  // A new agent starts a new conversation: Agent 2 opens the board meeting.
  if (previous && agentName(previous) !== agentName(state)) {
    chat.replaceChildren();
    lastReply = "";
    if (state.reply) append(agentName(state), state.reply);
  }
  currentState = state;
  if (!frozenStage) renderMap(state, {animate});
  const switcher = Boolean(state.projects);
  byId("case").textContent = !switcher && state.case_id ? `Expediente ${state.case_id.slice(0, 8)}` : "";
  byId("case").title = state.case_id || "";
  // A finished sample project is read-only: no chat, meeting or simulation.
  const readOnly = Boolean(state.projects?.find((project) => project.active)?.sample);
  form.hidden = form.hidden || readOnly;
  byId("meeting-actions").hidden = byId("meeting-actions").hidden || readOnly;
  byId("speaker").textContent = agentName(state);
  const live = state.mode === "live";
  byId("client").hidden = live || !["identify", "confirm_client"].includes(state.stage);
  byId("mail-panel").hidden = live;
  byId("activity").hidden = !live;
  if (live) byId("activity-agent").textContent = activityLabel(state);
  if (live) {
    // The chat already shows the reply; only surface updates that arrive by polling.
    const prep = state.preparation;
    byId("prep").hidden = !prep;
    if (prep) {
      byId("prep").dataset.state = prep.state;
      byId("prep-title").textContent = prep.title;
      byId("prep-detail").textContent = prep.detail;
      const action = byId("prep-action");
      action.hidden = !prep.action;
      action.dataset.action = prep.action || "";
      action.textContent = prep.action === "connect" ? "Conectar ChatGPT" : "Generar documentos";
    }
    renderAccount(state.chatgpt);
    byId("live-status").textContent = prep || state.reply === lastReply ? "" : state.reply;
    const meet = byId("meet");
    meet.hidden = !state.meet_url?.startsWith("https://meet.google.com/");
    if (!meet.hidden) meet.href = state.meet_url;
    // Before the transcript arrives the case waits in "meeting": offer Meet or a simulation.
    const inMeeting = state.stage === "meeting" && !state.has_transcript;
    byId("meeting-actions").hidden = !inMeeting;
    if (!inMeeting) byId("simulate").hidden = true;
    // The files arrive in the chat as attachments; the side panel no longer lists them.
    byId("documents").replaceChildren();
    renderProgress(state);
    renderInsumos(state);
    byId("live-panel").hidden = !byId("live-status").textContent && !inMeeting && !state.documents.length && !prep;
    // The insumos list replaces the generation card once files are being produced.
    if (!byId("insumos").hidden) byId("prep").hidden = true;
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
  showOpening(state);
  assignment.hidden = state.architects.length === 0 || Boolean(state.opening_step);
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
  document.getElementById("confirmation-title").textContent =
    state.opening_step === "done" ? "Apertura confirmada" : "Apertura por confirmar";
  if (plan && state.opening_step) {
    renderOpeningPlan(plan);
  } else if (plan) {
    renderFields(byId("plan"), [
      ["Proyecto", plan.project],
      ["Posición", plan.queue_position],
      ...(plan.budget_usd ? [["Presupuesto", money.format(plan.budget_usd)]] : []),
      ["Revisión", plan.revision],
      ["Repositorio", plan.repository],
      ["Archivos", plan.files.join(", ")],
      ["Issue", plan.architecture_issue.title],
      ["Arquitecto", plan.architect_name ? `${plan.architect_name} (@${plan.architect})` : plan.architect],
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
    if (state.history?.length) {
      // Resumed demo: show the saved conversation from PostgreSQL.
      for (const {author, text} of state.history) append(author, text);
      // Generation status lives in the progress messages, not as another chat line.
      if (state.reply !== lastReply && !state.preparation) append(agentName(state), state.reply);
    } else {
      await reveal(agentName(state), state.reply, showTyping(agentName(state)), performance.now());
    }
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
    if (frozenStage) {
      liveState = state;
      renderMap(state);
      return;
    }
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
  const mine = append("Tú", label);
  const draft = field.value;
  field.value = "";
  await pause(350);
  const typing = showTyping(agentName(currentState));
  const since = performance.now();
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
    await reveal(agentName(state), state.reply, typing, since);
    showStatus(state, true);
  } catch (failure) {
    typing.remove();
    mine.remove();
    field.value = draft;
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
  turn("chat", {text}, text);
});

approve.addEventListener("click", () => turn("chat", {text: "sí"}, approve.textContent));

byId("votes").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-member]");
  if (!button) return;
  const vote = {member: button.dataset.member, approve: button.dataset.vote === "yes"};
  if (currentState?.opening_step) meetingAction("vote", vote);
  else turn("vote", vote, button.getAttribute("aria-label"));
});

assignment.addEventListener("submit", (event) => {
  event.preventDefault();
  if (architect.value) turn("chat", {text: architect.value}, architect.selectedOptions[0].textContent);
});

// Agent 2 is not a chat: a click is a direct action, without typing or "Procesando…".
async function meetingAction(endpoint, payload) {
  if (waiting || !currentState) return;
  waiting = true;
  error.hidden = true;
  const buttons = [...document.querySelectorAll("#rehearsal button")];
  buttons.forEach((button) => { button.disabled = true; });
  try {
    const response = await fetch(`/rehearsal/${endpoint}`, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      const detail = await response.json().catch(() => ({}));
      throw new Error(detail.detail || "No se pudo registrar la acción.");
    }
    showStatus(await response.json(), true);
  } catch (failure) {
    error.textContent = failure.message;
    error.hidden = false;
  } finally {
    waiting = false;
    buttons.forEach((button) => { button.disabled = false; });
  }
}

byId("report-retry").addEventListener("click", () => {
  if (currentState?.report?.can_retry) {
    meetingAction(`report/${encodeURIComponent(currentState.case_id)}/retry`);
  }
});
byId("presentation").addEventListener("submit", (event) => {
  event.preventDefault();
  meetingAction("report/presentation", {
    date: byId("presentation-date").value,
    audience: byId("presentation-audience").value.trim(),
  });
});
byId("engineering-retry").addEventListener("click", () => {
  if (currentState?.engineering?.can_retry) {
    meetingAction(`engineering/${encodeURIComponent(currentState.case_id)}/retry`);
  }
});
byId("arch-handoff").addEventListener("click", () => {
  if (currentState?.architecture?.handoff_pending) {
    meetingAction(`architecture/${encodeURIComponent(currentState.case_id)}/handoff`);
  }
});
byId("finops-retry").addEventListener("click", () => {
  if (currentState?.finops?.can_retry) {
    meetingAction(`finops/${encodeURIComponent(currentState.case_id)}/retry`);
  }
});

byId("queue-list").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-position]");
  if (button) meetingAction("chat", {text: button.dataset.position});
});
byId("architect-cards").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-login]");
  if (button) meetingAction("chat", {text: button.dataset.login});
});
byId("budget").addEventListener("submit", (event) => {
  event.preventDefault();
  const amount = byId("budget-amount").value.trim();
  const months = byId("budget-months").value.trim();
  if (amount && months) meetingAction("chat", {text: `${amount} x ${months}`});
});
byId("opening-confirm").addEventListener("click", () => {
  // Opening on GitHub takes a while: show the loader until Agent 3 takes over.
  byId("confirmation").hidden = true;
  byId("working").hidden = false;
  byId("working-title").textContent = "El agente 2 está abriendo el proyecto";
  byId("working-detail").textContent =
    "Creando el repositorio y el issue de arquitectura; luego el agente 3 toma el expediente.";
  meetingAction("chat", {text: "sí"});
});
byId("opening-back").addEventListener("click", () => meetingAction("chat", {text: "no"}));

initialize();

// Enter sends; Shift+Enter adds a line break. Skip while an IME is composing.
field.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  form.requestSubmit();
});

// Contact header: the agent's name goes on top, like a messaging app.
function showContact(state) {
  const name = agentName(state);
  byId("title").textContent = name;
  byId("avatar").textContent = name.startsWith("Agente 6") ? "A6" : name.startsWith("Agente 5") ? "A5" : name.startsWith("Agente 4") ? "A4" : name.startsWith("Agente 3") ? "A3" : name.startsWith("Agente 2") ? "A2" : "A1";
}

const simulate = byId("simulate");
byId("simulate-open").addEventListener("click", () => {
  simulate.hidden = false;
  byId("transcript").focus();
});
byId("simulate-cancel").addEventListener("click", () => { simulate.hidden = true; });
simulate.addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = byId("transcript").value.trim();
  const button = byId("simulate-send");
  if (!text || button.disabled) return;
  button.disabled = true;
  error.hidden = true;
  try {
    const response = await fetch("/rehearsal/transcript", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({text}),
    });
    const state = await response.json();
    if (!response.ok) throw new Error(state.detail || "No se pudo registrar la transcripción.");
    simulate.hidden = true;
    byId("transcript").value = "";
    append(agentName(state), state.history.at(-1).text);
    showStatus(state, true);
  } catch (failure) {
    error.textContent = failure.message;
    error.hidden = false;
  } finally {
    button.disabled = false;
  }
});

// Prompt for a transcript that gives Architecture, FinOps and Engineering everything they
// need: there is no second meeting, so every answer must come out of this one call.
// It follows Stuart's 15-question discovery questionnaire (docs/cuestionario-stuart-nube.md).
function transcriptPrompt(state) {
  const project = state?.projects?.find((item) => item.active) || {};
  const company = project.company || "la empresa del cliente";
  const name = project.name || "un proyecto que la empresa quiere llevar a AWS";
  const when = state?.meeting_start ? localDate.format(new Date(state.meeting_start)) : "la fecha agendada";
  return `Actúa como generador de transcripciones. Escribe la transcripción completa de una reunión de Google Meet que ya ocurrió, tal como la entregan los subtítulos de Meet. Sigue todas las reglas al pie de la letra.

# Contexto fijo
- Reunión: primera y única reunión de descubrimiento. No habrá otra oportunidad de preguntarle nada al cliente, así que todo dato necesario debe quedar dicho en esta llamada.
- Fecha: ${when}, hora de Costa Rica. Duración: 30 minutos.
- Consultora: Stuart, Engagement Manager de una consultora de nube en AWS.
- Cliente: ${company}.
- Proyecto: «${name}».
- Participantes del cliente: exactamente dos personas, con nombre y apellido inventados. Una de negocio (dueña del proyecto y del presupuesto) y una técnica (responsable de sistemas). Se presentan con su cargo al inicio.
- Idioma: español de Costa Rica, trato de usted con Stuart.

# Formato de salida
- Solo la transcripción. Nada antes ni después: sin título, introducción, resumen, notas ni comentarios.
- Una intervención por línea: «Nombre Apellido: texto». Stuart aparece siempre como «Stuart».
- Sin marcas de tiempo, viñetas, negritas, encabezados ni acotaciones como (risas).
- Entre 70 y 90 intervenciones, de 3 900 a 4 500 palabras en total.

# Estilo de llamada real
- Abre con saludos, «¿me escuchan bien?» y las presentaciones.
- Lenguaje hablado: muletillas («eh», «o sea», «diay»), frases que se corrigen a medias, una interrupción, una petición de repetir un número por mala señal.
- Respuestas cortas («sí, correcto») mezcladas con explicaciones largas.
- Stuart pregunta, repregunta cuando algo queda vago y parafrasea las cifras para confirmarlas. El cliente confirma o corrige.

# Guion obligatorio, en este orden
Cada bloque debe cerrar con cifras o decisiones explícitas. No dejes ningún dato como «lo vemos después», salvo los dos puntos del bloque 15.

1. Proyecto: de qué trata, a qué público y países va dirigido y qué necesidad del negocio resuelve. Situación actual: qué usan hoy y por qué ya no alcanza.
2. Éxito: resultado concreto esperado y de dos a tres métricas medibles con su meta numérica.
3. Alcance: qué espera recibir de la consultora (diseño de arquitectura en AWS, estimación de costos, infraestructura como código con Terraform y puesta en marcha) y qué cubren ellos, otros equipos o proveedores. Lista explícita de lo que queda fuera del alcance.
4. Presupuesto: total del proyecto y, por separado, el monto para esta etapa de infraestructura de nube, distinto de la programación. Moneda en dólares estadounidenses. Quién lo aprueba. Además, el presupuesto de operación en nube, dicho de forma explícita y separado de todo lo demás: el consumo de AWS que cobrará la factura, como monto mensual en dólares, durante cuántos meses de operación, y los porcentajes del límite mensual en que quieren alertas. Aclarar que no incluye implementación, programación, soporte ni comisiones.
5. Pagos: número de tractos, monto o porcentaje de cada uno y la entrega o fecha a la que se liga cada pago.
6. Fechas: primeros avances, entrega de la consultora y publicación, con día y mes. Cuáles son inamovibles y por qué.
7. Uso normal: usuarios en un día habitual y crecimiento esperado en 3, 6 y 12 meses.
8. Picos: usuarios el día del lanzamiento y el día de mayor demanda, cuántos a la vez, cuánto dura el pico y en qué fechas u horarios ocurre.
9. Disponibilidad: días y horarios de servicio y porcentaje de disponibilidad comprometido con sus usuarios (por ejemplo 99,9 %).
10. Recuperación: tiempo máximo para recuperar el servicio tras una falla (RTO) y cuánto trabajo reciente pueden perder (RPO), por separado. Qué operaciones confirmadas no pueden perderse nunca.
11. Datos: tipos de datos (personales, pagos, facturas), qué puede ir a la nube y qué debe quedarse en sus sistemas, a qué terceros autorizan enviar datos y la región de AWS preferida o el país donde deben residir los datos.
12. Costos recurrentes: presupuesto mensual para consumo de AWS y, por separado, para mantenimiento y soporte, qué incluye cada uno y por cuántos meses.
13. Soporte: horario de soporte tras la publicación y tiempo máximo de respuesta ante un incidente crítico y uno menor.
14. Integraciones: cada sistema con el que debe conectarse (pagos, facturación electrónica, sistemas internos), cómo se conecta, qué pasa si se cae y quién del cliente entrega accesos, documentación y ambientes de prueba, con fecha.
15. Aceptación y cierre: quién revisa avances y quién acepta la entrega, las condiciones para darla por recibida, riesgos que ven (técnicos, legales, de proveedores o de su equipo) y exactamente dos preguntas que quedan abiertas, cada una con un responsable y una fecha para responderla. Stuart resume en voz alta las cifras clave (presupuestos, fechas, usuarios, disponibilidad, RTO y RPO, región), el cliente las confirma, se acuerdan los próximos pasos y se despiden.

# Reglas de consistencia
- Todas las cifras son inventadas pero verosímiles para ${company}, y coherentes entre sí: el costo mensual de AWS cabe en el presupuesto, las fechas siguen un orden lógico y los picos son mayores que el uso normal.
- Una vez dicha, una cifra no cambia, salvo que el cliente la corrija de forma explícita en la misma llamada.
- No menciones personas, marcas ni clientes reales.
- No inventes temas fuera del guion ni agregues secciones.`;
}

byId("copy-prompt").addEventListener("click", async () => {
  const status = byId("copy-status");
  try {
    await navigator.clipboard.writeText(transcriptPrompt(currentState));
    byId("copy-prompt").classList.add("is-copied");
    status.textContent = "Copiado";
  } catch {
    status.textContent = "No se pudo copiar; revisa los permisos del navegador.";
  }
  setTimeout(() => {
    status.textContent = "";
    byId("copy-prompt").classList.remove("is-copied");
  }, 2000);
});

// Project switcher: name each demo project and jump between them.
const STAGE_LABELS = {
  identify: "Sin agendar", confirm_client: "Sin agendar", verify: "Verificando",
  project_name: "Nombrando el proyecto", project_company: "Nombrando el proyecto",
  completed: "Completado",
  slot: "Eligiendo horario", confirm_slot: "Eligiendo horario", meeting: "Reunión agendada",
};
const projectMenu = document.getElementById("project-menu");
const projectToggle = document.getElementById("project-toggle");
const $ = (id) => document.getElementById(id);

function projectTitle(project) {
  return project.name || "Proyecto sin nombre";
}

function renderProjects(state) {
  $("project-switcher").hidden = false;
  const current = state.projects.find((project) => project.active) || {};
  $("project-name").textContent = projectTitle(current);
  $("project-company").textContent = current.company || state.group;
  if (document.activeElement?.closest?.("#project-edit") == null) {
    $("project-edit-name").value = current.name || "";
    $("project-edit-company").value = current.company || "";
  }
  $("project-edit").dataset.id = current.id || "";
  const list = $("project-list");
  list.replaceChildren();
  for (const project of [...state.projects].reverse()) {
    const item = element("li");
    const button = element("button");
    button.type = "button";
    button.disabled = project.active;
    button.append(
      element("strong", projectTitle(project)),
      element("small", [project.company, STAGE_LABELS[project.stage] || "En preparación"].filter(Boolean).join(", ")),
    );
    if (project.active) button.setAttribute("aria-current", "true");
    button.addEventListener("click", () => projectRequest(`/rehearsal/projects/${project.id}/select`, "POST"));
    item.append(button);
    list.append(item);
  }
}

async function projectRequest(url, method, body) {
  const response = await fetch(url, {
    method,
    headers: {"Content-Type": "application/json"},
    body: body ? JSON.stringify(body) : undefined,
  });
  const state = await response.json().catch(() => ({}));
  if (!response.ok) {
    error.textContent = state.detail || "No se pudo actualizar el proyecto.";
    error.hidden = false;
    return null;
  }
  if (method === "PUT") {
    renderProjects(state);
    return state;
  }
  location.reload(); // A different project brings its own chat and status.
  return state;
}

function closeProjects() {
  projectMenu.hidden = true;
  projectToggle.setAttribute("aria-expanded", "false");
}

projectToggle.addEventListener("click", () => {
  const open = projectMenu.hidden;
  projectMenu.hidden = !open;
  projectToggle.setAttribute("aria-expanded", String(open));
  if (open) $("project-edit-name").focus();
});
document.addEventListener("click", (event) => {
  if (!event.target.closest("#project-switcher")) closeProjects();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeProjects();
});
$("project-edit").addEventListener("submit", (event) => {
  event.preventDefault();
  projectRequest(`/rehearsal/projects/${event.target.dataset.id}`, "PUT", {
    name: $("project-edit-name").value, company: $("project-edit-company").value,
  }).then((state) => { if (state) closeProjects(); });
});
// A new conversation starts empty: Alisa asks for the project and company while scheduling.
$("project-new").addEventListener("click", () => projectRequest("/rehearsal/projects", "POST", {}));

// ChatGPT account: connect once, then each "Generar documentos" click authorizes one run.
function renderAccount(account) {
  if (!account) return;
  $("chatgpt-account").hidden = false;
  $("chatgpt-login").hidden = account.connected;
  $("chatgpt-connected").hidden = !account.connected;
  $("chatgpt-email").textContent = account.email || "cuenta conectada";
}

async function post(url) {
  const response = await fetch(url, {method: "POST", headers: {"Content-Type": "application/json"}});
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || "No se pudo completar la acción.");
  return body;
}

async function connectChatGPT() {
  const popup = window.open("", "chatgpt-login", "width=520,height=720");
  try {
    const {url} = await post("/rehearsal/chatgpt/login");
    if (popup) popup.location = url; else window.open(url, "_blank");
  } catch (failure) {
    popup?.close();
    error.textContent = failure.message;
    error.hidden = false;
  }
}

$("chatgpt-login").addEventListener("click", connectChatGPT);
$("chatgpt-logout").addEventListener("click", async () => {
  try {
    showStatus(await post("/rehearsal/chatgpt/logout"));
  } catch (failure) {
    error.textContent = failure.message;
    error.hidden = false;
  }
});
byId("prep-action").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  if (button.dataset.action === "connect") return connectChatGPT();
  button.disabled = true;
  try {
    showStatus(await post("/rehearsal/generate"));
  } catch (failure) {
    error.textContent = failure.message;
    error.hidden = false;
  } finally {
    button.disabled = false;
  }
});

// Generated documents as chat attachments: preview, download one, or all as ZIP.
const FILE_LABELS = {
  "resumen-reunion.pdf": "Resumen de la reunión",
  "ficha-proyecto.pdf": "Ficha del proyecto",
  "presentacion.html": "Presentación (web)",
  "presentacion.pdf": "Presentación (PDF)",
  "transcripcion.pdf": "Transcripción",
  "transcripcion.md": "Transcripción",
  "architecture.png": "Diagrama AWS (PNG)",
  "architecture.aws-dac.yaml": "Código AWS Diagram as Code (YAML)",
  "architecture.mmd": "Código Mermaid",
};
let attachmentsKey = "";

function fileSize(bytes) {
  if (!bytes) return "";
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function documentUrl({name, url}, download = false) {
  const path = url || `/rehearsal/documents/${encodeURIComponent(name)}`;
  return `${path}${download ? "?download=1" : ""}`;
}

function documentViewButton(name, documents) {
  const label = name === "architecture.png" ? FILE_LABELS[name] : name;
  const view = element("button", `Ver ${label}`, "insumo-view");
  view.type = "button";
  view.addEventListener("click", () => openPreview(name, documents));
  return view;
}

function renderAttachments(documents) {
  const key = JSON.stringify(documents.map((doc) => [doc.name, doc.size]));
  if (key === attachmentsKey) return;
  attachmentsKey = key;
  byId("files").hidden = !documents.length;
  const list = byId("file-list");
  list.replaceChildren();
  for (const doc of documents) {
    const item = element("li", "", "attachment");
    const kind = doc.name.endsWith(".html") ? "HTML" : doc.name.endsWith(".md") ? "MD" : "PDF";
    const icon = element("span", kind, `file-icon file-${kind.toLowerCase()}`);
    const info = element("div", "", "attachment-info");
    info.append(element("strong", FILE_LABELS[doc.name] || doc.name), element("small", [doc.name, fileSize(doc.size)].filter(Boolean).join(", ")));
    const view = element("button", "Ver", "attachment-action");
    view.type = "button";
    view.addEventListener("click", () => openPreview(doc.name, documents));
    const download = element("a", "", "attachment-action icon-only");
    download.href = documentUrl(doc, true);
    download.setAttribute("download", doc.name);
    download.setAttribute("aria-label", `Descargar ${doc.name}`);
    download.title = "Descargar";
    download.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11m0 0l-4.5-4.5M12 15l4.5-4.5M5 19h14"/></svg>';
    item.append(icon, info, view, download);
    list.append(item);
  }
}

const preview = document.getElementById("preview");
const previewFrame = document.getElementById("preview-frame");
const previewCode = document.getElementById("preview-code");
const previewImage = document.getElementById("preview-image");
const previewStatus = document.getElementById("preview-status");
const previewZoom = document.getElementById("preview-zoom");
const previewContent = previewImage.parentElement;
const previewPrevious = document.getElementById("preview-previous");
const previewNext = document.getElementById("preview-next");
let previewDocuments = [];
let previewIndex = 0;
let previewRequest;

async function loadArchitecturePreview(doc, image) {
  previewRequest = new AbortController();
  const {signal} = previewRequest;
  previewStatus.textContent = "Cargando vista previa…";
  previewStatus.hidden = false;
  try {
    const response = await fetch(documentUrl(doc), {signal});
    if (!response.ok) throw new Error();
    const contents = image ? await response.blob() : await response.text();
    if (signal.aborted) return;
    if (image) {
      previewImage.src = URL.createObjectURL(contents);
      await previewImage.decode();
      if (signal.aborted) return;
      previewImage.hidden = false;
      previewZoom.hidden = false;
    } else {
      previewCode.firstElementChild.textContent = contents;
      previewCode.hidden = false;
      previewCode.scrollTo(0, 0);
    }
    previewStatus.hidden = true;
  } catch {
    if (!signal.aborted) previewStatus.textContent = "No se pudo cargar la vista previa.";
  }
}

function clearPreview() {
  previewRequest?.abort();
  previewFrame.removeAttribute("src");
  previewCode.firstElementChild.textContent = "";
  if (previewImage.hasAttribute("src")) {
    URL.revokeObjectURL(previewImage.src);
    previewImage.removeAttribute("src");
  }
  previewImage.hidden = true;
  previewCode.hidden = true;
  previewStatus.hidden = true;
  previewZoom.hidden = true;
  previewZoom.setAttribute("aria-pressed", "false");
  delete previewContent.dataset.zoomed;
}

function showPreview(index) {
  const doc = previewDocuments[index];
  if (!doc) return;
  previewIndex = index;
  const label = FILE_LABELS[doc.name] || doc.name;
  document.getElementById("preview-title").textContent = label;
  clearPreview();
  const image = doc.name === "architecture.png";
  const code = doc.name === "architecture.aws-dac.yaml" || doc.name === "architecture.mmd"
    || /\.(json|csv|tf|tfvars|hcl|log|txt|sarif)$/.test(doc.name);
  const binary = doc.name.endsWith(".xlsx");
  previewFrame.hidden = image || code || binary;
  if (binary) {
    previewStatus.textContent = "El Excel no tiene vista previa: usa Descargar.";
    previewStatus.hidden = false;
  } else if (image || code) {
    loadArchitecturePreview(doc, image);
  } else {
    previewFrame.title = label;
    previewFrame.src = documentUrl(doc);
  }
  const download = document.getElementById("preview-download");
  download.href = documentUrl(doc, true);
  download.setAttribute("download", doc.name.split("/").at(-1));
  document.getElementById("preview-position").textContent = `${index + 1} de ${previewDocuments.length}`;
  const focused = document.activeElement;
  previewPrevious.disabled = index === 0;
  previewNext.disabled = index === previewDocuments.length - 1;
  if (focused === previewPrevious && previewPrevious.disabled) previewNext.focus();
  if (focused === previewNext && previewNext.disabled) previewPrevious.focus();
}

function openPreview(name, documents) {
  const index = documents.findIndex((doc) => doc.name === name);
  if (index < 0) return;
  previewDocuments = documents;
  showPreview(index);
  preview.showModal();
}

previewPrevious.addEventListener("click", () => showPreview(previewIndex - 1));
previewNext.addEventListener("click", () => showPreview(previewIndex + 1));
previewZoom.addEventListener("click", () => {
  const zoomed = previewZoom.getAttribute("aria-pressed") !== "true";
  previewZoom.setAttribute("aria-pressed", zoomed);
  previewContent.dataset.zoomed = zoomed;
});
document.getElementById("preview-close").addEventListener("click", () => preview.close());
preview.addEventListener("click", (event) => { if (event.target === preview) preview.close(); });
preview.addEventListener("close", () => {
  clearPreview();
  previewDocuments = [];
});

// Chat: one message per document as it is ready, with typing dots while generating.
let progressKey = "";

function renderProgress(state) {
  const progress = state.progress;
  const done = state.documents.map((doc) => doc.name);
  const generating = !done.length && (state.preparation?.state === "generating"
    || state.preparation?.detail === "Iniciando la generación…");
  const ready = done.length ? [...done, ...(progress?.files || []).filter((name) => !done.includes(name))] : progress?.files || [];
  if (!generating && !done.length) {
    if (progressKey) chat.querySelector(".gen-progress")?.remove();
    progressKey = "";
    return;
  }
  const key = JSON.stringify([generating, ready]);
  if (key === progressKey) return;
  progressKey = key;
  chat.querySelector(".gen-progress")?.remove();
  const group = element("div", "", "gen-progress");
  const add = (text) => {
    const line = element("p", "", "message");
    line.dataset.author = "Agente 1: Engagement";
    line.append(document.createTextNode(text));
    group.append(line);
  };
  ready.forEach((name) => add(`${FILE_LABELS[name] || name} listo.`));
  if (done.length) {
    add("Listo, todos los documentos están en «Documentos generados».");
  } else {
    const typing = element("p", "", "message typing");
    typing.dataset.author = "Agente 1: Engagement";
    typing.setAttribute("aria-label", "Generando documentos");
    const dots = element("span", "", "typing-dots");
    dots.append(element("i"), element("i"), element("i"));
    typing.append(dots);
    group.append(typing);
  }
  chat.append(group);
  scrollToEnd();
}

// Case panel: each insumo with a spinner while generating and a green check when ready.
const INSUMO_ORDER = ["resumen-reunion.pdf", "ficha-proyecto.pdf", "presentacion.html", "presentacion.pdf", "transcripcion.md"];
let insumosKey = "";

function renderInsumos(state) {
  const published = new Map(state.documents.map((doc) => [doc.name, doc]));
  const rendered = new Set(state.progress?.files || []);
  const generating = !published.size && (state.preparation?.state === "generating"
    || state.preparation?.detail === "Iniciando la generación…");
  const show = generating || published.size > 0;
  const names = published.size ? [...published.keys()] : INSUMO_ORDER;
  const key = JSON.stringify([show, names, [...rendered], [...published.values()].map((d) => d.size)]);
  if (key === insumosKey) return;
  insumosKey = key;
  byId("insumos").hidden = !show;
  byId("insumos-zip").hidden = !published.size;
  const list = byId("insumos-list");
  list.replaceChildren();
  if (!show) return;
  for (const name of names) {
    const doc = published.get(name);
    const ready = Boolean(doc) || rendered.has(name);
    const item = element("li", "", "insumo");
    item.dataset.state = ready ? "ready" : "generating";
    const status = element("span", "", "insumo-status");
    status.setAttribute("aria-label", ready ? "Listo" : "Generando");
    const body = element("div", "", "insumo-body");
    body.append(element("strong", FILE_LABELS[name] || name));
    if (doc) {
      body.append(documentViewButton(name, state.documents));
    } else {
      body.append(element("small", ready ? "Publicando…" : "Generando…"));
    }
    item.append(status, body);
    list.append(item);
  }
}

// History: a delivered agent on the map reopens its real view, frozen.
const historyBanner = document.getElementById("history-view");
const AGENT_TITLES = ["Agente 1: Engagement", "Agente 2: Apertura", "Agente 3: Arquitectura",
  "Agente 4: FinOps", "Agente 5: Ingeniería", "Agente 6: Informe ejecutivo"];
let liveState = null;
let frozenStage = null;

// The live state with every later stage removed: the view as that agent left it.
function stageView(live, stage) {
  const view = structuredClone(live);
  if (stage < 6) view.report = null;
  if (stage < 5) view.engineering = null;
  if (stage < 4) view.finops = null;
  if (stage < 3) {
    const opening = live.archive?.["2"] || {};
    Object.assign(view, {architecture: null, board: opening.board || null,
      confirmation: opening.confirmation || null, history: opening.history || view.history});
  }
  if (stage < 2) {
    const prep = live.archive?.["1"] || {};
    Object.assign(view, {opening_step: null, outcome: null, board: null, confirmation: null,
      architecture_issue: null, stage: "completed", status: "ready_for_stage_2", preparation: null,
      history: prep.history || [], documents: prep.documents || [], progress: null});
  }
  return view;
}

function paint(state) {
  // Same agent before and after, so showStatus keeps the chat we rebuild here.
  currentState = state;
  chat.replaceChildren();
  lastReply = "";
  attachmentsKey = progressKey = insumosKey = "";
  delete byId("votes").dataset.key;
  for (const {author, text} of state.history || []) append(author, text);
  showStatus(state);
}

function openStage(stage) {
  if (!liveState) liveState = currentState;
  if (!liveState) return;
  frozenStage = stage;
  panel.classList.add("frozen");
  document.getElementById("history-title").textContent = `Histórico: ${AGENT_TITLES[stage - 1]}`;
  historyBanner.hidden = false;
  paint(stageView(liveState, stage));
  renderMap(liveState);
}

function closeStage() {
  if (!frozenStage) return;
  frozenStage = null;
  panel.classList.remove("frozen");
  historyBanner.hidden = true;
  const live = liveState;
  liveState = null;
  paint(live);
}

document.addEventListener("agent-select", ({detail: {index, current}}) => {
  if (index < current) openStage(index + 1);
  else closeStage();
});
document.getElementById("history-close").addEventListener("click", closeStage);
// Frozen views are read-only: only viewing and downloading files still work.
panel.addEventListener("click", (event) => {
  if (!frozenStage) return;
  const control = event.target.closest("button, input, select, textarea");
  if (control && !control.matches(".insumo-view, .attachment-action, .ghost-button")) {
    event.preventDefault();
    event.stopImmediatePropagation();
  }
}, true);
panel.addEventListener("submit", (event) => {
  if (frozenStage) { event.preventDefault(); event.stopImmediatePropagation(); }
}, true);
