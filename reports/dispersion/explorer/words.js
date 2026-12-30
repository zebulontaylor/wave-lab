const wordLabels = {
  csax_latchleanfix: "Latches, 15 delays", csax_fallpad: "Falling flops", compact_mix2: "Compact wave",
  csax_latchpad: "Latches, 97 delays", cut: "Registered cut", csa5: "CSA5",
  csax_group_mux_mix: "Grouped mux", csax_low: "Flops on 0–3", csax_low3: "Flops on 0–2"
};
const presets = {
  fallpad: ["Latches vs falling flops", "csax_latchleanfix", "csax_fallpad", 129],
  compact: ["Latches vs compact wave", "csax_latchleanfix", "compact_mix2", 129],
  latches: ["15 vs 97 delay cells", "csax_latchleanfix", "csax_latchpad", 129],
  pulses: ["Glitches on launch 4,047", "csax_latchpad", "csax_fallpad", 4047]
};
const wordCache = new Map();

function wordColor(id, other) {
  const colors = {csax_latchleanfix: "surf", csax_latchpad: "register",
                  compact_mix2: "sparse", csax_fallpad: "wave"};
  if (colors[id]) return colors[id];
  if (colors[other]) return colors[other] === "wave" ? "register" : "wave";
  return id < other ? "wave" : "register";
}

function wordControls(state) {
  const options = Object.entries(wordLabels);
  const examples = Object.entries(presets).map(([key, preset]) => [key, preset[0]]);
  el("settings").innerHTML = select("preset", "Preset", [...examples, ["custom", "Custom"]])
    + select("left", "Left", options) + select("right", "Right", options)
    + `<label>Launch<input id="word" type="number" min="1" max="${data.words.sums.length - 1}" step="1"></label>`;
  for (const key of ["left", "right", "preset"]) {
    const input = el(key);
    input.value = state[key];
    input.addEventListener("change", () => {
      if (key === "preset") {
        const preset = presets[input.value];
        if (!preset) return;
        [state.left, state.right, state.at] = preset.slice(1);
        state.preset = input.value;
      } else {
        const other = key === "left" ? "right" : "left";
        if (input.value === state[other]) state[other] = state[key];
        state[key] = input.value;
        state.preset = "custom";
      }
      el("left").value = state.left;
      el("right").value = state.right;
      el("preset").value = state.preset;
      render();
    });
  }
  el("word").value = state.at;
  el("word").addEventListener("change", () => {
    const launch = el("word").valueAsNumber;
    move(Number.isFinite(launch) ? Math.round(launch) : state.at);
  });
}

function transitions(bytes, offset) {
  const groups = [];
  for (let bit = 0; bit < 10; bit++) {
    const count = bytes[offset++];
    const times = [];
    for (let i = 0; i < count; i++) {
      times.push(bytes[offset] + 256 * bytes[offset + 1] + 65536 * bytes[offset + 2]);
      offset += 3;
    }
    groups.push(times);
  }
  return groups;
}

function wordStats(groups) {
  const changes = groups.filter(times => times.length % 2).map(times => times.at(-1));
  const all = groups.flat();
  const span = values => values.length ? Math.max(...values) - Math.min(...values) : null;
  return {groups, changes, all, spread: span(changes), extent: span(all)};
}

async function decodeWords(id) {
  const compressed = Uint8Array.from(atob(data.words.designs[id]), c => c.charCodeAt(0));
  const stream = new Blob([compressed]).stream().pipeThrough(new DecompressionStream("gzip"));
  const bytes = new Uint8Array(await new Response(stream).arrayBuffer());
  const starts = new Uint32Array(data.words.sums.length);
  const widths = [];
  let cursor = 0;
  for (let i = 1; i < starts.length; i++) {
    starts[i] = cursor;
    const groups = transitions(bytes, cursor);
    const result = wordStats(groups);
    cursor += 10 + 3 * result.all.length;
    if (result.changes.length >= 2) widths.push(result.spread);
  }
  if (cursor !== bytes.length) throw new Error("Invalid transition archive");
  widths.sort((a, b) => a - b);
  return {bytes, starts, widths};
}

