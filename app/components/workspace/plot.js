// How readings become ink. tests/e2e/test_explore_drawing.py checks these functions on real
// pixels: every reading in view is drawn, no outage is bridged, no normal step is broken.

const INK = "#111";
const MUTED = "#555";
const HAIR = "rgba(17,17,17,.09)";
const FONT = "12px Inter,system-ui,sans-serif";
const FONT_BOLD = "500 " + FONT;

// Shared x for one plot. Duplicate timestamps in one series keep separate rows, so no
// reading is lost.
function merge(series) {
  if (series.length === 1) return [series[0].X, series[0].Y];
  const at = series.map(() => 0);
  const X = [];
  const Y = series.map(() => []);
  for (;;) {
    let next = Infinity;
    for (let k = 0; k < series.length; k++)
      if (at[k] < series[k].X.length) next = Math.min(next, series[k].X[at[k]]);
    if (next === Infinity) return [X, ...Y];
    X.push(next);
    for (let k = 0; k < series.length; k++) {
      const here = at[k] < series[k].X.length && series[k].X[at[k]] === next;
      Y[k].push(here ? series[k].Y[at[k]++] : undefined);
    }
  }
}

// Room above and below the readings; starts at zero when zero is close.
function yRange(lo, hi) {
  if (lo == null || hi == null) return [0, 1];
  if (hi === lo || hi - lo < 1e-12 * Math.max(1, Math.abs(hi))) {
    const e = Math.abs(hi) * 0.1 || 1;
    return [lo - e, hi + e];
  }
  const span = hi - lo;
  const pad = span * 0.08;
  return [lo >= 0 && lo < span * 0.35 ? 0 : lo - pad, hi + pad];
}

// uPlot draws the lines; this adds what a line cannot show: lone readings, the ends beside
// an outage, and lab results as diamonds.
function marks(u, series) {
  const g = u.ctx;
  const k = devicePixelRatio || 1;
  const { left, top, width, height } = u.bbox;
  const { min, max } = u.scales.x;
  g.save();
  g.beginPath();
  g.rect(left - 4 * k, top - 6 * k, width + 8 * k, height + 10 * k);
  g.clip();
  for (const s of series) {
    const scale = s.scale ?? "y";
    const X = (i) => u.valToPos(s.t[i], "x", true);
    const Y = (i) => u.valToPos(s.v[i], scale, true);
    g.strokeStyle = g.fillStyle = s.color;
    if (s.kind === "lab") {
      const r = 5 * k;
      g.lineWidth = 1.6 * k;
      for (let i = lower(s.t, min); i < s.t.length && s.t[i] <= max; i++) {
        if (s.v[i] !== s.v[i]) continue;
        diamond(g, X(i), Y(i), r);
        g.fillStyle = "#fff";
        g.fill();
        g.stroke();
      }
      continue;
    }
    const seen = new Set(); // one mark per pixel is enough
    const dots = (list, r) => {
      let q = 0;
      for (let hi = list.length; q < hi; ) {
        const m = (q + hi) >> 1;
        s.t[list[m]] < min ? (q = m + 1) : (hi = m);
      }
      for (; q < list.length && s.t[list[q]] <= max; q++) {
        const x = Math.round(X(list[q]));
        const y = Math.round(Y(list[q]));
        const pixel = x * 65536 + y;
        if (seen.has(pixel)) continue;
        seen.add(pixel);
        g.fillRect(x - r, y - r, 2 * r, 2 * r);
      }
    };
    dots(s.iso, 1.5 * k);
    dots(s.edge, 0.75 * k);
  }
  g.restore();
}

function diamond(g, x, y, r) {
  g.beginPath();
  g.moveTo(x, y - r);
  g.lineTo(x + r, y);
  g.lineTo(x, y + r);
  g.lineTo(x - r, y);
  g.closePath();
}

// uPlot hides gaps with a clip mask that also hides readings beside narrow gaps. Drawing
// each unbroken stretch on its own needs no mask.
let linear;
function stretches(u, seriesIndex, i0, i1) {
  linear ??= uPlot.paths.linear();
  const y = u.data[seriesIndex];
  const stroke = new Path2D();
  let first = -1;
  let last = -1;
  const put = () => {
    if (first >= 0 && last > first) {
      const path = linear(u, seriesIndex, first, last);
      if (path?.stroke) stroke.addPath(path.stroke);
    }
    first = -1;
  };
  for (let i = i0; i <= i1; i++) {
    if (y[i] === null) put();
    else if (y[i] !== undefined) {
      if (first < 0) first = i;
      last = i;
    }
  }
  put();
  return { stroke, fill: null, clip: null, band: null, gaps: null, flags: 1 };
}

const lineOpts = (s) => ({
  scale: s.scale ?? "y",
  stroke: s.color,
  width: 1.25,
  dash: s.dash ? [5, 3] : undefined,
  spanGaps: false,
  ...(s.kind === "lab"
    ? { paths: () => null, points: { show: false } }
    : { paths: stretches, points: { size: 4, fill: s.color, width: 0 } }),
});

const tickLabel = (v) =>
  v == null
    ? ""
    : Math.abs(v) >= 1000
      ? (+v.toPrecision(6)).toLocaleString("en-US")
      : String(+v.toPrecision(6));

// A plot has one y axis per unit. The first is uPlot's own, on the left. The others are
// printed inside the right edge, so the plots above and below keep the same time axis.
const UNIT_COLUMN = 54;
function unitAxes(u, series) {
  const units = [...new Map(series.map((s) => [s.scale, s])).values()];
  if (units.length < 2) return;
  const g = u.ctx;
  const k = devicePixelRatio || 1;
  const { left, top, width, height } = u.bbox;
  g.save();
  g.font = FONT.replace("12px", 12 * k + "px");
  g.textBaseline = "middle";
  const print = (text, x, y, align) => {
    const w = g.measureText(text).width;
    g.textAlign = align;
    g.fillStyle = "rgba(255,255,255,.85)";
    g.fillRect(align === "right" ? x - w - 2 * k : x - 2 * k, y - 7 * k, w + 4 * k, 14 * k);
    g.fillStyle = MUTED;
    g.fillText(text, x, y);
    return w;
  };
  units.forEach((s, i) => {
    const x = i ? left + width - ((i - 1) * UNIT_COLUMN + 6) * k : left + 6 * k;
    const w = print(s.unit || "no unit", x, top + 9 * k, i ? "right" : "left");
    g.fillStyle = s.color;
    g.fillRect(i ? x - w : x, top + 17 * k, w, 2 * k);
    if (!i) return;
    const { min, max } = u.scales[s.scale];
    if (min == null || !(max > min)) return;
    const raw = (max - min) / Math.max(2, height / k / 40);
    const power = 10 ** Math.floor(Math.log10(raw));
    const step = [1, 2, 5, 10].find((m) => m * power >= raw) * power;
    for (let v = Math.ceil(min / step) * step; v < max; v += step) {
      const y = u.valToPos(v, s.scale, true);
      if (y < top + 28 * k || y > top + height - 6 * k) continue;
      print(tickLabel(v), x - 6 * k, y, "right");
      g.fillStyle = s.color;
      g.fillRect(x - 3 * k, y - 0.5 * k, 5 * k, k);
    }
  });
  g.restore();
}
