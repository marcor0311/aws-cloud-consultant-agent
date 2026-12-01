const AGENTS = [
  {
    title: "Agenda y preparación",
    owner: "Agente 1: Engagement Manager",
    person: "Cliente y Stuart", initials: "C / S",
    review: "El cliente verifica su correo y confirma la cita. Stuart aprueba los insumos.",
    output: "Resumen ejecutivo, presentación y transcripción aprobados para Dirección.",
    transfer: "preparation:stage-2",
    steps: [
      ["Solicitar la reunión y verificar el correo", "Cliente"],
      ["Consultar disponibilidad y confirmar la cita", "Cliente"],
      ["Explicar las necesidades del negocio en la reunión", "Cliente y Stuart"],
      ["Preparar los insumos a partir de la transcripción"],
      ["Revisar y aprobar los insumos antes de enviarlos a Dirección", "Stuart"],
    ],
  },
  {
    title: "Apertura",
    owner: "Agente 2: Meeting Assistant",
    person: "Dirección y Stuart", initials: "D / S",
    review: "Dirección decide fuera del sistema. Stuart registra la decisión y confirma la apertura.",
    output: "Repositorio con los insumos aprobados e issue asignado a Arquitectura.",
    transfer: "project-opening:architecture",
    steps: [
      ["Recibir los insumos aprobados"],
      ["Registrar la decisión de Dirección. Un rechazo cierra el recorrido", "Stuart"],
      ["Confirmar prioridad, presupuesto y arquitecto", "Stuart"],
      ["Revisar y autorizar la apertura", "Stuart"],
      ["Publicar los insumos y asignar el issue a Arquitectura"],
    ],
  },
  {
    title: "Arquitectura",
    owner: "Agente 3: Cloud Solutions Architect",
    person: "Arquitecto", initials: "A",
    review: "El arquitecto revisa el diseño y cualquier cambio solicitado al catálogo de baselines.",
    output: "Diseño y diagrama aprobados, módulos versionados e issue de FinOps.",
    transfer: "stage-3:stage-4",
    steps: [
      ["Recibir el issue con los insumos o con correcciones de FinOps"],
      ["Diseñar y estimar costos con el catálogo de baselines"],
      ["Si faltan módulos, solicitar el cambio y revisar el PR de baselines", "Arquitecto"],
      ["Revisar el PR de diseño", "Arquitecto"],
      ["Entregar el diseño aprobado a FinOps"],
    ],
  },
  {
    title: "FinOps",
    owner: "Agente 4: FinOps Analyst",
    person: "Analista FinOps", initials: "F",
    review: "El analista valida costos y presupuesto. Si necesita ajustes, devuelve el diseño a Arquitectura.",
    output: "Estimación validada, Excel de costos e issue para Ingeniería.",
    transfer: "stage-4:stage-5",
    steps: [
      ["Recibir el diseño aprobado y las versiones de los módulos"],
      ["Generar la estimación y el Excel de costos"],
      ["Aprobar costos o solicitar correcciones de arquitectura", "Analista FinOps"],
      ["Entregar a Ingeniería tras integrar los documentos aprobados"],
    ],
  },
  {
    title: "Ingeniería",
    owner: "Agente 5: Cloud Infrastructure Engineer",
    person: "Ingeniero y Arquitecto", initials: "I / A",
    review: "Ingeniería prepara la entrega. El arquitecto revisa el PR, las pruebas y las evidencias.",
    output: "Infraestructura, documentación y evidencias para el informe ejecutivo.",
    transfer: "stage-5:stage-6",
    steps: [
      ["Recibir el issue con requisitos, diseño y costos aprobados"],
      ["Implementar la infraestructura y validarla en el entorno de pruebas"],
      ["Revisar el PR y la evidencia", "Arquitecto"],
      ["Entregar la revisión aprobada al agente de informe"],
    ],
  },
  {
    title: "Informe ejecutivo",
    owner: "Agente 6: Engagement Manager",
    person: "Stuart y Dirección", initials: "S / D",
    review: "Stuart aprueba el informe y lo presenta a Dirección.",
    output: "Informe aprobado en PDF, documentos de respaldo y expediente cerrado.",
    steps: [
      ["Recibir la evidencia técnica, los costos y los tiempos de todas las fases"],
      ["Preparar el informe ejecutivo"],
      ["Revisar y aprobar la revisión final", "Stuart"],
      ["Presentar el informe a Dirección y cerrar el expediente", "Stuart"],
    ],
  },
];