async function wordPlot({left, right}) {
  const series = await Promise.all([left, right].map(async (id, i) => {
    if (!wordCache.has(id)) wordCache.set(id, decodeWords(id));
    const run = await wordCache.get(id);
    return {id, run, name: wordLabels[id], color: wordColor(id, i ? left : right)};
  }));
  return {
    series, end: data.words.sums.length - 1, context: "", note: "",
    caption: [
      "Filled dots mark final transitions on changed bits. Open dots show other edges.",
      "The curves rank spreads on words with two or more changes. Dots mark the selected word."
    ],
    details: [
      "Each interval runs between consecutive local captures. Times start at the source launch edge. The readout uses the final D edge only when the captured bit changes. The all-edge span also counts earlier edges and pulses on unchanged pins.",
      "The curves use all 9,719 words with at least two changed bits. A single changed bit has zero spread. A word with no changed bits has no spread sample.",
      "The matched/traces.json.gz archive records the receiver edges. Both latch layouts use four rising flops and six high-transparent latches. The delay counts refer to added delay cells."
    ]
  };
}

function showWord(launch) {
  const state = settings.words;
  state.at = Math.max(1, Math.min(plot.end, launch));
  if (presets[state.preset]?.[3] !== state.at) {
    state.preset = "custom";
    el("preset").value = "custom";
  }
  el("word").value = state.at;
  el("position").value = state.at;
  const current = `Launch ${number(state.at)} of ${number(plot.end)}`;
  el("position").setAttribute("aria-valuetext", current);
  el("current").textContent = current;
  const before = data.words.sums[state.at - 1];
  const after = data.words.sums[state.at];
  const bits = Array.from({length: 10}, (_, i) => i);
  const changed = bits.filter(bit => (before ^ after) >> bit & 1);
  el("context").textContent = `TT at ${number(data.words.period)} ps. Sum ${before} → ${after}. `
    + (changed.length ? `Changed bits ${changed.join(", ")}.` : "All bits hold.");
  for (const item of plot.series) {
    const {bytes, starts} = item.run;
    item.word = wordStats(transitions(bytes, starts[state.at]));
  }
  const time = fs => fs === null ? "—" : (fs / 1000).toLocaleString("en-US", {
    minimumFractionDigits: 3, maximumFractionDigits: 3
  });
  el("readout").innerHTML = plot.series.map(({name, color, word}) => {
    const {changes, all, spread, extent} = word;
    const range = changes.length ? `${time(Math.min(...changes))} to ${time(Math.max(...changes))}` : "—";
    return `<tr><th scope="row" class="${color}">${name}</th><td>${range}</td>
      <td>${time(spread)}</td><td>${time(extent)}</td><td>${all.length - changes.length}</td></tr>`;
  }).join("");
  el("event-columns").innerHTML = ["Bit", "Value", ...plot.series.map(item => `${item.name} (ps)`)]
    .map(label => `<th scope="col">${label}</th>`).join("");
  el("event-readout").innerHTML = bits.map(bit => {
    const previous = before >> bit & 1;
    const next = after >> bit & 1;
    const cells = plot.series.map(({word}) => {
      const edges = word.groups[bit];
      const events = edges.map((fs, i) => {
        const arrow = previous ^ (i % 2) ? "↓" : "↑";
        const final = previous !== next && i === edges.length - 1;
        return `<span class="${final ? "final" : ""}">${arrow} ${time(fs)}</span>`;
      });
      return `<td>${events.join(" ") || "—"}</td>`;
    });
    return `<tr><th scope="row">${bit}</th><td>${previous} → ${next}</td>${cells.join("")}</tr>`;
  }).join("");
  const pulses = plot.series.flatMap(({name, word}) => {
    const held = bits.filter(bit => !changed.includes(bit) && word.groups[bit].length);
    return held.length ? [`Pulses on unchanged ${held.length === 1 ? "bit" : "bits"} ${held.join(", ")} (${name}).`] : [];
  });
  if (changed.length < 2) pulses.push("The selected launch falls outside the distribution.");
  el("note").textContent = pulses.join(" ");
  drawWords();
}

