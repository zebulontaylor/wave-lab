"use strict";

const el = id => document.getElementById(id);
const tabs = document.querySelectorAll("nav button");
const pulseNames = {
  full: ["All gates", "surf"], logic: ["Logic only", "sparse"],
  cut: ["All + L8", "register"], cut_logic: ["Logic + L8", "wave"],
  cut10: ["All + L10", "cut10"], cut10_logic: ["Logic + L10", "cut10logic"],
  original: ["Original", "original"], off: ["FAST off", "grounded"],
  fanout2: ["Fanout 2", "fanout"], cut_off: ["Off + L8", "cutoff"],
  shuffled: ["Shuffled", "shuffled"]
};
const replayNames = {
  full: "All gates", arithmetic: "Logic only", hybrid_sparse: "Logic + cut", hybrid: "All + cut",
  fanout2: "Fanout 2", grounded: "FAST off", register: "Cut only", shuffled: "Shuffled",
  reduction: "Reduction", buffers: "Buffers", majority: "Majority", majority_inputs: "Majority inputs",
  odd: "Odd levels", even: "Even levels", hybrid_2t: "All + 2T cut"
};
const initial = ["full", "logic", "cut_logic"].filter(id => data.pulse.cases[id]);
const settings = {
  pulse: {shown: new Set(initial.length ? initial : [Object.keys(data.pulse.cases)[0]]), launch: "2", at: null},
  replay: {variant: "hybrid_sparse", frame: "arrival", at: null},
  dot: {reference: "cut", variant: "csa5", bit: "0", at: null},
  words: {left: "csax_latchleanfix", right: "csax_fallpad", preset: "fallpad", at: 129},
  fork: {sweep: "493", mode: "fixed", bias: "0", extent: "500", at: null},
  adder: {first: "0", at: 5},
  chain: {corner: "tt", schedule: "every2", at: 24},
  bounds: {corner: "tt", error: "2", frame: "arrival", control: "flat_f", end: 36, at: 36},
  sparse: {error: "2", stride: "3", end: 96, at: 96},
  routed: {corner: "tt", period: "matched", at: 5}
};
const checkpoints = [
  ["launch_Q", "Q₀", "Launch Q"], ["L1", "1", "Level 1"], ["L2", "2", "Level 2"],
  ["L3", "3", "Level 3"], ["cut_D", "D₃", "Midpoint D"], ["cut_Q", "Q₃", "Midpoint Q"],
  ["L4", "4", "Level 4"], ["L5", "5", "Level 5"], ["L6", "6", "Level 6"],
  ["output_D", "D", "Result D"], ["output_Q", "Q", "Result Q"]
];
let view = "pulse";
let plot;

function number(value, digits = 2) {
  return value.toLocaleString("en-US", {maximumFractionDigits: digits}).replace("-", "−");
}

function width(value) {
  return value > 0 && value < 0.001 ? "&lt;0.001" : number(value, value < 1 ? 3 : 2);
}

function range({lo, hi}) {
  return `${number(lo)} to ${number(hi)}`;
}

function select(key, label, choices) {
  const options = choices.map(([value, name]) =>
    `<option value="${value}">${name}</option>`).join("");
  return `<label>${label}<select id="${key}">${options}</select></label>`;
}

function controls() {
  const state = settings[view];
  if (view === "words") return wordControls(state);
  const corner = select("corner", "Corner", ["tt", "ff", "ss"].map(c => [c, c.toUpperCase()]));
  const stress = select("error", "Delay errors",
    (view === "bounds" ? Object.keys(data.bounds[state.corner].cases) : [0, 2])
      .map(e => [e, e == 0 ? "0%" : `±${e}%`]));
  const depth = `<label>Last stage<input id="end" type="number" min="1" max="${view === "bounds" ? 36 : 96}" step="1"></label>`;
  let inputs;
  if (view === "pulse") {
    el("settings").innerHTML = Object.keys(pulseNames).filter(id => data.pulse.cases[id]).map(id => {
      const [name, color] = pulseNames[id];
      return `<label class="case ${color}"><input type="checkbox" value="${id}" ${state.shown.has(id) ? "checked" : ""}>${name}</label>`;
    }).join("");
    const boxes = el("settings").querySelectorAll("input");
    for (const input of boxes) {
      input.disabled = input.checked && state.shown.size === 1;
      input.addEventListener("change", () => {
        if (input.checked) state.shown.add(input.value);
        else state.shown.delete(input.value);
        for (const box of boxes) box.disabled = box.checked && state.shown.size === 1;
        state.at = null;
        render();
      });
    }
    return;
  }
  if (view === "fork") {
    inputs = select("sweep", "Vary", [["493", "Gate 493"], ["492", "Gate 492"], ["both", "Both equally"]])
      + select("mode", "Delay", [["fixed", "Fixed"], ["early", "Early only"]]);
    const grid = state.sweep === "493" && state.mode === "fixed";
    if (grid) {
      inputs += select("bias", "Hold 492 at", Array.from({length: 51}, (_, i) => [i * 10, `${i * 10} ps`]));
    }
    if (!grid || state.bias === "0") {
      const limit = state.mode === "fixed" ? 1800 : 1000;
      inputs += select("extent", "Range", [["500", "0–500 ps"], [limit, `0–${number(limit)} ps`]]);
    }
  } else if (view === "replay") {
    const candidates = Object.keys(data.replay.runs).filter(id => !["full", "arithmetic"].includes(id));
    inputs = select("variant", "Compare", candidates.map(id => [id, replayNames[id]]))
      + select("frame", "Arrival range", [["arrival", "Nominal launch"], ["pooled", "All three offsets"]]);
  } else if (view === "dot") {
    const candidates = Object.keys(data.dot).filter(id => !["cut", "pipe", "original"].includes(id));
    inputs = select("reference", "Registered", [["cut", "Low-sum cut"], ["pipe", "Product registers"]])
      + select("variant", "Wave variant", candidates.map(id => [id, id]));
  } else if (view === "adder") {
    inputs = select("first", "Launches", [["0", "0–3"], ["1", "1–3"]]);
  } else if (view === "chain") {
    inputs = corner;
    if (state.corner === "tt") {
      inputs += select("schedule", "Additional schedule", [
        ["every2", "Every 2 gates"], ["every4", "Every 4 gates"], ["stale", "Every gate at 54 ps"]
      ]);
    }
  } else if (view === "bounds") {
    inputs = corner + stress + select("frame", "Time reference", [
      ["arrival", "First timing edge"], ["phase", "Local pulse"]
    ]) + select("control", "Wave control", [
      ["flat_f", "Matched delay"], ["flat_s", "FAST low"]
    ]) + depth;
  } else if (view === "sparse") {
    inputs = select("stride", "Assist stride", [1, 2, 3, 4, 5].map(i => [i, `${i} ${i === 1 ? "gate" : "gates"}`])) + stress + depth;
  } else {
    inputs = corner;
    if (state.corner !== "ss") {
      inputs += select("period", "Clock periods", [["matched", "Same period"], ["tested", "Wave at tested period"]]);
    }
  }
  el("settings").innerHTML = inputs;
  for (const input of el("settings").querySelectorAll("input, select")) {
    input.value = state[input.id];
    input.addEventListener("change", () => {
      if (input.id === "end") {
        const n = input.valueAsNumber;
        if (Number.isFinite(n)) {
          state.end = Math.max(1, Math.min(Number(input.max), Math.round(n)));
          state.at = state.end;
        }
        input.value = state.end;
      } else {
        state[input.id] = input.value;
        if (view === "dot" || view === "replay") state.at = null;
        if (view === "fork") {
          state.at = null;
          if (input.id === "mode" && state.extent !== "500") {
            state.extent = state.mode === "fixed" ? "1800" : "1000";
          }
          controls();
          el(input.id).focus();
        }
        if (input.id === "corner" && view !== "bounds") {
          controls();
          el("corner").focus();
        }
      }
      render();
    });
  }
}

