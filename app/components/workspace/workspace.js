// The graph as a work surface: pan, zoom, crosshair, selection and notes, all client-side.
// Python sends what to draw and receives only decisions: a selection while the Record panel
// is open, the note that was opened, and "annotate".
//
// Two canvases sandwich uPlot's: `base` holds frame, note lane, flags and labels and is
// redrawn when the view moves; `over` holds crosshair, readouts and selection and is
// redrawn on every pointer move.

const LINE = "rgba(17,17,17,.22)";
const ACCENT = "#3617C7";
const ACCENT_INK = "#2A10A5";
const FLAG = "#C2410C";
const FLAG_INK = "#9A3412";
const NOTE = "#555555";

const LEFT = 52; // y axis
const RIGHT = 14;
const AXIS = 22; // time axis
const MINI = 34; // overview strip
const STATUS = 20;
const LANE = 20; // one row of notes
const LANES = 3;
const HEAD = 26; // readouts above each plot
const FOOT = 8; // flag hatching below each plot
const TOOLS = 168; // width kept free for the toolbar
const MIN_VIEW = 300; // seconds

const MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ");
const clock = (t) => two(dateOf(t).getHours()) + ":" + two(dateOf(t).getMinutes());
const dayName = (t) => MONTHS[dateOf(t).getMonth()] + " " + dateOf(t).getDate();
const moment = (t) => dayName(t) + ", " + clock(t);
const zone = (t) =>
  new Intl.DateTimeFormat("en-CA", { timeZoneName: "short" })
    .formatToParts(dateOf(t))
    .find((p) => p.type === "timeZoneName").value;
const duration = (s) => {
  const m = Math.round(s / 60);
  if (m < 60) return m + " min";
  const h = Math.floor(m / 60);
  if (h < 48) return h + " h" + (m % 60 ? " " + (m % 60) + " min" : "");
  return (s / DAY).toFixed(s % DAY ? 1 : 0) + " d";
};
const number = (v) => {
  const a = Math.abs(v);
  if (a === 0) return "0";
  if (a >= 1000) return Math.round(v).toLocaleString("en-US");
  return a < 0.001 ? v.toExponential(1) : String(+v.toPrecision(3));
};
const count = (n) => n.toLocaleString("en-US");
const cut = (g, text, room) => {
  if (g.measureText(text).width <= room) return text;
  while (text.length > 1 && g.measureText(text + "…").width > room) text = text.slice(0, -1);
  return text.trim() + "…";
};
const between = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
const button = (root, name) => root.querySelector(`[data-t=${name}]`);

class Workspace {
  constructor(root) {
    const q = (s) => root.querySelector(s);
    this.root = root;
    this.el = q(".ws");
    this.host = q(".plots");
    this.chip = q(".chip");
    this.tip = q(".tip");
    this.card = q(".card");
    this.live = q(".sr");
    this.tools = q(".tools");
    this.canvases = [q(".base"), q(".over")];
    this.ctx = this.canvases.map((c) => c.getContext("2d"));
    this.tool = "select";
    this.sel = null;
    this.cursor = null;
    this.panes = [];
    this.all = [];
    this.notes = [];
    this.rows = 1;
    this.bindPointer();
    this.bindKeys();
    this.bindButtons();
    this.observer = new ResizeObserver(() => this.size());
    this.observer.observe(this.el);
  }

  destroy() {
    this.observer.disconnect();
    for (const p of this.panes) p.u?.destroy();
    this.mini?.destroy();
  }

  // ---------------------------------------------------------------- data in

  // Runs on every Streamlit rerun. The view is only reset when Python moved the window.
  update(component) {
    const d = component.data;
    this.c = component;
    this.d = d;
    if (d.sel_rev !== this.selRev) {
      this.selRev = d.sel_rev;
      this.sel = d.sel ? { ...d.sel } : null;
      this.sent = JSON.stringify(this.payload());
      if (!this.sel && this.returnFocus) {
        this.returnFocus = false;
        this.el.focus({ preventScroll: true });
      }
    }
    if (d.window_rev !== this.windowRev) {
      this.windowRev = d.window_rev;
      this.view = null;
      store().want = null;
    }
    this.active = d.active;
    if (this.cardId !== this.active) this.cardId = null;
    this.refresh();
    if (!this.drag) setTimeout(() => this.sync(), 0);
  }

  // Runs when the list of streams, any stream's readings or the notes change.
  refresh() {
    if (!this.d) return;
    const S = store();
    this.all = this.d.series.map((meta) => {
      const s = S.series.get(meta.key);
      if (s && !s.err) return Object.assign(s, meta, { state: s.t.length ? "ok" : "empty" });
      const none = { t: [], v: [], q: [], X: [], Y: [], runs: [], iso: [], edge: [], unit: "" };
      return { ...none, ...meta, state: s ? "error" : "loading", ver: 0 };
    });
    const live = this.all.filter((s) => s.state === "ok");
    this.setDomain(live);
    this.setNotes(S.notes);
    if (S.want) this.view = this.clamp(...S.want);
    this.setPanes();
    if (!this.all.some((s) => s.key === this.key)) this.key = this.all[0]?.key;
    this.miniSig = null;
    this.size();
    const target = this.d.focus_rev !== this.focusRev && this.notes.find((n) => n.id === this.active);
    if (target) {
      this.focusRev = this.d.focus_rev;
      this.reveal(target);
    }
  }

