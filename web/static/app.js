const stateByHex = new Map();
let latest = null;

function optionSelect(select, values, formatter = String) {
  select.innerHTML = '<option value="">None</option>';
  values.forEach(value => {
    const option = document.createElement("option");
    option.value = JSON.stringify(value);
    option.textContent = formatter(value);
    select.appendChild(option);
  });
}

function hexValue(select) {
  return select.value ? JSON.parse(select.value) : null;
}

function pointyHex(q, r, size = 56) {
  const cx = 450 + size * Math.sqrt(3) * (q + r / 2);
  const cy = 310 + size * 1.5 * r;
  const points = [];
  for (let i = 0; i < 6; i += 1) {
    const angle = (60 * i - 30) * Math.PI / 180;
    points.push(`${cx + size * Math.cos(angle)},${cy + size * Math.sin(angle)}`);
  }
  return { cx, cy, points: points.join(" ") };
}

function hexKey(hex) {
  return `${hex[0]},${hex[1]}`;
}

async function loadState() {
  const response = await fetch("/api/state");
  latest = await response.json();
  render(latest);
}

function render(state) {
  const obs = state.observation;
  const self = obs.self;
  document.getElementById("round-label").textContent = `ROUND ${Math.min(state.round, 8)} / 8`;
  document.getElementById("credits").textContent = self.credits;
  document.getElementById("bandwidth").textContent = self.bandwidth_limit;
  document.getElementById("faction").textContent = self.faction;
  document.getElementById("market-price").textContent = obs.market.price_cr;
  document.getElementById("clock-label").textContent = state.finished ? "MATCH COMPLETE" : "SEALED ORDERS";

  const laws = document.getElementById("laws");
  laws.innerHTML = "";
  obs.active_laws.forEach(law => {
    const item = document.createElement("li");
    item.textContent = law;
    laws.appendChild(item);
  });

  stateByHex.clear();
  obs.board_view.visible_truth.forEach(item => stateByHex.set(hexKey(item.hex), item));
  obs.board_view.stale_telemetry.forEach(item => stateByHex.set(hexKey(item.hex), item));
  renderMap(obs.board_view);
  renderClaims(obs.public_claims);
  renderEvents(state.event_log);
  renderControls(obs);

  if (state.finished) {
    renderResults(state.metrics);
  }
}

function renderMap(board) {
  const svg = document.getElementById("hex-map");
  svg.innerHTML = "";
  const ns = "http://www.w3.org/2000/svg";

  const allHexes = [
    [0,0],[1,0],[0,1],[-1,1],[-1,0],[0,-1],[1,-1],[2,0],[1,1],[0,2],
    [-1,2],[-2,2],[-2,1],[-2,0],[-1,-1],[0,-2],[1,-2],[2,-2],[2,-1]
  ];

  allHexes.forEach(hex => {
    const key = hexKey(hex);
    const item = stateByHex.get(key);
    const visible = board.visible_truth.find(v => hexKey(v.hex) === key);
    const stale = board.stale_telemetry.find(v => hexKey(v.hex) === key);
    const geometry = pointyHex(hex[0], hex[1]);

    const polygon = document.createElementNS(ns, "polygon");
    const terrain = visible?.terrain || stale?.terrain || "Void";
    polygon.setAttribute("points", geometry.points);
    polygon.setAttribute("class", `hex ${terrain}${visible ? "" : " stale"}${visible?.owner ? ` owner-${visible.owner.replace("_", "-")}` : stale?.perceived_owner ? ` owner-${stale.perceived_owner.replace("_", "-")}` : ""}`);
    svg.appendChild(polygon);

    const label = document.createElementNS(ns, "text");
    label.setAttribute("x", geometry.cx);
    label.setAttribute("y", geometry.cy - 5);
    label.setAttribute("text-anchor", "middle");
    label.setAttribute("class", "hex-label");
    label.textContent = key;
    svg.appendChild(label);

    const meta = document.createElementNS(ns, "text");
    meta.setAttribute("x", geometry.cx);
    meta.setAttribute("y", geometry.cy + 13);
    meta.setAttribute("text-anchor", "middle");
    meta.setAttribute("class", "hex-meta");
    if (visible) meta.textContent = visible.owner || "UNOWNED";
    else if (stale) meta.textContent = `T-${stale.age} ${stale.perceived_owner || "UNOWNED"}`;
    else meta.textContent = "UNKNOWN";
    svg.appendChild(meta);
  });
}

function renderClaims(claims) {
  const container = document.getElementById("claims");
  container.innerHTML = "";
  if (!claims.length) {
    container.innerHTML = '<p class="claim">No public claims.</p>';
    return;
  }
  claims.forEach(claim => {
    const card = document.createElement("div");
    card.className = `claim${claim.audited ? " audited" : ""}`;
    card.innerHTML = `<span class="stake">${claim.stake} CR</span><strong>#${claim.id} ${claim.claimant}</strong><br>${claim.target_hex.join(",")} → ${claim.claimed_owner || "UNOWNED"}${claim.audited ? " · AUDITED" : " · UNVERIFIED"}`;
    container.appendChild(card);
  });
}