function forks({sweep, mode, bias, extent}) {
  const activeBias = sweep === "493" && mode === "fixed" ? Number(bias) : 0;
  const max = activeBias ? 500 : Number(extent);
  const samples = data.fork[mode].filter(([a, b]) => {
    if (a > max || b > max) return false;
    if (sweep === "493") return b === activeBias;
    if (sweep === "492") return a === 0;
    return a === b;
  });
  const offsets = samples.map(([a, b]) => sweep === "492" ? b : a);
  const series = [8, 9].map((bit, i) => ({
    name: `Bit ${bit}`, color: i ? "surf" : "wave",
    points: samples.map(row => {
      const [lo, hi, early, late] = row.slice(2 + 4 * i, 6 + 4 * i);
      return {arrival: {lo, hi, width: hi - lo}, early, late};
    })
  }));
  const limits = samples.map(row => row[10]);
  const changes = [];
  for (const sense of ["early", "late"]) {
    for (const item of series) {
      const change = item.points.findIndex(p => p[sense] !== item.points[0][sense]);
      if (change > 0) {
        const via = item.points[change][sense];
        const route = via ? `gate ${via}` : "the bypass";
        changes.push(`${item.name}’s ${sense} path switches to ${route} at ${offsets[change]} ps.`);
      }
    }
  }
  const note = changes.join(" ") || "Both bits keep the same early and late paths throughout this sweep.";
  return {
    frame: "arrival", end: samples.length - 1, series, samples, limits, offsets, note,
    context: "csa1 at TT. Times start at the input clock edge.",
    axis: sweep === "both" ? "Delay at each gate (ps)" : `Delay at gate ${sweep} (ps)`,
    caption: [
      "The earliest D arrival follows the fastest branch.",
      "The dashed bound adds 20 ps guard and 20 ps uncertainty to the widest internal span."
    ],
    details: [
      "The two carry forks are _493_/Y and _492_/X. The bypasses run through _491_/Y for bit 8 and _497_/Y for bit 9. OpenSTA propagates each offset with fixed slew and load. Fixed delay shifts both extrema. Early only shifts each polarity’s minimum and holds its maximum fixed.",
      "The 493-only sweep uses 2 ps steps through 500 ps. The other sweeps use 10 ps steps. A reported switch is the first sampled point on the new path.",
      "The separation bound covers all 252 logic outputs. Setup and hold at the receivers also constrain a shared capture edge. Source: saturation/sweep.csv."
    ]
  };
}

function forkReadout(index) {
  const [a, b] = plot.samples[index];
  const [floor, pin, local493, local492] = plot.samples[index].slice(10);
  el("readout").innerHTML = plot.series.map(({name, color, points}, i) => {
    const {arrival, early, late} = points[index];
    const route = id => id ? `Gate ${id}` : `Bypass ${i ? 497 : 491}`;
    return `<tr><th scope="row" class="${color}">${name}</th><td>${number(arrival.lo)}</td>
      <td>${route(early)}</td><td>${number(arrival.hi)}</td><td>${route(late)}</td><td>${number(arrival.width)}</td></tr>`;
  }).join("");
  el("fork-status").textContent = `Gate ${pin}/Y sets the internal bound at ${number(floor)} ps. Local spans are ${number(local493)} ps at 493 and ${number(local492)} ps at 492.`;
  return `493 +${number(a)} ps, 492 +${number(b)} ps`;
}

function levelSeries(items) {
  // A register adds a second checkpoint at the same horizontal coordinate.
  const cuts = new Set(items.map(item => item.run.cut?.level).filter(Boolean));
  const levels = [];
  for (let depth = 0; depth <= 15; depth++) {
    levels.push(depth);
    if (cuts.has(depth)) levels.push(depth);
  }
  for (const item of items) {
    const {run} = item;
    item.points = levels.map((depth, i) => {
      if (levels[i - 1] !== depth) return run.points[depth];
      return run.cut?.level === depth ? run.restart : null;
    });
  }
  return {levels, end: levels.length - 1, series: items};
}

