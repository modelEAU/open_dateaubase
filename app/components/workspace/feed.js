// One feed per stream, and one for the notes. Streamlit resends a feed only when its bytes
// change, so a click elsewhere on the page never resends readings.

// Median of the five steps before (side -1) or after (side 1) step i.
const nearbyStep = (steps, i, side) => {
  const near = [];
  for (let k = 1; k <= 5; k++) {
    const step = steps[i + side * k];
    if (step !== undefined) near.push(step);
  }
  near.sort((x, y) => x - y);
  return near.length ? near[near.length >> 1] : 0;
};

class Series {
  constructor(header, t, v, q) {
    Object.assign(this, header, { t, v, q });
    const n = t.length;
    // An outage is a step more than 4x the usual interval on BOTH sides, so a change of
    // logging rate is not an outage. brk[i] = 1 when an outage ends at reading i.
    const steps = new Float64Array(Math.max(0, n - 1));
    for (let i = 1; i < n; i++) steps[i - 1] = t[i] - t[i - 1];
    this.brk = new Uint8Array(n + 1);
    let same = 0;
    for (let i = 0; i < steps.length; i++) {
      same = i && steps[i] === steps[i - 1] ? same + 1 : 0;
      if (same >= 3 || steps.length < 3) continue;
      const usual = Math.max(nearbyStep(steps, i, -1), nearbyStep(steps, i, 1));
      if (usual > 0 && steps[i] > 4 * usual) this.brk[i + 1] = 1;
    }
    // X/Y are what uPlot draws, with a null inside each outage. A line cannot show a lone
    // reading (iso) or the exact end of a stretch (edge), so those are listed for marks().
    this.X = [];
    this.Y = [];
    this.iso = [];
    this.edge = [];
    const ok = (i) => i >= 0 && i < n && v[i] === v[i];
    for (let i = 0; i < n; i++) {
      if (this.brk[i]) {
        this.X.push((t[i - 1] + t[i]) / 2);
        this.Y.push(null);
      }
      this.X.push(t[i]);
      this.Y.push(ok(i) ? v[i] : null);
      if (!ok(i)) continue;
      const left = !this.brk[i] && ok(i - 1);
      const right = !this.brk[i + 1] && ok(i + 1);
      if (!left && !right) this.iso.push(i);
      else if (!left || !right) this.edge.push(i);
    }
    // Runs of readings under one quality code that needs a look (0 unflagged, 1 accepted).
    this.runs = [];
    let run = null;
    for (let i = 0; i < n; i++) {
      if (q[i] <= 1) run = null;
      else {
        if (run?.q !== q[i]) this.runs.push((run = { q: q[i], a: t[i], b: t[i] }));
        run.b = t[i];
      }
    }
  }
}

const headerOf = (bytes) => {
  const length = new DataView(bytes.buffer, bytes.byteOffset).getUint32(0, true);
  return [new TextDecoder().decode(bytes.subarray(4, 4 + length)), 4 + length];
};

async function decode(bytes) {
  const [text, at] = headerOf(bytes);
  const header = JSON.parse(text);
  const n = header.n ?? 0;
  if (!n) return new Series(header, new Float64Array(0), new Float32Array(0), new Uint16Array(0));
  const packed = new Blob([bytes.subarray(at)]).stream();
  const raw = await new Response(
    packed.pipeThrough(new DecompressionStream("deflate")),
  ).arrayBuffer();
  const t = new Float64Array(raw.slice(0, 8 * n));
  for (let i = 1; i < n; i++) t[i] += t[i - 1];
  return new Series(
    header,
    t,
    new Float32Array(raw.slice(8 * n, 12 * n)),
    new Uint16Array(raw.slice(12 * n, 14 * n)),
  );
}

function feed(component) {
  const S = store();
  const bytes = component.data;
  if (!bytes?.byteLength) return;
  const el = component.parentElement;
  const [text] = headerOf(bytes); // names the stream and the version of its readings
  if (el.__version !== text) {
    el.__version = text;
    const header = JSON.parse(text);
    if (header.notes) {
      S.notes = header.notes;
      S.ws?.refresh();
    } else
      decode(bytes).then((series) => {
        if (el.__version !== text) return;
        el.__key = series.key;
        S.series.set(series.key, series);
        S.ws?.refresh();
      });
  }
  return () =>
    setTimeout(() => {
      if (el.isConnected || el.__version !== text || !el.__key) return;
      S.series.delete(el.__key);
      S.ws?.refresh();
    }, 0);
}
export default feed;