  // All the readings loaded, plus any note in the loaded window that falls beside them.
  setDomain(live) {
    let a = Infinity;
    let b = -Infinity;
    for (const s of live) {
      a = Math.min(a, s.t[0]);
      b = Math.max(b, s.t.at(-1));
    }
    const [w0, w1] = this.d.window;
    if (live.length) {
      this.last = b;
      for (const n of store().notes)
        for (const t of [n.a, n.b])
          if (t != null && t >= w0 && t <= w1) {
            a = Math.min(a, t);
            b = Math.max(b, t);
          }
    } else {
      [a, b] = this.dom && this.view ? this.dom : [w0, w1];
      this.last = b;
    }
    if (b - a < MIN_VIEW) {
      a -= MIN_VIEW / 2;
      b += MIN_VIEW / 2;
    }
    const near = (x, y) => Math.abs(x - y) < 1;
    const whole =
      !this.view || (near(this.view[0], this.dom[0]) && near(this.view[1], this.dom[1]));
    this.dom = [a, b];
    this.view = whole ? [a, b] : this.clamp(...this.view);
  }

  setNotes(notes) {
    const ids = notes.map((n) => n.id).join();
    if (ids !== this.noteIds) {
      this.noteIds = ids;
      this.rows = 1;
    }
    this.notes = notes
      .map((n) => ({ ...n, b: n.open ? this.dom[1] : (n.b ?? n.a) }))
      .sort((x, y) => x.a - y.a);
  }

  // One uPlot per plot, kept as long as what it draws is unchanged.
  setPanes() {
    const groups = new Map();
    for (const s of this.all) groups.set(s.pane, [...(groups.get(s.pane) ?? []), s]);
    const old = new Map(this.panes.map((p) => [p.sig, p]));
    this.panes = [...groups.entries()]
      .sort((x, y) => x[0] - y[0])
      .map(([, series], i, list) => {
        const units = [...new Set(series.filter((s) => s.state === "ok").map((s) => s.unit))];
        for (const s of series) s.scale = "y" + (Math.max(0, units.indexOf(s.unit)) || "");
        const last = i === list.length - 1;
        const sig =
          series.map((s) => [s.key, s.ver, s.color, s.dash, s.kind, s.state].join()).join("|") +
          (last ? "~last" : "");
        const kept = old.get(sig);
        old.delete(sig);
        return kept ? Object.assign(kept, { series }) : { sig, series, last, u: null };
      });
    for (const p of old.values()) p.u?.destroy();
  }

  // ---------------------------------------------------------------- geometry

  size() {
    const r = this.el.getBoundingClientRect();
    if (!r.width || !this.view) return;
    this.W = r.width;
    this.H = r.height;
    this.k = devicePixelRatio || 1;
    this.width = this.W - LEFT - RIGHT;
    for (const c of this.canvases) {
      const w = Math.round(r.width * this.k);
      const h = Math.round(r.height * this.k);
      if (c.width !== w) c.width = w;
      if (c.height !== h) c.height = h;
      c.style.width = r.width + "px";
      c.style.height = r.height + "px";
    }
    this.draw();
  }

  x(t) {
    return LEFT + ((t - this.view[0]) / (this.view[1] - this.view[0])) * this.width;
  }
  time(x) {
    return this.view[0] + ((x - LEFT) / this.width) * (this.view[1] - this.view[0]);
  }
  miniX(t) {
    return LEFT + ((t - this.dom[0]) / (this.dom[1] - this.dom[0])) * this.width;
  }
  miniTime(x) {
    return this.dom[0] + ((x - LEFT) / this.width) * (this.dom[1] - this.dom[0]);
  }
  inside(x) {
    return between(x, LEFT, this.W - RIGHT);
  }
  get top() {
    return 8 + this.rows * LANE + 4;
  }
  get bottom() {
    return this.H - STATUS - MINI - AXIS;
  }
  // Top and height of plot i.
  box(i) {
    const h = (this.bottom - this.top) / Math.max(1, this.panes.length);
    return [this.top + i * h, h];
  }
  paneAt(y) {
    return Math.max(
      0,
      this.panes.findIndex((_, i) => {
        const [top, h] = this.box(i);
        return y >= top && y < top + h;
      }),
    );
  }
  y(i, s, v) {
    return this.box(i)[0] + HEAD + this.panes[i].u.valToPos(v, s.scale);
  }

  // ---------------------------------------------------------------- view

  clamp(a, b) {
    const length = this.dom[1] - this.dom[0];
    const w = between(b - a, Math.min(MIN_VIEW, length), length);
    a = between(a, this.dom[0], this.dom[1] - w);
    return [a, a + w];
  }
  set(a, b) {
    store().want = null;
    this.view = this.clamp(a, b);
    this.frame ||= requestAnimationFrame(() => {
      this.frame = 0;
      this.draw();
    });
  }
  // Eased move to a period; at once for people who ask for less motion.
  go(a, b) {
    store().want = null;
    cancelAnimationFrame(this.moving);
    const target = this.clamp(a, b);
    const start = [...this.view];
    const t0 = performance.now();
    const ms = matchMedia("(prefers-reduced-motion:reduce)").matches ? 0 : 220;
    const step = () => {
      const u = ms ? Math.min(1, (performance.now() - t0) / ms) : 1;
      const e = 1 - (1 - u) ** 4;
      this.view = start.map((s, i) => s + (target[i] - s) * e);
      this.draw();
      if (u < 1) this.moving = requestAnimationFrame(step);
    };
    step();
  }
  zoom(factor, x) {
    const t = this.time(x);
    const [a, b] = this.view;
    this.set(t - (t - a) * factor, t + (b - t) * factor);
  }
  reveal(n) {
    const [a, b] = this.view;
    if (n.a >= a && n.b <= b) return;
    const w = Math.max(b - a, (n.b - n.a) * 1.6);
    const mid = (n.a + n.b) / 2;
    this.go(mid - w / 2, mid + w / 2);
  }

  // ---------------------------------------------------------------- drawing: base