function pulse({shown}) {
  const {cases, answers, period} = data.pulse;
  const active = Object.keys(cases).filter(id => shown.has(id));
  const series = active.map(id => {
    const run = cases[id];
    const [name, color] = pulseNames[id];
    const correct = run.stored.filter((word, i) => word === answers[i]).length;
    const score = `${correct}/${answers.length} at ${number(run.read)} ps`;
    return {name, color, run, score};
  });
  const faults = series.filter(item => !item.run.passed);
  const notes = [];
  for (const {name, run} of faults) {
    const {failure, bank_errors, cut} = run;
    if (failure?.bad) {
      const counts = [];
      if (failure.missing) counts.push(`${failure.missing} missing`);
      if (failure.runt) counts.push(`${failure.runt} weak`);
      const other = failure.bad - failure.missing - failure.runt;
      if (other) counts.push(`${other} invalid`);
      notes.push(`${name} stops at level ${failure.level} with ${counts.join(" and ")} ${failure.bad === 1 ? "pulse" : "pulses"}.`);
    }
    if (bank_errors.length) notes.push(`${name} fails the register check at level ${cut.level}.`);
    if (run.storage_error) notes.push(`${name} fails the output storage check.`);
    if (!failure && !run.storage_error && !bank_errors.length) notes.push(`${name} fails the read check.`);
  }
  const cutSizes = new Map(series.filter(item => item.run.restart).map(({run}) =>
    [run.cut.level, run.cut.pins]));
  const banks = [...cutSizes].map(([depth, pins]) => `${pins} registers at level ${depth}`).join(" or ");
  const missing = data.pulse.missing.map(id => pulseNames[id][0]);
  const context = `TT, ${answers.length} words at ${number(period)} ps intervals.`
    + (missing.length ? ` No saved run for ${missing.join(", ")}.` : "");
  return {
    ...levelSeries(series), frame: "arrival", context, extra: "Widest word",
    note: notes.join(" ") || (banks ? `The cut uses ${banks} and captures at 1,500 ps.` : ""),
    warning: faults.length > 0,
    caption: [
      "The bands cover pulse rises across all gates and words at each level.",
      banks ? "Vertical steps mark the spread before and after each register cut." : "Each curve ends at the last complete level."
    ],
    details: [
      "The ngspice sweep measures rises on the active rail. The widest word is the largest range among gates for a single launch. The stored sum is checked separately at the listed read time.",
      "All gates uses the faster 1.15 µm timing chain. Logic only assists AND, XOR and majority gates. Fanout 2 assists gates that drive two loads. Shuffled keeps the logic-only count at each level and changes which gates receive FAST.",
      "A failed pulse or register check ends the trace. The XOR table reports the recorded crossings even after a failure.",
      ...faults.filter(item => item.run.bank_errors.length).map(({name, run}) =>
        `${name} register check, first error: ${run.bank_errors[0]}`),
      "Sources: dot/levels.csv, dot/results.json and dot/xor.csv."
    ]
  };
}

function showXor() {
  const launch = el("launch").value;
  settings.pulse.launch = launch;
  const expected = data.pulse.answers[launch];
  el("answer").textContent = `Expected sum ${expected}`;
  el("xor-readout").innerHTML = plot.series.map(({name, color, run}) => {
    const row = run.xor[launch];
    const result = run.stored[launch];
    const skew = row.skew === null ? "—" : number(row.skew);
    const overlap = row.overlap === null ? "—" : number(row.overlap);
    const status = row.status === "pass" ? "Pass" : row.status;
    return `<tr><th scope="row" class="${color}">${name}</th>
      <td>${skew}</td><td>${overlap}</td><td>${number(row.peak, 3)}</td>
      <td class="${row.status === "pass" ? "" : "negative"}">${status}</td>
      <td class="${result === expected ? "" : "negative"}">${result ?? "—"}</td></tr>`;
  }).join("");
}

function launchShift({variant, frame}) {
  const {runs, words} = data.replay;
  const ids = ["full", "arithmetic", variant];
  const series = ids.map((id, i) => {
    const run = runs[id];
    return {name: replayNames[id], color: ["surf", "sparse", "register"][i], run};
  });
  const full = runs.full.points.at(-1);
  const logic = runs.arithmetic.points.at(-1);
  const note = frame === "arrival"
    ? `Logic-only assistance narrows the output spread from ${number(full.arrival.width)} to ${number(logic.arrival.width)} ps. Its largest paired shift rises from ${number(full.shift)} to ${number(logic.shift)} ps.`
    : `Across all offsets, logic-only assistance raises the output spread from ${number(full.pooled.width)} to ${number(logic.pooled.width)} ps.`;
  return {
    ...levelSeries(series), frame, paired: true, note, extra: "Largest shift",
    context: `TT model · ${number(words)} held-out words · launch offsets −35, 0 and +35 ps`,
    caption: [
      frame === "arrival" ? "The bands pool all nets and words at nominal launch." : "The bands pool all nets, words and launch offsets.",
      "Dashed curves pair the same net and word across the two extreme offsets."
    ],
    details: [
      "The model keeps all predicted arrivals, including words with a failed guard. Clipping limits the early input correction to 40 ps. A word can be clipped and fail a guard.",
      "The ideal cut starts a fresh pulse train with simultaneous launches. Its 1,500 ps capture removes the input shift by construction. The two-period cut instead captures at 2,000 ps.",
      "Sources: tree_replay/levels.csv and tree_replay/summary.json."
    ]
  };
}

function showGuards() {
  el("guards-readout").innerHTML = plot.series.map(({name, color, run}) => {
    const row = (label, counts) => `<tr><th scope="row" class="${color}">${name}</th><td>${label}</td>`
      + counts.map(count => `<td>${number(count)}</td>`).join("") + "</tr>";
    return row("Failed", run.failed) + row("Clipped", run.clipped);
  }).join("");
}