const QUESTIONS = {
  identify: ["Cliente", "Indica tu código de cliente."],
  confirm_client: ["Cliente", "Confirma el código de cliente."],
  verify: ["Cliente", "Ingresa el código de la bandeja."],
  slot: ["Cliente", "Indica día y hora para la cita."],
  confirm_slot: ["Cliente", "Confirma el horario ofrecido."],
  meeting: ["Cliente", "Escribe las necesidades de la reunión."],
  review: ["Stuart", "Revisa y aprueba los insumos."],
  script: ["Stuart", "Revisa y aprueba el guion."],
  board: ["Junta directiva", "La junta debe votar: se requieren los 4 votos a favor."],
  direction: ["Stuart", "Registra la decisión o confirma la apertura."],
};

const svg = document.getElementById("map");
const walkthrough = document.getElementById("walkthrough");
const steps = document.getElementById("walkthrough-steps");
const toggle = document.getElementById("walkthrough-toggle");
const task = document.getElementById("human-task");
const motion = matchMedia("(prefers-reduced-motion: reduce)");
let selected = 0;
let current = 0;

function svgElement(tag, attributes, content) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  if (content) element.textContent = content;
  return element;
}

const center = (index) => 100 + index * 200;
const y = 187;
const defs = svgElement("defs", {});
for (const name of ["route-arrow", "route-arrow-done"]) {
  const marker = svgElement("marker", {
    id: name, viewBox: "0 0 10 10", refX: 9, refY: 5,
    markerWidth: 5, markerHeight: 5, orient: "auto-start-reverse",
  });
  marker.append(svgElement("path", {d: "M0 0 L10 5 L0 10 z", class: name}));
  defs.append(marker);
}
svg.append(defs);

const routes = AGENTS.slice(0, -1).map((_, index) => {
  const route = svgElement("path", {
    d: `M${center(index) + 40} ${y} H${center(index + 1) - 44}`,
    class: "route connector",
    "marker-end": "url(#route-arrow)",
    "aria-hidden": "true",
  });
  svg.append(route);
  return route;
});
const rework = svgElement("path", {
  d: "M735 209 C783 246 765 295 725 295 H475 C435 295 417 246 465 209",
  class: "route-return",
  "marker-end": "url(#route-arrow)",
  "aria-hidden": "true",
});
svg.append(rework, svgElement("text", {x: 600, y: 319, class: "map-caption"},
  "FinOps devuelve a Arquitectura si requiere ajustes"));

const nodes = AGENTS.map((agent, index) => {
  const x = center(index);
  const link = svgElement("path", {
    d: `M${x} 86 V${y - 40}`,
    class: "person-link",
    "aria-hidden": "true",
  });
  const person = svgElement("g", {class: "person", "aria-hidden": "true"});
  person.append(
    svgElement("text", {x, y: 26, class: "person-name"}, agent.person),
    svgElement("circle", {cx: x, cy: 61, r: 25}),
    svgElement("text", {x, y: 61, class: "person-initials"}, agent.initials),
  );
  const node = svgElement("g", {
    role: "button", tabindex: 0, class: "node",
    "aria-controls": "stage-detail",
    "aria-label": agent.title,
  });
  const state = svgElement("text", {x, y: 265, class: "node-state"});
  node.append(
    svgElement("circle", {cx: x, cy: y, r: 43, class: "halo"}),
    svgElement("circle", {cx: x, cy: y, r: 39, class: "disc"}),
    svgElement("text", {x, y, class: "node-number"}, String(index + 1)),
    svgElement("text", {x, y: 244, class: "node-name"}, agent.title),
    state,
  );
  node.addEventListener("click", () => inspect(index));
  node.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      inspect(index);
    }
  });
  svg.append(link, person, node);
  return {node, person, link, state};
});

function inspect(index) {
  // Lets the chat switch to that agent's history (read-only) or back to the live view.
  document.dispatchEvent(new CustomEvent("agent-select", {detail: {index, current}}));
  if (selected !== index) setWalkthrough(false);
  selected = index;
  const agent = AGENTS[index];
  nodes.forEach(({node}, position) => node.setAttribute("aria-pressed", position === index));
  document.getElementById("detail-stage").textContent = agent.title;
  document.getElementById("detail-owner").textContent = agent.owner;
  document.getElementById("detail-review").textContent = agent.review;
  document.getElementById("detail-output").textContent = agent.output;
  steps.replaceChildren(...agent.steps.map(([label, person]) => {
    const step = document.createElement("li");
    step.textContent = label;
    if (person) {
      const owner = document.createElement("small");
      owner.textContent = person;
      step.append(owner);
    }
    return step;
  }));
}