  draw() {
    if (!this.W || !this.view) return;
    this.packNotes();
    this.drawPlots();
    this.drawMini();
    const g = this.ctx[0];
    g.setTransform(this.k, 0, 0, this.k, 0, 0);
    g.clearRect(0, 0, this.W, this.H);
    g.font = FONT;
    g.textBaseline = "middle";
    g.save();
    g.beginPath();
    g.rect(LEFT, 0, this.width, this.bottom);
    g.clip();
    this.drawActive(g);
    this.panes.forEach((p, i) => this.drawFlags(g, p, i));
    this.drawLane(g);
    g.restore();
    const rule = (y) => {
      g.strokeStyle = LINE;
      g.lineWidth = 1;
      g.beginPath();
      g.moveTo(0, Math.round(y) + 0.5);
      g.lineTo(this.W, Math.round(y) + 0.5);
      g.stroke();
    };
    this.panes.forEach((_, i) => rule(this.box(i)[0]));
    rule(this.bottom);
    g.fillStyle = "#FAFAF9";
    g.fillRect(LEFT, this.bottom + AXIS, this.width, MINI);
    this.drawStates(g);
    this.drawStatus(g);
    this.tools.style.top = (this.W < 600 ? this.bottom - 32 : this.top + 5) + "px";
    this.tools.style.visibility = this.all.length ? "visible" : "hidden";
    store().onview?.(this.view, this.dom, this.last);
    this.drawOver();
  }

  plotOptions(p, height) {
    const scales = { x: { time: true, auto: false, min: this.view[0], max: this.view[1] } };
    for (const s of p.series) scales[s.scale] ??= { range: (u, a, b) => yRange(a, b) };
    const loaded = p.series.some((s) => s.state === "ok");
    const dateTick = (u, t) => {
      if (t == null || u.valToPos(t, "x") > u.bbox.width / this.k - 10) return "";
      const d = dateOf(t);
      if (d.getHours() || d.getMinutes()) return clock(t);
      const newYear = !d.getMonth() && d.getDate() === 1;
      return dayName(t) + (newYear ? ", " + d.getFullYear() : "");
    };
    const axis = { font: FONT, stroke: MUTED, ticks: { show: false } };
    const grid = { stroke: HAIR, width: 1 };
    return {
      width: this.W,
      height,
      padding: [HEAD, RIGHT, 0, 0],
      legend: { show: false },
      cursor: { show: false },
      select: { show: false },
      scales,
      series: [{}, ...p.series.map(lineOpts)],
      hooks: { draw: [(u) => marks(u, p.series), (u) => unitAxes(u, p.series)] },
      axes: [
        {
          ...axis,
          grid,
          size: p.last ? FOOT + AXIS : FOOT,
          gap: FOOT + 4,
          space: 74,
          values: (u, ticks) => ticks.map((t) => (p.last ? dateTick(u, t) : "")),
        },
        {
          ...axis,
          grid,
          size: LEFT,
          gap: 8,
          space: (u, i, a, b, h) => (h < 130 ? 20 : 38),
          values: (u, ticks) => ticks.map((v) => (loaded ? tickLabel(v) : "")),
        },
      ],
    };
  }

  drawPlots() {
    this.panes.forEach((p, i) => {
      const [top, h] = this.box(i);
      const height = h + (p.last ? AXIS : 0);
      if (!p.u) {
        p.el = Object.assign(document.createElement("div"), { className: "plot" });
        this.host.append(p.el);
        p.u = new uPlot(this.plotOptions(p, height), merge(p.series), p.el);
      } else if (p.w !== this.W || p.h !== height) p.u.setSize({ width: this.W, height });
      p.w = this.W;
      p.h = height;
      p.el.style.top = top + "px";
      const { min, max } = p.u.scales.x;
      if (min !== this.view[0] || max !== this.view[1])
        p.u.setScale("x", { min: this.view[0], max: this.view[1] });
    });
    for (const el of [...this.host.children])
      if (el !== this.miniEl && !this.panes.some((p) => p.el === el)) el.remove();
  }

  // The overview strip: the first loaded stream over the whole loaded period.
  drawMini() {
    const ok = this.all.filter((s) => s.state === "ok");
    const s = ok.find((s) => s.kind !== "lab") ?? ok[0];
    const sig = s ? [s.key, s.ver, this.W, ...this.dom].join() : "";
    if (sig !== this.miniSig) {
      this.miniSig = sig;
      this.mini?.destroy();
      this.mini = null;
      if (s) {
        if (!this.miniEl)
          this.miniEl = Object.assign(document.createElement("div"), { className: "plot" });
        this.host.append(this.miniEl);
        const grey = { ...s, color: "#8b8b8b", scale: "y", dash: false };
        const options = {
          width: this.W,
          height: MINI,
          padding: [6, RIGHT, 4, LEFT],
          legend: { show: false },
          cursor: { show: false },
          select: { show: false },
          axes: [{ show: false }, { show: false }],
          scales: {
            x: { time: true, auto: false, min: this.dom[0], max: this.dom[1] },
            y: { range: (u, a, b) => yRange(a, b) },
          },
          series: [{}, { ...lineOpts(grey), width: 1 }],
          hooks: { draw: [(u) => marks(u, [grey])] },
        };
        this.mini = new uPlot(options, merge([s]), this.miniEl);
      }
    }
    if (this.miniEl) this.miniEl.style.top = this.bottom + AXIS + "px";
  }

  drawActive(g) {
    const n = !this.sel && this.notes.find((n) => n.id === this.active);
    if (!n) return;
    const a = this.x(n.a);
    const b = Math.max(this.x(n.b), a + 1);
    const h = this.bottom - this.top;
    g.fillStyle = "rgba(54,23,199,.07)";
    g.fillRect(a, this.top, b - a, h);
    g.fillStyle = ACCENT;
    g.fillRect(a, this.top, 1, h);
    if (b - a > 2) g.fillRect(b - 1, this.top, 1, h);
  }