function dot({reference, variant}) {
  const ids = [reference, "original", variant];
  const layouts = ids.map(id => data.dot[id]);
  const cut = layouts[0].levels.find(row => row.point === "cut_D").depth;
  const depth = row => row.depth + row.stage * cut;
  const maxDepth = Math.max(...layouts.flatMap(layout =>
    layout.levels.filter(p => p.point === "logic").map(depth)));
  const checkpoints = [{name: "Launch Q", label: "0"}];
  for (let d = 1; d <= maxDepth; d++) {
    checkpoints.push({name: `Depth ${d}`, label: String(d)});
    if (d === cut) {
      checkpoints.push({name: "Midpoint D", label: "D₁"}, {name: "Midpoint Q", label: "Q₁"});
    }
  }
  checkpoints.push({name: "Result D", label: "D₂"}, {name: "Result Q", label: "Q₂"});
  const end = checkpoints.length - 1;
  const index = {
    launch_Q: 0, cut_D: cut + 1, cut_Q: cut + 2,
    output_D: end - 1, output_Q: end
  };
  const series = layouts.map((layout, i) => {
    const points = Array(end + 1);
    for (const row of layout.levels) {
      const n = depth(row);
      const position = row.point === "logic" ? n + (n > cut ? 2 : 0) : index[row.point];
      points[position] = row;
    }
    const [low, high] = layout.window;
    const window = high === null ? `≥${low}` : high < low ? "None" : `${low}–${high}`;
    const status = layout.legal ? "" : high < low ? "No window" : "Fails";
    return {
      points, name: ["Registered", "Original wave", variant][i],
      color: ["register", "wave", "sparse"][i], window, status, bits: layout.bits
    };
  });
  const midpoint = series[0].points;
  const before = midpoint[cut + 1].arrival.width;
  const after = midpoint[cut + 2].arrival.width;
  const note = `The midpoint register reduces spread from ${number(before)} ps at D₁ to ${number(after)} ps at Q₁. A layout that fails timing stops at D₂.`;
  return {
    frame: "arrival", end, series, checkpoints, note, extra: "Widest pin",
    context: `Four 4 × 4 products · TT · ${number(layouts[0].period)} ps period · capture at ${number(2 * layouts[0].period)} ps`,
    caption: [
      "Static bounds span all pins at each logic depth.",
      "The curves track the full range, including the register pins at D₁ and Q₁."
    ],
    details: [
      "Static timing includes clock insertion. Depth counts logic gates on the longest path to each pin. Delay cells add time without adding depth. After the midpoint register, depth continues from the deepest first-stage gate.",
      "D₁ and Q₁ mark the midpoint. D₂ and Q₂ mark the result. Dashed segments skip absent checkpoints. The TT period window includes setup, next-wave hold, pulse width and internal guards where applicable.",
      "The output bit table reports capture bounds relative to launch. Negative slack flags a failed check at edge 2. Other checks can rule out a period even if each output bit meets setup and hold.",
      "Sources: tree_sta/levels.csv, tree_sta/layouts.csv, tree_sta/windows.csv and tree_sta/bits.csv."
    ]
  };
}

function showBits() {
  const bit = el("bit").value;
  settings.dot.bit = bit;
  el("bit-readout").innerHTML = plot.series.map(({name, color, bits}) => {
    const {early, late, setup, hold} = bits[bit];
    const slack = v => `<td class="${v < 0 ? "negative" : ""}">${number(v)}</td>`;
    return `<tr><th scope="row" class="${color}">${name}</th><td>${number(early)}</td><td>${number(late)}</td>${slack(setup)}${slack(hold)}</tr>`;
  }).join("");
}

function adder({first}) {
  const rows = data.adder[first];
  const series = [
    {name: "FAST off", color: "wave", points: rows.off},
    {name: "FAST on", color: "surf", points: rows.on}
  ];
  const [input, output] = [rows.on[0], rows.on[5]];
  const note = `With FAST on, the largest paired shift falls from ${number(input.shift)} to ${number(output.shift)} ps. The joint spread grows from ${number(input.arrival.width)} to ${number(output.arrival.width)} ps.`;
  return {
    frame: "arrival", end: 5, series, note, paired: true, extra: "Largest shift",
    context: "2-bit adder · TT · 3 + 1 · ±50 mV transmitter threshold shift",
    caption: [
      "Each band covers both threshold settings across the selected launches.",
      "Dashed curves compare the same signal on the same launch."
    ],
    details: [
      "The extracted circuit repeats the same addition. Level 0 is the transmitter bank. Levels 1–5 are logic outputs. The table identifies the signal and launch with the largest absolute shift.",
      "All four runs passed the pulse and receiver checks. The simulation used a 4 ps maximum timestep. Source: arithmetic/macro.csv."
    ]
  };
}

function connected({corner, schedule}) {
  const tt = corner === "tt";
  const second = tt ? schedule : "every";
  const names = {
    ground: "FAST low", every: tt ? "Every gate" : "Fixed step",
    every2: "Every 2 gates", every4: "Every 4 gates", stale: "Short step", tracked: "Tracked step"
  };
  const series = ["ground", second, tt ? "every" : "tracked"].map((mode, i) => {
    const run = data.chain[corner + "_" + mode];
    return {
      name: names[mode], color: ["wave", "sparse", "surf"][i],
      points: run.series, step: mode === "ground" ? "—" : number(run.step), failure: run.failure
    };
  });
  const failure = series[1].failure;
  const context = "9 offsets from −80 to +80 ps · 960 ps period · ideal FAST pulses · process only";
  const note = failure
    ? `The fixed 57 ps step fails reset at gate ${failure[0]}, launch ${failure[1]}. The orange trace stops at gate ${failure[0] - 1}.`
    : tt
      ? "With a 57 ps step at every gate, the spread falls from 160 ps at launch to " +
        width(series[2].points[24].arrival.width) + " ps at gate 24."
      : "The tracked schedule scales the TT timing step by the ratio of grounded gate delays at this corner and TT.";
  return {
    frame: "arrival", end: 24, context, note, warning: Boolean(failure), series, extra: "Step per gate",
    caption: [
      "The bands span nine input offsets at each gate.",
      "The curves show how much of the initial 160 ps spread survives."
    ],
    details: [
      "The ngspice sweep uses 24 connected SKY130 AND gates. Launch offsets advance in 20 ps steps. The corners vary process only at 1.8 V and 25 °C.",
      "The step is per gate. At FF and SS the tracked schedule uses the median delay of interior grounded gates. The reset screen includes warmups and drain.",
      "Sources: chain/events.csv and tracking/events.csv."
    ]
  };
}