function drawWords() {
  const bands = el("bands");
  const widths = el("widths");
  const w = bands.clientWidth;
  const h = bands.clientHeight;
  const top = 16, bottom = h - 49;
  const xText = (x, label) => `<text x="${x}" y="${bottom + 18}" text-anchor="middle">${label}</text>`;
  const yText = (x, y, label) => `<text x="${x}" y="${y + 4}" text-anchor="end">${label}</text>`;
  const axis = (left, right, label) => `<path class="axis" fill="none" d="M${left} ${top}V${bottom}H${right}"/>
    <text x="${(left + right) / 2}" y="${h - 6}" text-anchor="middle">${label}</text>`;
  const grid = (left, right, y) => `<line class="grid" x1="${left}" x2="${right}" y1="${y}" y2="${y}"/>`;
  const right = w - 21;
  const values = plot.series.flatMap(item => item.word.all).map(fs => fs / 1000);
  const lo = values.length ? Math.min(...values) : 4000;
  const hi = values.length ? Math.max(...values) : 7000;
  const xs = ticks(lo === hi ? lo - 50 : lo, lo === hi ? hi + 50 : hi, 4);
  const start = xs[0];
  const end = xs.at(-1);
  const left = 31;
  const x = ps => left + (right - left) * (ps - start) / (end - start);
  const row = bit => bottom - (bit + .5) * (bottom - top) / 10;
  let marks = axis(left, right, "Time after launch (ps)");
  for (let bit = 0; bit < 10; bit++) {
    marks += yText(left - 9, row(bit), bit) + grid(left, right, row(bit));
  }
  for (const value of xs) marks += xText(x(value), number(value));
  for (const [i, {name, color, word}] of plot.series.entries()) {
    for (const [bit, events] of word.groups.entries()) {
      const y = row(bit) + (i ? 5 : -5);
      for (const [j, fs] of events.entries()) {
        const final = events.length % 2 && j === events.length - 1;
        const title = `${name}, bit ${bit}, ${number(fs / 1000, 3)} ps`;
        marks += `<circle class="word-edge ${color} ${final ? "final" : ""}" cx="${x(fs / 1000)}" cy="${y}" r="3.7"><title>${title}</title></circle>`;
      }
    }
  }
  bands.setAttribute("viewBox", `0 0 ${w} ${h}`);
  bands.innerHTML = marks;
  const maximum = Math.max(...plot.series.map(item => item.run.widths.at(-1))) / 1000;
  const ys = ticks(0, maximum, 5);
  const lowX = 53;
  const rankX = p => lowX + (right - lowX) * p;
  const spreadY = fs => bottom - (bottom - top) * fs / (ys.at(-1) * 1000);
  let curves = axis(lowX, right, "Percentile");
  for (const ps of ys) {
    curves += grid(lowX, right, spreadY(ps * 1000)) + yText(lowX - 8, spreadY(ps * 1000), number(ps));
  }
  for (const p of [0, .25, .5, .75, 1]) curves += xText(rankX(p), 100 * p);
  for (const {run, color, word} of plot.series) {
    const widths = run.widths;
    const last = widths.length - 1;
    const points = [];
    for (let i = 0; i <= 200; i++) {
      const rank = i * last / 200;
      const a = Math.floor(rank), b = Math.ceil(rank);
      const fs = widths[a] + (widths[b] - widths[a]) * (rank - a);
      points.push(`${rankX(i / 200)},${spreadY(fs)}`);
    }
    curves += `<polyline class="edge ${color}" points="${points.join(" ")}"/>`;
    if (word.changes.length >= 2) {
      const first = widths.indexOf(word.spread);
      const lastTie = widths.lastIndexOf(word.spread);
      const p = (first + lastTie) / (2 * last);
      curves += `<circle class="marker ${color}" cx="${rankX(p)}" cy="${spreadY(word.spread)}" r="5"/>`;
    }
  }
  widths.setAttribute("viewBox", `0 0 ${w} ${h}`);
  widths.innerHTML = curves;
}