  // Readings under a quality code that needs a look: hatching at the foot of the plot,
  // with the code's name wherever it fits.
  drawFlags(g, p, i) {
    const [top, h] = this.box(i);
    const y = top + h - FOOT;
    for (const s of p.series) {
      let labelled = -Infinity;
      for (const run of s.runs) {
        if (run.b < this.view[0] || run.a > this.view[1]) continue;
        const a = this.x(run.a);
        const b = Math.max(this.x(run.b), a + 2);
        g.save();
        g.beginPath();
        g.rect(a, y + 2, b - a, 5);
        g.clip();
        g.strokeStyle = FLAG;
        g.lineWidth = 1.2;
        g.beginPath();
        for (let q = Math.max(a, LEFT) - 6; q < Math.min(b, this.W) + 6; q += 4) {
          g.moveTo(q, y + 8);
          g.lineTo(q + 7, y + 1);
        }
        g.stroke();
        g.restore();
        const name = this.codeName(run.q);
        const x = Math.max(a, LEFT) + 2;
        const w = g.measureText(name).width;
        if (Math.min(b, this.W - RIGHT) - x < w || x <= labelled) continue;
        g.fillStyle = "#fff";
        g.fillRect(x - 2, y - 14, w + 4, 14);
        g.fillStyle = FLAG_INK;
        g.textAlign = "left";
        g.fillText(name, x, y - 6);
        labelled = x + w + 8;
      }
    }
  }

  // Notes get up to three rows; what does not fit is counted, never silently overlapped.
  packNotes() {
    const ends = [];
    const px = (this.view[1] - this.view[0]) / this.width; // seconds per pixel
    this.more = [];
    for (const n of this.notes) {
      n.row = -1;
      if (n.b < this.view[0] || n.a > this.view[1]) continue;
      const a = Math.max(n.a, this.view[0] - px * 9);
      const wide = (n.b - a) / px > 110;
      const end = wide ? n.b : n.b + px * (34 + n.kind.length * 6.6);
      let row = ends.findIndex((e) => e <= a);
      if (row < 0 && ends.length < LANES) row = ends.length;
      if (row >= 0) {
        ends[row] = end + px * 8;
        n.row = row;
        continue;
      }
      const x = this.x(a);
      const last = this.more.at(-1);
      if (last && x - last.x < 44) {
        last.n++;
        last.b = Math.max(last.b, n.b);
      } else this.more.push({ x: Math.max(x, LEFT), n: 1, a: n.a, b: n.b });
    }
    this.rows = Math.max(this.rows, ends.length + (this.more.length ? 1 : 0));
  }

  drawLane(g) {
    this.hits = [];
    const shown = this.notes.filter((n) => n.row >= 0);
    for (const n of shown) {
      const on = n.id === this.active;
      const own = /^#[0-9a-f]{6}$/i.test(n.color ?? "") ? n.color : NOTE;
      const a = this.x(n.a);
      const b = this.x(n.b);
      const y = 8 + n.row * LANE;
      const span = b - a > 3;
      if (span) {
        g.fillStyle = on ? "#D8CEFF" : own + "26";
        g.fillRect(a, y, b - a, LANE - 4);
        g.fillStyle = on ? ACCENT : own;
        g.fillRect(a, y, 1.5, LANE - 4);
        if (!n.open) g.fillRect(b - 1.5, y, 1.5, LANE - 4);
      } else {
        g.fillStyle = on ? ACCENT : own;
        diamond(g, a, y + 8, 6);
        g.fill();
      }
      const within = b - a > 110;
      const next = shown.find((m) => m.row === n.row && m.a > n.a);
      const x = within ? Math.max(a, LEFT) + 7 : Math.max(b, LEFT) + (span ? 6 : 10);
      let room = (next ? this.x(next.a) - 10 : this.W - RIGHT) - x;
      if (within) room = Math.min(room, b - x - 6);
      let text = "";
      if (room > 150 && n.title) text = cut(g, `${n.kind}: ${n.title}`, room);
      else if (g.measureText(n.kind).width <= room) text = n.kind;
      g.fillStyle = on ? ACCENT_INK : INK;
      g.textAlign = "left";
      if (text) g.fillText(text, x, y + 8.5);
      const end = Math.max(b, x + (text ? g.measureText(text).width : 0));
      this.hits.push({ note: n, a: a - 7, b: end, y, h: LANE - 2 });
    }
    const y = 8 + (this.rows - 1) * LANE;
    for (const m of this.more) {
      const text = "+" + m.n;
      const w = g.measureText(text).width + 10;
      g.strokeStyle = LINE;
      g.strokeRect(m.x + 0.5, y + 0.5, w, LANE - 5);
      g.fillStyle = INK;
      g.textAlign = "left";
      g.fillText(text, m.x + 5.5, y + 8.5);
      this.hits.push({ more: m, a: m.x, b: m.x + w, y, h: LANE - 2 });
    }
  }

  // An empty plot says why it is empty.
  drawStates(g) {
    this.panes.forEach((p, i) => {
      if (p.series.some((s) => s.state === "ok")) return;
      const [top, h] = this.box(i);
      const failed = p.series.find((s) => s.state === "error");
      const loading = p.series.some((s) => s.state === "loading");
      const text = failed
        ? `${failed.name} couldn't be loaded. Try again from its row in the panel.`
        : loading
          ? "Loading…"
          : "No data in this period";
      g.textAlign = "center";
      g.fillStyle = failed ? FLAG_INK : MUTED;
      g.fillText(text, LEFT + this.width / 2, top + h / 2 + 6);
    });
  }