function setWalkthrough(open) {
  walkthrough.hidden = !open;
  toggle.setAttribute("aria-expanded", open);
  toggle.textContent = open ? "Ocultar detalle" : "Ver detalle";
}

function animateTransfer(route) {
  if (motion.matches) return;
  const dot = svgElement("circle", {r: 6, class: "transfer-dot", opacity: 0, "aria-hidden": "true"});
  const animation = svgElement("animateMotion", {
    dur: "0.8s", begin: "indefinite", path: route.getAttribute("d"), fill: "freeze",
  });
  dot.append(animation);
  svg.append(dot);
  if (typeof animation.beginElement !== "function") {
    dot.remove();
    return;
  }
  dot.setAttribute("opacity", 1);
  animation.addEventListener("endEvent", () => dot.remove(), {once: true});
  animation.beginElement();
}

function paintRoute(route, transferred, animate) {
  if (animate && transferred && route.dataset.transferred !== "true") animateTransfer(route);
  route.dataset.transferred = transferred;
  route.setAttribute("marker-end", transferred ? "url(#route-arrow-done)" : "url(#route-arrow)");
}

export function renderMap(state, {animate = false, busy = false} = {}) {
  const previous = current;
  current = state.receipt ? 2 : ["board", "direction"].includes(state.stage) || state.outcome ? 1 : 0;
  const finished = state.process_status === "completed";
  if (state.mode === "live") current = finished ? nodes.length : Math.max(0, Math.min(5, state.process_stage - 1));
  const stopped = state.outcome === "rejected" || state.outcome === "cancelled";
  let question = stopped || busy ? null : QUESTIONS[state.stage];
  if (state.mode === "live" && !busy) {
    const demo = state.demo_client;
    if (state.stage === "identify" && demo) question = ["Cliente", `Escribe el código ${demo.code}. La verificación llegará a ${demo.email}.`];
    if (state.stage === "confirm_client" && demo) question = ["Cliente", `Confirma el código. La verificación se enviará a ${demo.email}.`];
    if (state.stage === "verify") question = ["Cliente", demo ? `Ingresa el código de 6 dígitos que llegó a ${demo.email}` : "Ingresa el código recibido por Gmail."];
    if (state.stage === "meeting") question = null;
  }
  const handoffs = new Set(state.handoffs.map((handoff) => `${handoff.from_phase}:${handoff.to_phase}`));

  nodes.forEach(({node, person, link, state: label}, index) => {
    const isCurrent = index === current;
    const isWaiting = isCurrent && Boolean(question);
    node.removeAttribute("aria-current");
    let tone = "pending";
    let text = "Pendiente";
    if (index < current) {
      tone = "complete";
      text = "Entregado";
    } else if (isCurrent) {
      node.setAttribute("aria-current", "step");
      tone = stopped ? "stopped" : state.receipt ? "assigned" : isWaiting ? "waiting" : "active";
      text = isWaiting ? "Espera respuesta" : "En curso";
      if (state.receipt) text = "Asignado";
      if (state.outcome === "rejected") text = "Rechazado";
      if (state.outcome === "cancelled") text = "Cancelado";
      // After the meeting: generation pending, then generating the documents.
      const prep = state.mode === "live" && state.preparation;
      if (prep && !busy) {
        const labels = {pending: ["waiting", "Generación pendiente"], generating: ["generating", "Generando…"],
          ready: ["active", "Listo para revisión"], error: ["stopped", "Generación detenida"]};
        [tone, text] = labels[prep.state] || [tone, text];
      }
    }
    node.dataset.state = tone;
    node.setAttribute("aria-label", `${AGENTS[index].title}, ${text}`);
    label.textContent = text;
    person.classList.toggle("is-waiting", isWaiting);
    link.classList.toggle("is-waiting", isWaiting);
    if (routes[index]) paintRoute(routes[index], finished || handoffs.has(AGENTS[index].transfer), animate);
  });
  paintRoute(rework, handoffs.has("stage-4:stage-3"), animate);
  const last = Math.min(current, nodes.length - 1); // A finished project has no current stage.
  if (selected === previous && current !== previous) inspect(last);

  task.hidden = !question && !busy;
  task.dataset.busy = busy;
  document.getElementById("respond-to-task").hidden = busy;
  if (question || busy) {
    const [person, action] = question || [AGENTS[last].title, "Procesando…"];
    document.getElementById("human-name").textContent = person;
    document.getElementById("human-action").textContent = action;
  }
}

toggle.addEventListener("click", () => setWalkthrough(walkthrough.hidden));
document.getElementById("respond-to-task").addEventListener("click", () => {
  document.getElementById("rehearsal-message").focus();
});
inspect(0);