function compareBounds({corner, error, frame, control, end}) {
  const {cases, hop, slow} = data.bounds[corner];
  const rows = cases[error];
  const surfing = rows.surf.slice(0, end + 1).map(point => point[frame].width);
  const minimum = Math.min(...surfing);
  const stage = surfing.indexOf(minimum);
  const delay = control === "flat_f" ? hop : slow;
  const context = `Isolated AND model · 1.8 V, 25 °C · Pulse hop ${number(hop)} ps · Wave delay ${number(delay)} ps`;
  const note = frame === "arrival"
    ? `Surfing reaches its narrowest arrival band at stage ${stage} (${width(minimum)} ps). The local pulse also drifts when hop delays vary.`
    : `A negative phase means data leads the local pulse. The phase band follows the pulse even as its arrival time drifts.`;
  return {
    frame, end, context, note,
    series: [
      {name: "Wave", color: "wave", points: rows[control]},
      {name: "Surfing", color: "surf", points: rows.surf}
    ],
    extra: frame === "arrival" ? "Phase spread" : "Arrival spread",
    caption: [
      frame === "arrival" ? "The bounds include drift of the timing pulse." : "The bounds track data relative to its intended pulse.",
      "The curves show the full range after each stage under independent delay errors."
    ],
    details: [
      "Each stage repeats the same isolated AND response. Launch phases span one hop around the stable phase. The period is 24 hops. The wave control has constant delay and uses the same timing reference.",
      "Data and hop delays vary independently at each stage. Aligned errors give the absolute extrema. Opposing errors give the phase extrema. At ±10% there is no locking hop.",
      "Source: bounds/series.csv and bounds/checks.json."
    ]
  };
}

function compareSpacing({stride, error, end}) {
  const chosen = data.sparse[stride];
  const test = chosen["e" + error];
  const steady = test.steady;
  const series = [{name: "Every gate", color: "surf", points: data.sparse[1]["e" + error].series}];
  if (stride !== "1") {
    series.push({name: `Every ${stride} gates`, color: "sparse", points: test.series});
  }
  const hops = test.hop_open_ps;
  const context = `Isolated AND model · TT at 1.8 V, 25 °C · Timing hop ${number(chosen.hop_ps, 3)} ps per group`;
  const note = steady
    ? `Open hop window ${number(hops[0], 3)}–${number(hops[1], 3)} ps. The steady peak occurs just before assistance. After assistance the spread is ${width(steady.post_ps)} ps. The phase endpoints first come within 1 ps of their limits at stage ${number(test.within_1ps_stage)}.`
    : `No locking hop. The lower limit (${number(hops[0], 3)} ps) exceeds the upper limit (${number(hops[1], 3)} ps). In the isolated model the late edge passes the trailing crossing at stage ${test.nominal_exit_stage}, the recovery screen flags stage ${test.first_guard_stage}, and the late edge passes the next stable phase at stage ${test.slip_stage}.`;
  return {
    frame: "phase", end, context, note, warning: !steady, series, extra: "Steady peak",
    caption: [
      "The phase bounds follow a reference that advances between timing taps.",
      stride === "1" ? "The curve shows phase spread after each assisted gate." : "Dots mark the spread immediately before each assisted gate."
    ],
    details: [
      "Stage n is after n gates, before gate n + 1. The reference advances by equal steps between pulses.",
      "Data and timing delays vary independently. Each stride uses its own optimized hop. The recovery screen combines extremes that may come from different timing chains. Source: sparse/results.json."
    ]
  };
}

function compareRouted({corner, period}) {
  const {condition, layouts} = data.routed[corner];
  const register = layouts.parity_pipe;
  const wave = layouts.parity_wave;
  const regPeriod = Object.keys(register)[0];
  const wavePeriod = period === "matched" && wave[regPeriod] ? regPeriod : Object.keys(wave).find(p => p !== regPeriod);
  const midpoint = register[regPeriod];
  const series = [
    {name: "Wave", color: "wave", points: checkpoints.map(([id]) => wave[wavePeriod][id])},
    {name: "Registered", color: "register", points: checkpoints.map(([id]) => midpoint[id])}
  ];
  const [, temperature, voltage] = condition.split("_");
  const conditions = `${temperature.replace("n", "−").replace("C", " °C").replace("025", "25")}, ${voltage.replace("v", ".")} V`;
  const context = `Routed SKY130 · ${conditions} · Registered ${regPeriod} ps, wave ${wavePeriod} ps · Both capture at edge 2`;
  const note = `The eight midpoint D pins span ${midpoint.cut_D.arrival.width} ps. After capture, Q spans ${midpoint.cut_Q.arrival.width} ps. The dashed wave segment skips both midpoint checkpoints.`
    + (corner === "ss" ? " The registered period exceeds the wave’s legal range at SS." : "");
  return {
    frame: "arrival", end: checkpoints.length - 1, context, note, series, extra: "Widest pin",
    caption: [
      "The bands span both transition directions at each level and register pin.",
      "Each curve measures the spread across the whole pin group."
    ],
    details: [
      "Static timing bounds for two 64-bit parity trees include clock insertion and both transition directions. The widest pin is the largest individual pin span.",
      "D₃ and Q₃ are midpoint register pins. D and Q are output register pins. The registered layout uses its minimum legal period. Sources: routed/envelopes.csv and routed/windows.csv."
    ]
  };
}