  drawStatus(g) {
    const [a, b] = this.view;
    const y0 = dateOf(a).getFullYear();
    const y1 = dateOf(b).getFullYear();
    const from = moment(a) + (y0 === y1 ? "" : `, ${y0}`);
    g.fillStyle = MUTED;
    g.textAlign = "left";
    g.fillText(
      `${from} to ${moment(b)}, ${y1} ${zone(b)}, ${duration(b - a)}`,
      LEFT,
      this.H - 10,
    );
    if (this.W <= 700) return;
    let seen = 0;
    let total = 0;
    for (const s of this.all) {
      seen += lower(s.t, b + 1e-3) - lower(s.t, a);
      total += s.t.length;
    }
    g.textAlign = "right";
    g.fillText(`${count(seen)} of ${count(total)} points in view`, this.W - RIGHT, this.H - 10);
  }

  codeName(q) {
    return this.d.codes[q] ?? "Code " + q;
  }

  // ---------------------------------------------------------------- drawing: over

  // The reading nearest to t. Inside an outage there is none, except right beside its ends.
  nearest(s, t) {
    const n = s.t.length;
    if (!n) return -1;
    const i = lower(s.t, t);
    const r = i > 0 && (i === n || t - s.t[i - 1] < s.t[i] - t) ? i - 1 : i;
    if (s.v[r] !== s.v[r]) return -1;
    const beside = (Math.abs(s.t[r] - t) / (this.view[1] - this.view[0])) * this.width < 8;
    return beside || (s.kind !== "lab" && i > 0 && i < n && !s.brk[i]) ? r : -1;
  }

  drawOver() {
    const g = this.ctx[1];
    g.setTransform(this.k, 0, 0, this.k, 0, 0);
    g.clearRect(0, 0, this.W, this.H);
    g.font = FONT;
    g.textBaseline = "middle";
    g.lineWidth = 1;
    this.drawMiniWindow(g);
    this.drawSelection(g);
    const [a, b] = this.view;
    const hovering = this.cursor != null && this.cursor >= a && this.cursor <= b;
    if (hovering) this.drawCrosshair(g, this.cursor);
    this.readings = [];
    this.panes.forEach((p, i) => this.drawReadout(g, p, i, hovering ? this.cursor : null));
    this.placeCard();
  }

  drawMiniWindow(g) {
    const y = this.bottom + AXIS;
    const a = this.miniX(this.view[0]);
    const b = this.miniX(this.view[1]);
    for (const n of this.notes) {
      const x0 = Math.max(LEFT, this.miniX(n.a));
      const x1 = Math.min(this.W - RIGHT, this.miniX(n.b));
      g.fillStyle = n.id === this.active ? ACCENT : NOTE;
      if (x1 >= x0) g.fillRect(x0, y, Math.max(2, x1 - x0), 2);
    }
    g.fillStyle = "rgba(255,255,255,.72)";
    g.fillRect(LEFT, y, a - LEFT, MINI);
    g.fillRect(b, y, this.W - RIGHT - b, MINI);
    g.strokeStyle = INK;
    g.strokeRect(a + 0.5, y + 0.5, Math.max(3, b - a - 1), MINI - 1);
  }

  drawSelection(g) {
    this.chip.style.display = "none";
    const sel = this.sel;
    if (!sel) return;
    const a = Math.max(LEFT, this.x(sel.a));
    const b = Math.min(this.W - RIGHT, this.x(sel.b));
    const s = this.all.find((s) => s.key === sel.key);
    if (sel.point) {
      const visible = s?.state === "ok" && this.x(sel.a) >= LEFT && a <= this.W - RIGHT;
      if (!visible) return;
      const i = this.panes.findIndex((p) => p.series.includes(s));
      g.strokeStyle = ACCENT;
      g.lineWidth = 2;
      g.beginPath();
      g.arc(a, this.y(i, s, s.v[sel.i]), 7, 0, 7);
      g.stroke();
      g.lineWidth = 1;
    } else if (b > a) {
      const h = this.bottom - this.top;
      g.fillStyle = "rgba(54,23,199,.10)";
      g.fillRect(a, this.top, b - a, h);
      g.fillStyle = ACCENT;
      g.fillRect(a - 1, this.top, 2, h);
      g.fillRect(b - 1, this.top, 2, h);
    }
    if (b < a || this.drag) return;
    const label = this.chip.firstElementChild;
    const annotate = button(this.root, "annotate");
    label.textContent = sel.point
      ? `${number(s.v[sel.i])} ${s.unit} at ${moment(sel.a)}`
      : duration(sel.b - sel.a);
    annotate.textContent = `Annotate ${s ? s.name : ""}`;
    annotate.title = s ? `${s.name}, ${s.loc}` : "";
    annotate.style.display = this.d.record ? "none" : "";
    button(this.root, "zoom-to").style.display = sel.point ? "none" : "";
    this.chip.style.display = "flex";
    const w = this.chip.offsetWidth;
    this.chip.style.left = between((a + b) / 2 - w / 2, LEFT, this.W - RIGHT - w) + "px";
    this.chip.style.top = (this.W < 600 ? this.top + 30 : this.bottom - 36) + "px";
  }

  drawCrosshair(g, t) {
    const x = Math.round(this.x(t)) + 0.5;
    g.strokeStyle = "rgba(17,17,17,.55)";
    g.beginPath();
    g.moveTo(x, this.top);
    g.lineTo(x, this.bottom);
    g.stroke();
    const text = moment(t);
    const w = g.measureText(text).width + 12;
    const left = between(x - w / 2, LEFT, this.W - RIGHT - w);
    g.fillStyle = INK;
    g.fillRect(left, this.bottom + 1, w, 19);
    g.fillStyle = "#fff";
    g.textAlign = "left";
    g.fillText(text, left + 6, this.bottom + 11);
  }