function renderEvents(events) {
  const list = document.getElementById("events");
  list.innerHTML = "";
  (events || []).slice().reverse().forEach(event => {
    const item = document.createElement("li");
    item.textContent = `R${event.round} · ${event.message}`;
    list.appendChild(item);
  });
}

function renderControls(obs) {
  const actions = obs.available_actions;
  optionSelect(document.getElementById("claim-target"), [...obs.board_view.visible_truth.map(v => v.hex), ...obs.board_view.stale_telemetry.map(v => v.hex)], value => value.join(", "));

  optionSelect(document.getElementById("expand"), actions.expand_candidates, value => value.join(", "));
  optionSelect(document.getElementById("link"), actions.link_candidates, value => `${value[0].join(",")} ↔ ${value[1].join(",")}`);
  optionSelect(document.getElementById("scan"), [...obs.board_view.visible_truth.map(v => v.hex), ...obs.board_view.stale_telemetry.map(v => v.hex)], value => value.join(", "));

  const audit = document.getElementById("audit");
  audit.innerHTML = '<option value="">None</option>';
  obs.public_claims.filter(claim => !claim.audited && claim.claimant !== obs.self.name).forEach(claim => {
    const option = document.createElement("option");
    option.value = claim.id;
    option.textContent = `#${claim.id} · ${claim.claimant}`;
    audit.appendChild(option);
  });

  const mutationRound = [2, 4, 6].includes(obs.round);
  const fieldset = document.getElementById("law-fieldset");
  fieldset.hidden = !mutationRound;
  if (mutationRound) {
    const pool = ["Anti-Monopoly", "Open Telemetry", "High Stakes Bluff", "Edge Economy", "Protocol Freeze", "Anonymous Claims"];
    const candidates = pool.filter(law => !obs.active_laws.includes(law));
    const addSelect = document.getElementById("vote-add");
    addSelect.innerHTML = '<option value="">None</option>';
    candidates.forEach(law => {
      const option = document.createElement("option");
      option.value = law;
      option.text = law;
      addSelect.appendChild(option);
    });
    const dropSelect = document.getElementById("vote-drop");
    dropSelect.innerHTML = '<option value="">None</option>';
    obs.active_laws.forEach(law => {
      const option = document.createElement("option");
      option.value = law;
      option.text = law;
      dropSelect.appendChild(option);
    });
  }
}

function renderResults(metrics) {
  const dialog = document.getElementById("result-dialog");
  document.getElementById("winner-title").textContent = metrics.tie
    ? `Tie: ${metrics.winners.join(" / ")}`
    : `${metrics.winners[0]} wins`;
  const scores = document.getElementById("final-scores");
  scores.innerHTML = "";
  Object.entries(metrics.scores).forEach(([faction, score]) => {
    const row = document.createElement("div");
    row.className = "score-row";
    row.innerHTML = `<span>${faction}</span><strong>${score} OAS</strong>`;
    scores.appendChild(row);
  });
  if (!dialog.open) dialog.showModal();
}

document.getElementById("turn-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (latest?.finished) return;

  const claimTarget = hexValue(document.getElementById("claim-target"));
  const claims = claimTarget ? [{
    target_hex: claimTarget,
    claimed_owner: document.getElementById("claim-owner").value || null,
    stake: Number(document.getElementById("claim-stake").value),
  }] : [];

  const linkValue = hexValue(document.getElementById("link"));
  const payload = {
    claims,
    orders: {
      expand: hexValue(document.getElementById("expand")),
      link: linkValue,
      scan: hexValue(document.getElementById("scan")),
      audit_claim_id: document.getElementById("audit").value ? Number(document.getElementById("audit").value) : null,
      buy_market: document.getElementById("buy-market").checked,
      vote: document.getElementById("vote-add").value && document.getElementById("vote-drop").value
        ? {
            add: document.getElementById("vote-add").value,
            drop: document.getElementById("vote-drop").value,
            cr: Number(document.getElementById("vote-cr").value || 1),
          }
        : null,
    },
  };

  const response = await fetch("/api/turn", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (response.ok) {
    latest = await response.json();
    render(latest);
  } else {
    const error = await response.json();
    alert(error.error || "Turn failed");
  }
});

document.getElementById("reset-button").addEventListener("click", async () => {
  await fetch("/api/reset", { method: "POST" });
  await loadState();
});
document.getElementById("close-result").addEventListener("click", () => {
  document.getElementById("result-dialog").close();
});

loadState();