async function render() {
  const state = settings[view];
  if (view === "words") {
    const {left, right} = state;
    el("content").hidden = true;
    el("context").textContent = "Reading saved D transitions…";
    try {
      const comparison = await wordPlot(state);
      if (view !== "words" || state.left !== left || state.right !== right) return;
      plot = comparison;
    } catch (error) {
      if (view === "words") el("context").textContent = `Could not read the D transitions. ${error.message}`;
      return;
    }
  } else {
    plot = {pulse, replay: launchShift, dot, fork: forks, adder, chain: connected, bounds: compareBounds, sparse: compareSpacing, routed: compareRouted}[view](state);
  }
  el("content").hidden = false;
  el("content").classList.toggle("words", view === "words");
  el("events").hidden = view !== "words";
  if (state.at === null) {
    state.at = view === "fork" ? plot.limits.indexOf(Math.min(...plot.limits)) : plot.end - Number(view === "dot");
  }
  el("context").textContent = plot.context;
  el("legend").hidden = view === "pulse";
  el("legend").innerHTML = plot.series.map(item => `<span class="key ${item.color}">${item.name}</span>`).join("");
  el("fork-status").hidden = view !== "fork";
  if (view === "words") {
    el("legend").innerHTML = plot.series.map(item => `<span class="key line ${item.color}">${item.name}</span>`).join("");
  } else if (view === "fork") {
    el("legend").innerHTML = '<span class="key line wave">Bit 8</span><span class="key line surf">Bit 9</span><span class="key line limit sparse">Internal bound</span>';
  }
  const phase = plot.frame === "phase";
  el("part-a").textContent = plot.caption[0];
  el("part-b").textContent = plot.caption[1];
  el("band-title").lastElementChild.textContent = view === "words" ? "D transitions by bit"
    : view === "fork" ? "Earliest D arrival (ps)"
    : phase ? "Phase relative to the local pulse (ps)"
    : view === "chain" ? "Latency from nominal launch (ps)"
    : view === "pulse" || view === "replay" ? "Pulse arrival from launch (ps)"
    : view === "bounds" ? "Arrival from the first timing edge (ps)" : "Arrival from the launch clock (ps)";
  el("spread-title").lastElementChild.textContent = view === "words" ? "Word spread (ps)"
    : view === "fork" ? "Spread and separation (ps)"
    : phase ? "Phase spread (ps)" : view === "chain" ? "Latency spread (ps)" : "Arrival spread (ps)";
  el("measures").hidden = !plot.paired;
  el("bits").hidden = view !== "dot";
  el("xor").hidden = view !== "pulse";
  el("guards").hidden = view !== "replay";
  if (view === "pulse") {
    el("launch").value = state.launch;
    showXor();
  }
  if (view === "replay") showGuards();
  if (view === "dot") {
    el("bit").value = state.bit;
    showBits();
  }
  el("position").max = plot.end;
  el("position").min = view === "words" ? 1 : 0;
  const time = phase ? "Phase" : view === "chain" ? "Latency" : "Arrival";
  const headers = view === "words" ? ["Layout", "Final D range (ps)", "Changed span (ps)", "All-edge span (ps)", "Extra edges"]
    : view === "fork" ? ["Output", "Early (ps)", "Via", "Late (ps)", "Via", "Span (ps)"]
    : [plot.paired || view === "pulse" ? "FAST" : "Layout", time + " (ps)", "Spread (ps)", plot.extra + " (ps)"];
  if (view === "dot") headers.push("TT window (ps)");
  if (view === "pulse") headers.push("Correct reads");
  if (view === "replay") headers.push("Failed words by offset");
  el("columns").innerHTML = headers.map(name => `<th scope="col">${name}</th>`).join("");
  el("note").classList.toggle("warning", Boolean(plot.warning));
  el("note").textContent = plot.note;
  el("details").replaceChildren(...plot.details.map(text => {
    const paragraph = document.createElement("p");
    paragraph.textContent = text;
    return paragraph;
  }));
  if (view !== "words") draw();
  move(state.at);
}