  // Name, value and flag of every stream: at the crosshair, or else its latest in view.
  drawReadout(g, p, i, t) {
    const y = this.box(i)[0] + 14;
    const reserved = i || this.W < 600 ? 8 : TOOLS;
    const room = (this.width - reserved) / p.series.length;
    let x = LEFT + 8;
    for (const s of p.series) {
      let j = t == null ? -1 : this.nearest(s, t);
      if (t == null && s.state === "ok") {
        j = lower(s.t, this.view[1] + 1) - 1;
        while (j >= 0 && s.v[j] !== s.v[j]) j--;
      }
      const ok = j >= 0;
      let value = "";
      if (s.state === "loading") value = "loading";
      else if (s.state === "ok") value = ok ? `${number(s.v[j])} ${s.unit}`.trim() : "no reading";
      const flag = ok && s.q[j] > 1 ? this.codeName(s.q[j]) : "";
      g.font = FONT_BOLD;
      const valueWidth = g.measureText(value).width;
      const flagWidth = flag ? g.measureText(flag).width + 8 : 0;
      g.font = FONT;
      const full = `${s.name}, ${s.loc}`;
      const name = cut(g, full, Math.max(30, room - valueWidth - flagWidth - 46));
      const nameWidth = g.measureText(name).width;
      g.fillStyle = "rgba(255,255,255,.88)";
      g.fillRect(x - 4, y - 10, nameWidth + valueWidth + flagWidth + 34, 20);
      this.drawSwatch(g, s, x, y);
      g.textAlign = "left";
      g.fillStyle = MUTED;
      g.fillText(name, x + 15, y);
      g.font = FONT_BOLD;
      g.fillStyle = ok ? INK : MUTED;
      g.fillText(value, x + 23 + nameWidth, y);
      g.fillStyle = FLAG_INK;
      if (flag) g.fillText(flag, x + 31 + nameWidth + valueWidth, y);
      if (t != null && ok) {
        g.fillStyle = "#fff";
        g.strokeStyle = s.color;
        g.lineWidth = 2;
        g.beginPath();
        g.arc(this.x(s.t[j]), this.y(i, s, s.v[j]), 3.5, 0, 7);
        g.fill();
        g.stroke();
        g.lineWidth = 1;
      }
      this.readings.push(`${full} ${value}${flag ? " " + flag : ""}`);
      x += nameWidth + valueWidth + flagWidth + 46;
    }
  }

  drawSwatch(g, s, x, y) {
    g.fillStyle = g.strokeStyle = s.color;
    if (s.kind === "lab") {
      g.lineWidth = 1.6;
      diamond(g, x + 4, y, 5);
      g.stroke();
      g.lineWidth = 1;
    } else if (s.dash) {
      g.fillRect(x - 1, y - 1, 4.5, 2.5);
      g.fillRect(x + 5.5, y - 1, 4.5, 2.5);
    } else g.fillRect(x - 1, y - 1, 11, 2.5);
  }

  placeCard() {
    const n = this.cardId != null && this.notes.find((n) => n.id === this.cardId);
    this.card.style.display = n ? "block" : "none";
    if (!n) return;
    this.describe(this.card.firstElementChild, n);
    this.card.style.left = between(this.x(n.a), LEFT, this.W - RIGHT - 300) + "px";
    this.card.style.top = this.top + 34 + "px";
  }

  describe(el, n) {
    const head = document.createElement("b");
    const rest = document.createElement("div");
    const until = n.open ? ", still going" : n.b > n.a ? " to " + moment(n.b) : "";
    head.textContent = n.title || n.kind;
    rest.textContent =
      (n.text ? n.text + ". " : "") +
      `${n.kind} on ${n.on}. ${moment(n.a)}${until}.` +
      (n.by ? ` ${n.by}` : "");
    el.replaceChildren(head, rest);
  }

  // ---------------------------------------------------------------- decisions out

  payload() {
    const s = this.sel;
    return s ? { a: s.a, b: s.b, key: s.key, point: !!s.point, i: s.i ?? null } : null;
  }
  // The form must never hold another period than the graph: while Record is on screen,
  // send whatever differs.
  sync() {
    if (!this.d.record) return;
    const p = this.payload();
    const text = JSON.stringify(p);
    if (text === this.sent) return;
    this.sent = text;
    this.c.setStateValue("selection", p);
  }
  commit() {
    this.draw();
    this.sync();
  }
  clear() {
    this.sel = null;
    this.anchor = null;
    this.commit();
  }
  annotate() {
    if (!this.sel || this.d.record) return;
    this.sent = JSON.stringify(this.payload());
    this.c.setTriggerValue("annotate", this.payload());
    if (!this.el.classList.contains("kb")) return;
    // Keyboard users land on the first choice of the form, and come back after saving.
    this.returnFocus = true;
    const t0 = Date.now();
    const focus = () => {
      const first = document.querySelector(".st-key-kindbox button, .st-key-kindbox input");
      if (first) first.focus();
      else if (Date.now() - t0 < 5000) setTimeout(focus, 60);
    };
    setTimeout(focus, 60);
  }
  activate(id, card) {
    this.active = id;
    this.cardId = card ? id : null;
    this.draw();
    this.c.setStateValue("active", { id, at: Date.now() });
  }
  escape() {
    if (this.cardId != null) this.activate(null);
    else this.clear();
  }
  use(tool) {
    this.tool = tool;
    for (const t of ["select", "pan"]) button(this.root, t).setAttribute("aria-pressed", t === tool);
  }

  // ---------------------------------------------------------------- pointer

  hit(x, y) {
    return this.hits?.findLast((h) => x >= h.a && x <= h.b && y >= h.y && y <= h.y + h.h);
  }
  // Which trace the pointer means: the closest one in the plot under it.
  aim(x, y) {
    const i = this.paneAt(y);
    const t = this.time(x);
    let best = { s: null, j: -1, d: Infinity };
    for (const s of this.panes[i]?.series ?? []) {
      const j = this.nearest(s, t);
      const d = j < 0 ? 1e6 : Math.abs(this.y(i, s, s.v[j]) - y);
      if (!best.s || d < best.d) best = { s, j, d };
    }
    return best;
  }

  bindPointer() {
    const el = this.canvases[1];
    const at = (e) => {
      const r = this.el.getBoundingClientRect();
      return [e.clientX - r.left, e.clientY - r.top];
    };
    el.addEventListener("wheel", (e) => this.wheel(e, at(e)[0]), { passive: false });
    el.addEventListener("pointerdown", (e) => {
      if (!this.all.length || e.button === 2) return;
      this.el.classList.remove("kb");
      this.el.focus({ preventScroll: true });
      el.setPointerCapture(e.pointerId);
      cancelAnimationFrame(this.moving);
      this.press(e, ...at(e));
    });
    el.addEventListener("pointermove", (e) => {
      const [x, y] = at(e);
      if (this.drag) this.dragTo(x);
      else this.hover(x, y, el);
    });
    el.addEventListener("pointerup", () => this.release());
    el.addEventListener("pointercancel", () => {
      if (this.drag?.moved) this.sel = null;
      this.drag = null;
      this.drawOver();
    });
    el.addEventListener("pointerleave", () => {
      if (this.drag) return;
      this.cursor = null;
      this.tip.style.display = "none";
      if (this.W) this.drawOver();
    });
    el.addEventListener("dblclick", (e) => at(e)[1] > this.top && this.go(...this.dom));
  }