function move(index) {
  if (view === "words") {
    if (!el("content").hidden) showWord(index);
    return;
  }
  const state = settings[view];
  state.at = Math.max(0, Math.min(plot.end, index));
  const level = plot.levels?.[state.at];
  const name = view === "fork" ? forkReadout(state.at)
    : view === "routed" ? checkpoints[state.at][2]
    : view === "dot" ? plot.checkpoints[state.at].name
    : plot.levels && level === plot.levels[state.at - 1] ? `Relaunch at level ${level}`
    : plot.levels ? `Level ${level} of 15`
    : plot.paired ? `Level ${state.at} of ${plot.end}` : `Stage ${state.at} of ${plot.end}`;
  el("position").value = state.at;
  el("position").setAttribute("aria-valuetext", name);
  el("current").textContent = name;
  if (view !== "fork") el("readout").innerHTML = plot.series.map(({name, color, points, step, failure, window, status, run, score}) => {
    const point = points[state.at];
    const heading = `<th scope="row" class="${color}">${name}</th>`;
    let timing = "";
    if (view === "dot") {
      timing = `<td class="${status ? "negative" : ""}">${status === "No window" ? "None" : window + (status ? " · fails" : "")}</td>`;
    } else if (view === "pulse") {
      const bank = run.bank_errors.length ? "<small>Bank failed</small>" : "";
      timing = `<td class="${run.passed ? "" : "negative"}">${score}${bank}</td>`;
    } else if (view === "replay") {
      const rejected = run.failed.some(n => n);
      timing = `<td class="${rejected ? "negative" : ""}">${run.failed.map(n => number(n)).join(" / ")}</td>`;
    }
    if (!point) {
      let reason = failure ? `Reset failed at gate ${failure[0]}` : "No midpoint register";
      if (plot.levels) {
        reason = run.failure && level >= run.failure.level ? `Incomplete at level ${run.failure.level}` : "No relaunch";
      }
      if (view === "dot" && state.at === plot.end) reason = "Capture fails";
      else if (view === "dot" && !plot.checkpoints[state.at].name.startsWith("Midpoint")) reason = "No pins at this depth";
      return `<tr>${heading}<td colspan="3">${reason}</td>${timing}</tr>`;
    }
    const band = point[plot.frame];
    let extra;
    if (view === "replay") {
      extra = number(point.shift);
    } else if (plot.paired) {
      extra = `${number(point.shift)} <small>${point.signal}, launch ${point.launch}</small>`;
    } else if (view === "chain") {
      extra = step;
    } else if (view === "bounds") {
      extra = width(point[plot.frame === "phase" ? "arrival" : "phase"].width);
    } else if (view === "sparse") {
      const stride = color === "surf" ? 1 : state.stride;
      const steady = data.sparse[stride]["e" + state.error].steady;
      extra = steady ? width(steady.peak_ps) : "No lock";
    } else {
      extra = number(point.widest);
    }
    return `<tr>${heading}<td>${range(band)}</td><td>${width(band.width)}</td><td>${extra}</td>${timing}</tr>`;
  }).join("");
  for (const svg of document.querySelectorAll("svg")) {
    const {x, y, top, bottom, spread} = svg.layout;
    let markers = `<line class="cursor" x1="${x(state.at)}" x2="${x(state.at)}" y1="${top}" y2="${bottom}"/>`;
    for (const {color, points} of plot.series) {
      const band = points[state.at]?.[plot.frame];
      if (!band) continue;
      const values = spread ? [band.width] : view === "fork" ? [band.lo] : [band.lo, band.hi];
      if (plot.paired && spread) values.push(points[state.at].shift);
      for (const value of values) {
        markers += `<circle class="marker ${color}" cx="${x(state.at)}" cy="${y(value)}" r="4.5"/>`;
      }
    }
    if (spread && view === "fork") {
      markers += `<circle class="marker sparse" cx="${x(state.at)}" cy="${y(plot.limits[state.at])}" r="4.5"/>`;
    }
    svg.querySelector(".markers").innerHTML = markers;
  }
}

function ticks(lo, hi, target) {
  const unit = (hi - lo) / target;
  const magnitude = 10 ** Math.floor(Math.log10(unit));
  const step = magnitude * [1, 2, 2.5, 5, 10].find(f => f * magnitude >= unit);
  const start = Math.floor(lo / step);
  const stop = Math.ceil(hi / step);
  return Array.from({length: stop - start + 1}, (_, i) => (i + start) * step);
}

function drawSeries(item, x, y, spread) {
  if (view === "fork") {
    const points = item.points.map(({arrival}, i) => `${x(i)},${y(spread ? arrival.width : arrival.lo)}`);
    return `<polyline class="edge ${item.color}" points="${points.join(" ")}"/>`;
  }
  const rows = item.points.slice(0, plot.end + 1)
    .map((point, index) => ({index, band: point?.[plot.frame]})).filter(row => row.band);
  const paths = [];
  let segment = [];
  for (const row of rows) {
    // Uncut schedules skip relaunch checkpoints without a break in the trace.
    if (!plot.levels && segment.length && segment.at(-1).index + 1 !== row.index) {
      paths.push(segment, [segment.at(-1), row]);
      segment = [];
    }
    segment.push(row);
  }
  paths.push(segment);
  let lines = "";
  for (const path of paths) {
    const coords = key => path.map(({index, band}) => `${x(index)},${y(band[key])}`);
    const gap = !plot.levels && path.at(-1).index - path[0].index + 1 !== path.length;
    const edge = points => `<polyline class="edge ${gap ? "gap" : ""}" points="${points.join(" ")}"/>`;
    if (spread) {
      lines += edge(coords("width"));
      if (plot.paired) {
        const shifts = path.map(({index}) => `${x(index)},${y(item.points[index].shift)}`);
        lines += `<polyline class="edge paired" points="${shifts.join(" ")}"/>`;
      }
    } else {
      const early = coords("lo");
      const late = coords("hi");
      if (!gap) lines += `<polygon class="band" points="${early.concat(late.slice().reverse()).join(" ")}"/>`;
      lines += edge(early) + edge(late);
    }
  }
  if (spread && (view === "routed" || view === "dot" || view === "pulse" || (view === "sparse" && item.color === "sparse"))) {
    for (const {index, band} of rows) {
      if (view !== "sparse" || (index + 1) % settings.sparse.stride === 0) {
        lines += `<circle cx="${x(index)}" cy="${y(band.width)}" r="2.7" fill="var(--color)"/>`;
      }
    }
  }
  return `<g class="${item.color}">${lines}</g>`;
}

function axisLabels(x, bottom) {
  const label = (position, text) => `<text x="${x(position)}" y="${bottom + 18}" text-anchor="middle">${text}</text>`;
  if (view === "fork") {
    const limit = plot.offsets.at(-1);
    const step = limit === 1800 ? 300 : limit / 5;
    let labels = "";
    for (let delay = 0; delay <= limit; delay += step) {
      labels += label(plot.offsets.indexOf(delay), number(delay));
    }
    return labels;
  }
  if (view === "routed") {
    return checkpoints.map((point, i) => label(i, point[1])).join("");
  }
  const spacing = x(1) - x(0);
  const last = plot.levels?.at(-1) ?? plot.end;
  const step = Math.max(1, Math.ceil(36 / spacing), Math.ceil(last / 8));
  let markup = "";
  if (view === "dot") {
    const pins = plot.checkpoints.map((point, i) => point.label.startsWith("D") ? i : null).filter(Boolean);
    for (const i of pins) {
      const d = plot.checkpoints[i].label;
      const q = plot.checkpoints[i + 1].label;
      markup += spacing < 20 ? label(i + .5, d + "→" + q) : label(i, d) + label(i + 1, q);
    }
    for (const [i, point] of plot.checkpoints.entries()) {
      const clear = pins.every(pin => Math.abs(x(i) - x(pin + .5)) >= 34);
      if (clear && Number(point.label) % step === 0) markup += label(i, point.label);
    }
    return markup;
  }
  const cuts = plot.levels?.filter((depth, i) => depth === plot.levels[i - 1]) ?? [];
  for (const depth of cuts) markup += label(plot.levels.indexOf(depth), depth);
  for (let depth = 0; depth < last; depth += step) {
    const i = plot.levels ? plot.levels.indexOf(depth) : depth;
    if (cuts.every(cut => Math.abs(cut - depth) * spacing >= 23) && x(plot.end) - x(i) >= 29) {
      markup += label(i, depth);
    }
  }
  return markup + label(plot.end, last);
}