  wheel(e, x) {
    if (!this.all.length) return;
    e.preventDefault();
    cancelAnimationFrame(this.moving);
    if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
      const d = (e.deltaX / this.width) * (this.view[1] - this.view[0]);
      this.set(this.view[0] + d, this.view[1] + d);
    } else this.zoom(Math.exp(between(e.deltaY, -60, 60) * (e.ctrlKey ? 0.012 : 0.004)), x);
  }

  press(e, x, y) {
    const mini = this.bottom + AXIS;
    if (y > mini && y < mini + MINI) return this.pressMini(x);
    if (y < this.top) this.drag = { mode: "lane", hit: this.hit(x, y) };
    else if (this.tool === "pan" || e.shiftKey || e.button === 1)
      this.drag = { mode: "pan", x, view: [...this.view] };
    else if (y < this.bottom) {
      let t = this.time(this.inside(x));
      let key = this.aim(x, y).s?.key;
      const s = this.sel;
      if (s && !s.point)
        for (const [edge, other] of [
          ["a", "b"],
          ["b", "a"],
        ])
          if (Math.abs(this.x(s[edge]) - x) < 6) {
            t = s[other]; // grabbing an edge keeps the opposite one
            key = s.key;
          }
      this.drag = { mode: "select", t, x, y, key };
    }
  }

  pressMini(x) {
    const a = this.miniX(this.view[0]);
    const b = this.miniX(this.view[1]);
    const mode = Math.abs(x - a) < 6 ? "mini-left" : Math.abs(x - b) < 6 ? "mini-right" : "mini";
    if (mode === "mini" && (x < a || x > b)) {
      const w = this.view[1] - this.view[0];
      const t = this.miniTime(x);
      this.set(t - w / 2, t + w / 2);
    }
    this.drag = { mode, x, view: [...this.view] };
  }

  dragTo(x) {
    const d = this.drag;
    this.tip.style.display = "none";
    const [a, b] = d.view ?? [];
    const moved = (x - d.x) / this.width;
    const mini = moved * (this.dom[1] - this.dom[0]);
    if (d.mode === "pan") this.set(a - moved * (b - a), b - moved * (b - a));
    else if (d.mode === "mini") this.set(a + mini, b + mini);
    else if (d.mode === "mini-left") this.set(Math.min(a + mini, b - MIN_VIEW), b);
    else if (d.mode === "mini-right") this.set(a, Math.max(b + mini, a + MIN_VIEW));
    else if (d.mode === "select" && (d.moved || Math.abs(x - d.x) > 3)) {
      const t = this.time(this.inside(x));
      const first = !d.moved;
      d.moved = true;
      this.key = d.key;
      this.sel = { a: Math.min(d.t, t), b: Math.max(d.t, t), key: d.key };
      this.cursor = t;
      first ? this.draw() : this.drawOver();
    }
  }

  hover(x, y, el) {
    const h = y < this.top && this.hit(x, y);
    if (h && h.note?.id !== this.cardId) {
      if (h.note) this.describe(this.tip, h.note);
      else this.tip.textContent = `${h.more.n} more here. Click to zoom in.`;
      this.tip.style.display = "block";
      this.tip.style.left = Math.min(x, this.W - 300) + "px";
      this.tip.style.top = h.y + LANE + 4 + "px";
    } else this.tip.style.display = "none";
    const onPlot = x === this.inside(x) && y >= this.top && y <= this.bottom;
    this.cursor = onPlot && this.all.length ? this.time(x) : null;
    const s = this.sel;
    const edge = s && !s.point && [s.a, s.b].some((t) => Math.abs(this.x(t) - x) < 6);
    let shape = "default";
    if (h) shape = "pointer";
    else if (y > this.bottom || (this.tool === "pan" && y > this.top)) shape = "grab";
    else if (y > this.top) shape = edge ? "ew-resize" : "crosshair";
    el.style.cursor = shape;
    this.drawOver();
  }

  release() {
    const d = this.drag;
    this.drag = null;
    if (!d) return;
    this.tip.style.display = "none";
    if (d.mode === "lane") {
      const { note, more } = d.hit ?? {};
      if (note) note.id === this.active ? this.activate(null) : this.activate(note.id, true);
      else if (more) {
        const w = Math.max(more.b - more.a, (this.view[1] - this.view[0]) * 0.12);
        const mid = (more.a + more.b) / 2;
        this.go(mid - w * 0.7, mid + w * 0.7);
      }
    } else if (d.mode === "select") {
      if (d.moved) return this.commit();
      if (this.sel && !this.sel.point) return this.drawOver(); // a stray click never drops a period
      const { s, j, d: away } = this.aim(d.x, d.y);
      if (s && j >= 0 && away < 14 && Math.abs(this.x(s.t[j]) - d.x) < 14) {
        this.key = s.key;
        this.sel = { a: s.t[j], b: s.t[j], key: s.key, point: true, i: j };
        this.commit();
      } else if (this.sel) this.clear();
    }
  }

  // ---------------------------------------------------------------- keyboard and buttons

  bindKeys() {
    this.el.classList.add("kb");
    this.el.addEventListener("keydown", (e) => {
      if (e.key === "Escape") return this.escape();
      this.el.classList.add("kb");
      const here = e.composedPath()[0] === this.el;
      if (e.metaKey || e.ctrlKey || !here || !this.all.length) return;
      const mid = this.cursor ?? (this.view[0] + this.view[1]) / 2;
      const actions = {
        ArrowLeft: () => this.moveCursor(-1, mid, e),
        ArrowRight: () => this.moveCursor(1, mid, e),
        ArrowUp: () => this.chooseStream(-1),
        ArrowDown: () => this.chooseStream(1),
        Enter: () => this.annotate(),
        a: () => this.annotate(),
        "+": () => this.zoom(0.7, this.x(mid)),
        "=": () => this.zoom(0.7, this.x(mid)),
        "-": () => this.zoom(1 / 0.7, this.x(mid)),
        0: () => this.go(...this.dom),
        v: () => this.use("select"),
        h: () => this.use("pan"),
        "[": () => this.stepNote(-1),
        "]": () => this.stepNote(1),
      };
      if (!actions[e.key]) return;
      e.preventDefault();
      actions[e.key]();
    });
  }

  say(text) {
    clearTimeout(this.saying);
    this.saying = setTimeout(() => (this.live.textContent = text), 250);
  }

  // Alt moves in small steps, Shift selects from where it was first pressed.
  moveCursor(direction, from, e) {
    const w = this.view[1] - this.view[0];
    const t = between(from + (direction * w) / (e.altKey ? 200 : 40), ...this.dom);
    if (e.shiftKey) {
      this.anchor ??= from;
      this.sel = { a: Math.min(this.anchor, t), b: Math.max(this.anchor, t), key: this.key };
      clearTimeout(this.settling);
      this.settling = setTimeout(() => this.commit(), 350);
    } else this.anchor = null;
    this.cursor = t;
    if (t < this.view[0] || t > this.view[1]) {
      const shift = (t < this.view[0] ? -w : w) / 3;
      this.set(this.view[0] + shift, this.view[1] + shift);
    }
    this.drawOver();
    const next = this.sel ? ". Press A to annotate" : "";
    this.say(moment(t) + ". " + this.readings.join(". ") + next);
  }

  chooseStream(direction) {
    const i = this.all.findIndex((s) => s.key === this.key);
    const s = this.all[(i + direction + this.all.length) % this.all.length];
    this.key = s.key;
    if (this.sel && !this.sel.point) {
      this.sel.key = s.key;
      this.commit();
    }
    this.say(`${s.name}, ${s.loc} chosen`);
  }

  stepNote(direction) {
    if (!this.notes.length) return;
    const i = this.notes.findIndex((n) => n.id === this.active);
    const from = i < 0 && direction < 0 ? 0 : i;
    const n = this.notes[(from + direction + this.notes.length) % this.notes.length];
    this.reveal(n);
    this.activate(n.id, true);
    this.say(`${n.kind} on ${n.on}, ${moment(n.a)}. ${n.title}`);
  }

  bindButtons() {
    const actions = {
      select: () => this.use("select"),
      pan: () => this.use("pan"),
      in: () => this.zoom(0.6, LEFT + this.width / 2),
      out: () => this.zoom(1 / 0.6, LEFT + this.width / 2),
      fit: () => this.go(...this.dom),
      annotate: () => this.annotate(),
      "zoom-to": () => this.sel && this.go(this.sel.a, this.sel.b),
      clear: () => this.clear(),
      details: () => this.c.setTriggerValue("details", this.cardId),
      close: () => this.activate(null),
    };
    for (const [name, act] of Object.entries(actions))
      button(this.root, name).onclick = (e) => {
        if (e.detail === 0) this.el.classList.add("kb"); // pressed from the keyboard
        act();
      };
  }
}

export default function (component) {
  const S = store();
  const el = component.parentElement.querySelector(".ws");
  const ws = (el.__workspace ??= new Workspace(component.parentElement));
  S.ws = ws;
  ws.update(component);
  // Canvas text is drawn once in the fallback font if Inter arrives late: draw it again.
  document.fonts.load(FONT_BOLD).then(() => {
    if (ws.fonts) return;
    ws.fonts = true;
    for (const p of ws.panes) {
      p.u?.destroy();
      p.u = null;
    }
    ws.draw();
  }, () => {}); // no Inter: the fallback stays
  return () =>
    setTimeout(() => {
      if (el.isConnected) return;
      ws.destroy();
      if (S.ws === ws) S.ws = null;
    }, 0);
}