function draw() {
  if (view === "words") return drawWords();
  for (const svg of document.querySelectorAll("svg")) {
    const spread = svg.id === "widths";
    const w = svg.clientWidth;
    const h = svg.clientHeight;
    const bands = plot.series.flatMap(item => item.points.slice(0, plot.end + 1))
      .filter(Boolean).map(point => point[plot.frame]);
    const values = bands.map(b => spread ? b.width : view === "fork" ? b.lo : b.hi);
    if (view === "fork" && spread) values.push(...plot.limits);
    const low = view === "fork" ? Math.min(...values) : spread ? 0 : Math.min(0, ...bands.map(b => b.lo));
    const shifts = spread && plot.paired
      ? plot.series.flatMap(item => item.points.filter(Boolean).map(point => point.shift)) : [];
    const high = Math.max(0, ...shifts, ...values);
    const yTicks = ticks(low, high, 5);
    // Keep a small negative launch offset visible without rounding the axis down by a full tick.
    const floor = view === "fork" ? yTicks[0] : Math.max(yTicks[0], low * 1.2);
    const left = 16 + Math.max(...yTicks.map(t => number(t).length)) * 7.5;
    const right = w - 16;
    const top = 16;
    const bottom = h - 50;
    const depth = n => plot.offsets?.[n] ?? plot.levels?.[n] ?? n;
    const x = n => left + (right - left) * depth(n) / depth(plot.end);
    const y = n => bottom - (bottom - top) * (n - floor) / (yTicks.at(-1) - floor);
    svg.layout = {x, y, top, bottom, spread};
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    let markup = "";
    for (const tick of yTicks) {
      if (tick < floor) continue;
      markup += `<line class="${tick === 0 && low < 0 ? "zero" : "grid"}" x1="${left}" x2="${right}" y1="${y(tick)}" y2="${y(tick)}"/>`;
      markup += `<text x="${left - 8}" y="${y(tick) + 4}" text-anchor="end">${number(tick)}</text>`;
    }
    markup += `<path class="axis" fill="none" d="M${left} ${top}V${bottom}H${right}"/>`;
    markup += axisLabels(x, bottom);
    const axis = view === "fork" ? plot.axis : view === "dot" ? "Logic depth and register pins"
      : view === "routed" ? "Gate level or register pin" : plot.paired || view === "pulse" ? "Logic level" : "Stage (gates traversed)";
    markup += `<text x="${(left + right) / 2}" y="${h - 6}" text-anchor="middle">${axis}</text>`;
    for (const item of plot.series) markup += drawSeries(item, x, y, spread);
    if (view === "fork" && spread) {
      const limits = plot.limits.map((value, i) => `${x(i)},${y(value)}`);
      markup += `<polyline class="edge sparse paired" points="${limits.join(" ")}"/>`;
    }
    svg.innerHTML = markup + '<g class="markers"></g>';
  }
}

function openView() {
  const tab = Array.from(tabs).find(button => button.dataset.view === location.hash.slice(1)) || tabs[0];
  view = tab.dataset.view;
  for (const button of tabs) button.setAttribute("aria-pressed", button === tab);
  controls();
  render();
}

for (const button of tabs) {
  button.addEventListener("click", () => { location.hash = button.dataset.view; });
}
window.addEventListener("hashchange", openView);
el("position").addEventListener("input", event => move(Number(event.target.value)));
el("launch").innerHTML = data.pulse.answers.map((_, i) => `<option value="${i}">${i}</option>`).join("");
el("launch").addEventListener("change", showXor);
el("bit").innerHTML = Array.from({length: 10}, (_, i) => `<option value="${i}">sum[${i}]</option>`).join("");
el("bit").addEventListener("change", showBits);
for (const svg of document.querySelectorAll("svg")) {
  const scrub = event => {
    if (view === "words") return;
    const {x, y, spread} = svg.layout;
    const offset = event.clientX - svg.getBoundingClientRect().left;
    const depth = Math.round((offset - x(0)) / (x(1) - x(0)));
    let index = plot.levels ? plot.levels.indexOf(depth) : depth;
    if (plot.offsets) {
      index = plot.offsets.reduce((closest, _, i) => Math.abs(x(i) - offset) < Math.abs(x(closest) - offset) ? i : closest, 0);
    }
    if (index < 0) index = depth < 0 ? 0 : plot.end;
    if (plot.levels && plot.levels[index + 1] === depth) {
      const target = event.clientY - svg.getBoundingClientRect().top;
      const distance = i => Math.min(...plot.series.map(item => {
        const band = item.points[i]?.[plot.frame];
        if (!band) return Infinity;
        const center = spread ? band.width : (band.lo + band.hi) / 2;
        return Math.abs(y(center) - target);
      }));
      if (distance(index + 1) < distance(index)) index++;
    }
    if (index !== settings[view].at) move(index);
  };
  svg.addEventListener("pointerdown", scrub);
  svg.addEventListener("pointermove", scrub);
}
openView();
new ResizeObserver(() => {
  if (el("content").hidden) return;
  draw();
  if (view !== "words") move(settings[view].at);
}).observe(el("plots"));
