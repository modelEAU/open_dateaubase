// Reusable vendored uPlot 2D time-series renderer.
// Receives a pure-Python payload from timeseries_chart/builders.py and draws
// single- or multi-panel synchronized time-series charts with DESIGN.md tokens,
// gap-breaking, lab diamonds, custom markers, shaded bands, horizontal reference
// lines, drag-to-zoom, double-click reset, clickable legend, and hover tooltip.

const INK = "#111111";
const INK_2 = "#555555";
const SEAM = "#DEDEDE";
const BORDER = "#8A8A8A";
const FONT = '12px Inter,ui-sans-serif,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif';
const FONT_SMALL = '11px Inter,ui-sans-serif,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif';

const two = (n) => String(n).padStart(2, "0");

function fmtTimestamp(sec) {
  const d = new Date(sec * 1000);
  return (
    d.getFullYear() +
    "-" +
    two(d.getMonth() + 1) +
    "-" +
    two(d.getDate()) +
    " " +
    two(d.getHours()) +
    ":" +
    two(d.getMinutes())
  );
}

function fmtValue(v) {
  if (v == null || Number.isNaN(v)) return "—";
  const a = Math.abs(v);
  if (a === 0) return "0";
  if (a >= 10000) return Math.round(v).toLocaleString("en-US");
  if (a < 0.001) return v.toExponential(2);
  return String(+v.toPrecision(5));
}

function escHtml(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// Merge multiple series onto one ascending X array without dropping duplicates.
function mergePanelSeries(seriesList) {
  if (!seriesList.length) return { data: [[]], markers: [] };
  const idx = seriesList.map(() => 0);
  const X = [];
  const Ys = seriesList.map(() => []);
  const Ms = seriesList.map(() => []);

  for (;;) {
    let next = Infinity;
    for (let k = 0; k < seriesList.length; k++) {
      const t = seriesList[k].t;
      if (idx[k] < t.length && t[idx[k]] < next) next = t[idx[k]];
    }
    if (next === Infinity) return { data: [X, ...Ys], markers: Ms };
    X.push(next);
    for (let k = 0; k < seriesList.length; k++) {
      const s = seriesList[k];
      if (idx[k] < s.t.length && s.t[idx[k]] === next) {
        const i = idx[k]++;
        Ys[k].push(s.v[i]);
        Ms[k].push(s.markers ? s.markers[i] ?? null : null);
      } else {
        Ys[k].push(undefined);
        Ms[k].push(null);
      }
    }
  }
}

// Compute lone points (isolated between nulls) and gap-edge points for a line series.
function computeLineMarks(y) {
  const iso = [];
  const edge = [];
  const ok = (i) => i >= 0 && i < y.length && y[i] != null;
  for (let i = 0; i < y.length; i++) {
    if (!ok(i)) continue;
    let prev = i - 1;
    while (prev >= 0 && y[prev] === undefined) prev--;
    let next = i + 1;
    while (next < y.length && y[next] === undefined) next++;
    const left = ok(prev);
    const right = ok(next);
    if (!left && !right) iso.push(i);
    else if (!left || !right) edge.push(i);
  }
  return { iso, edge };
}

// Unbroken-stretch linear path builder (matching workspace/plot.js) so outages
// never bridge and adjacent points never get clipped by uPlot's gap mask.
let _linearPath;
function stretchPath(u, seriesIdx, i0, i1) {
  _linearPath ??= uPlot.paths.linear();
  const y = u.data[seriesIdx];
  const stroke = new Path2D();
  let first = -1;
  let last = -1;
  const flush = () => {
    if (first >= 0 && last > first) {
      const p = _linearPath(u, seriesIdx, first, last);
      if (p?.stroke) stroke.addPath(p.stroke);
    }
    first = -1;
  };
  for (let i = i0; i <= i1; i++) {
    if (y[i] === null) flush();
    else if (y[i] !== undefined) {
      if (first < 0) first = i;
      last = i;
    }
  }
  flush();
  return { stroke, fill: null, clip: null, band: null, gaps: null, flags: 1 };
}

let _stepPath;
function stepPath(u, seriesIdx, i0, i1) {
  _stepPath ??= uPlot.paths.stepped({ align: 1 });
  return _stepPath(u, seriesIdx, i0, i1);
}

function drawSymbol(g, shape, x, y, r, color, hollow, dashed, k) {
  g.save();
  g.lineWidth = 1.6 * k;
  g.strokeStyle = color;
  g.fillStyle = hollow ? "#FFFFFF" : color;
  if (dashed) g.setLineDash([3 * k, 2 * k]);
  g.beginPath();
  if (shape === "diamond") {
    g.moveTo(x, y - r);
    g.lineTo(x + r, y);
    g.lineTo(x, y + r);
    g.lineTo(x - r, y);
    g.closePath();
  } else if (shape === "triangle") {
    g.moveTo(x, y - r);
    g.lineTo(x + r * 0.92, y + r * 0.8);
    g.lineTo(x - r * 0.92, y + r * 0.8);
    g.closePath();
  } else if (shape === "square") {
    g.rect(x - r * 0.8, y - r * 0.8, r * 1.6, r * 1.6);
  } else {
    g.arc(x, y, r * 0.85, 0, Math.PI * 2);
  }
  g.fill();
  if (hollow || shape === "diamond") g.stroke();
  g.restore();
}

function padRange(lo, hi, includeValues = []) {
  for (const v of includeValues) {
    if (v == null || Number.isNaN(v)) continue;
    lo = lo == null ? v : Math.min(lo, v);
    hi = hi == null ? v : Math.max(hi, v);
  }
  if (lo == null || hi == null) return [0, 1];
  if (hi === lo || hi - lo < 1e-12 * Math.max(1, Math.abs(hi))) {
    const e = Math.abs(hi) * 0.15 || 1;
    return [lo - e, hi + e];
  }
  const pad = (hi - lo) * 0.08;
  return [lo - pad, hi + pad];
}

function computeDomain(panels) {
  let lo = Infinity;
  let hi = -Infinity;
  for (const p of panels) {
    for (const s of p.series || []) {
      if (!s.t || !s.t.length) continue;
      if (s.t[0] < lo) lo = s.t[0];
      const last = s.t[s.t.length - 1];
      if (last > hi) hi = last;
    }
    for (const b of p.bands || []) {
      if (b.start != null && b.start < lo) lo = b.start;
      if (b.end != null && b.end > hi) hi = b.end;
    }
  }
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return null;
  if (hi === lo) {
    return [lo - 43200, hi + 43200];
  }
  return [lo, hi];
}

function render(component) {
  const root = component.parentElement;
  const payload = component.data || {};
  const panelsSpec = payload.panels || [];
  const legendSpec = payload.legend || [];
  const subtitle = payload.subtitle || "";

  const host = root.querySelector(".ts-root");
  // The elements Streamlit puts around the chart have no height for a percentage to refer to.
  if (payload.height) host.style.height = `${payload.height}px`;
  const legendEl = root.querySelector(".ts-legend");
  const resetBtn = root.querySelector(".ts-reset");
  const subtitleEl = root.querySelector(".ts-subtitle");
  const panelsEl = root.querySelector(".ts-panels");
  const tipEl = root.querySelector(".ts-tip");

  const fullDomain = computeDomain(panelsSpec);
  const hidden = new Set();
  let instances = [];
  let ro = null;
  let syncingScale = false;
  let syncingCursor = false;
  let zoomed = false;

  const cleanup = () => {
    if (ro) {
      ro.disconnect();
      ro = null;
    }
    for (const inst of instances) inst.u?.destroy();
    instances = [];
  };

  subtitleEl.textContent = subtitle;
  subtitleEl.style.display = subtitle ? "block" : "none";

  const hasData =
    fullDomain !== null &&
    panelsSpec.some((p) => (p.series || []).some((s) => s.t && s.t.length > 0));

  if (!hasData) {
    legendEl.innerHTML = "";
    resetBtn.classList.remove("show");
    panelsEl.innerHTML = '<div class="ts-empty">No data in this range.</div>';
    return cleanup;
  }

  // Build clickable legend
  legendEl.innerHTML = "";
  for (const item of legendSpec) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ts-legend-item";
    btn.dataset.name = item.name;
    const swClass =
      item.kind === "lab"
        ? "ts-swatch diamond"
        : item.style === "scatter"
          ? "ts-swatch dot"
          : item.dash
            ? "ts-swatch dash"
            : "ts-swatch";
    btn.innerHTML = `<span class="${swClass}" style="color:${escHtml(item.color)}"></span><span>${escHtml(item.name)}</span>`;
    btn.addEventListener("click", () => {
      if (hidden.has(item.name)) hidden.delete(item.name);
      else hidden.add(item.name);
      btn.classList.toggle("off", hidden.has(item.name));
      for (const inst of instances) {
        inst.seriesMeta.forEach((s, idx) => {
          inst.u.setSeries(idx + 1, { show: !hidden.has(s.name) });
        });
      }
    });
    legendEl.appendChild(btn);
  }

  const updateResetBtn = (min, max) => {
    const span = fullDomain[1] - fullDomain[0];
    zoomed = Math.abs(min - fullDomain[0]) > span * 0.002 || Math.abs(max - fullDomain[1]) > span * 0.002;
    resetBtn.classList.toggle("show", zoomed);
  };

  const resetZoom = () => {
    syncingScale = true;
    for (const inst of instances) {
      inst.u.setScale("x", { min: fullDomain[0], max: fullDomain[1] });
    }
    syncingScale = false;
    updateResetBtn(fullDomain[0], fullDomain[1]);
  };

  resetBtn.onclick = resetZoom;

  // Build panel DOM containers
  panelsEl.innerHTML = "";
  const totalWeight = panelsSpec.reduce((acc, p) => acc + (p.height_weight || 1), 0) || 1;
  const panelContainers = panelsSpec.map((p) => {
    const wrap = document.createElement("div");
    wrap.className = "ts-panel";
    wrap.style.flex = `${(p.height_weight || 1) / totalWeight} 1 0`;
    if (p.title) {
      const ttl = document.createElement("div");
      ttl.className = "ts-panel-title";
      ttl.textContent = p.title;
      wrap.appendChild(ttl);
    }
    const plotHost = document.createElement("div");
    plotHost.className = "ts-plot-host";
    wrap.appendChild(plotHost);
    panelsEl.appendChild(wrap);
    return { spec: p, wrap, plotHost };
  });

  // Tooltip positioning + rendering across all synchronized panels
  const hideTip = () => {
    tipEl.style.display = "none";
  };

  const showTip = (sourceInst, idx, clientLeft, clientTop) => {
    if (idx == null) {
      hideTip();
      return;
    }
    const xVal = sourceInst.data[0][idx];
    if (xVal == null) {
      hideTip();
      return;
    }
    const rows = [];
    for (const inst of instances) {
      const xs = inst.data[0];
      if (!xs.length) continue;
      // Find matching or nearest index in this panel
      let pIdx = inst === sourceInst ? idx : inst.u.valToIdx(xVal);
      if (pIdx == null || pIdx < 0 || pIdx >= xs.length) continue;
      inst.seriesMeta.forEach((s, k) => {
        if (hidden.has(s.name)) return;
        let val = inst.data[k + 1][pIdx];
        let meta = inst.markers[k][pIdx];
        // For sparse/scatter/step series, search nearest non-null within a few indices
        if (val == null && (s.kind === "lab" || s.style === "scatter" || s.show_points)) {
          const xPos = inst.u.valToPos(xVal, "x");
          let bestDist = 14;
          let bestI = -1;
          for (let j = Math.max(0, pIdx - 8); j <= Math.min(xs.length - 1, pIdx + 8); j++) {
            if (inst.data[k + 1][j] == null) continue;
            const d = Math.abs(inst.u.valToPos(xs[j], "x") - xPos);
            if (d < bestDist) {
              bestDist = d;
              bestI = j;
            }
          }
          if (bestI >= 0) {
            val = inst.data[k + 1][bestI];
            meta = inst.markers[k][bestI];
          }
        }
        if (val == null) return;
        const dotCls = s.kind === "lab" ? "ts-tip-dot diamond" : "ts-tip-dot";
        const dotColor = meta?.color || s.color;
        const unitSuffix = s.unit ? " " + escHtml(s.unit) : "";
        let rowHtml =
          `<div class="ts-tip-row">` +
          `<span class="ts-tip-name"><span class="${dotCls}" style="background:${escHtml(dotColor)}"></span>${escHtml(s.name)}</span>` +
          `<span class="ts-tip-val">${escHtml(fmtValue(val))}${unitSuffix}</span>` +
          `</div>`;
        if (meta?.note) {
          rowHtml += `<div class="ts-tip-note">${escHtml(meta.note)}</div>`;
        }
        rows.push(rowHtml);
      });
    }

    if (!rows.length) {
      hideTip();
      return;
    }

    tipEl.innerHTML = `<div class="ts-tip-time">${escHtml(fmtTimestamp(xVal))}</div>${rows.join("")}`;
    tipEl.style.display = "block";

    const box = host.getBoundingClientRect();
    const tw = tipEl.offsetWidth;
    const th = tipEl.offsetHeight;
    let left = clientLeft + 14;
    let top = clientTop - th / 2;
    if (left + tw > box.width - 8) left = clientLeft - tw - 14;
    if (left < 6) left = 6;
    if (top + th > box.height - 6) top = box.height - th - 6;
    if (top < 6) top = 6;
    tipEl.style.left = left + "px";
    tipEl.style.top = top + "px";
  };

  const buildAll = () => {
    for (const inst of instances) inst.u?.destroy();
    instances = [];

    const currentRange = zoomed ? null : fullDomain;
    panelContainers.forEach(({ spec, plotHost }, panelIndex) => {
      const rect = plotHost.getBoundingClientRect();
      const width = Math.max(200, Math.floor(rect.width));
      const height = Math.max(90, Math.floor(rect.height));
      const isLast = panelIndex === panelContainers.length - 1;

      const seriesMeta = spec.series || [];
      const { data, markers } = mergePanelSeries(seriesMeta);
      const lineMarks = seriesMeta.map((s, k) =>
        s.style === "line" && s.kind !== "lab" ? computeLineMarks(data[k + 1]) : null
      );

      const yAxesSpec = spec.y_axes || [{ scale: "y", label: "Value", side: "left" }];
      const scales = {
        x: {
          time: true,
          auto: false,
          min: (currentRange || fullDomain)[0],
          max: (currentRange || fullDomain)[1],
        },
      };

      const hlinesByScale = new Map();
      for (const hl of spec.hlines || []) {
        const sc = hl.scale || "y";
        if (!hlinesByScale.has(sc)) hlinesByScale.set(sc, []);
        hlinesByScale.get(sc).push(hl.value);
      }

      for (const ax of yAxesSpec) {
        const includeVals = hlinesByScale.get(ax.scale) || [];
        scales[ax.scale] = {
          range: (_u, lo, hi) => padRange(lo, hi, includeVals),
        };
      }

      const axes = [
        {
          show: isLast,
          stroke: INK_2,
          font: FONT,
          size: isLast ? 28 : 6,
          grid: { show: false },
          ticks: { show: isLast, stroke: BORDER, width: 1, size: 4 },
          border: { show: true, stroke: BORDER, width: 1 },
        },
      ];

      yAxesSpec.forEach((ax, axIdx) => {
        const isRight = ax.side === "right" || axIdx > 0;
        axes.push({
          scale: ax.scale,
          side: isRight ? 1 : 3,
          stroke: ax.color || INK_2,
          font: FONT,
          label: ax.label,
          labelFont: FONT,
          labelSize: 16,
          labelGap: 4,
          size: 56,
          grid: { show: axIdx === 0, stroke: SEAM, width: 1 },
          ticks: { show: true, stroke: BORDER, width: 1, size: 4 },
          border: { show: true, stroke: BORDER, width: 1 },
          values: (_u, vals) => vals.map((v) => fmtValue(v)),
        });
      });

      const uSeries = [{}];
      seriesMeta.forEach((s) => {
        const base = {
          label: s.name,
          scale: s.scale || "y",
          stroke: s.color,
          width: 1.5,
          dash: s.dash ? [5, 3] : undefined,
          spanGaps: false,
          show: !hidden.has(s.name),
          points: { show: false },
        };
        if (s.kind === "lab" || s.style === "scatter") {
          base.paths = () => null;
        } else if (s.style === "step") {
          base.paths = stepPath;
        } else {
          base.paths = stretchPath;
        }
        uSeries.push(base);
      });

      const inst = { spec, seriesMeta, data, markers, lineMarks, plotHost, u: null };

      const opts = {
        width,
        height,
        padding: [8, 12, isLast ? 4 : 6, 4],
        scales,
        axes,
        series: uSeries,
        legend: { show: false },
        cursor: {
          drag: { x: true, y: false, uni: 10 },
          points: {
            size: 6,
            width: 1.5,
            fill: "#FFFFFF",
          },
        },
        hooks: {
          drawAxes: [
            (u) => {
              const g = u.ctx;
              const k = devicePixelRatio || 1;
              const { left, top, width: bw, height: bh } = u.bbox;
              // Shaded time bands behind the data
              if (spec.bands && spec.bands.length) {
                g.save();
                g.beginPath();
                g.rect(left, top, bw, bh);
                g.clip();
                for (const b of spec.bands) {
                  const x0 = u.valToPos(b.start, "x", true);
                  const x1 = u.valToPos(b.end, "x", true);
                  const w = Math.max(2 * k, x1 - x0);
                  g.fillStyle = b.color;
                  g.fillRect(x0, top, w, bh);
                }
                g.restore();
              }
              // Horizontal reference / tolerance lines
              if (spec.hlines && spec.hlines.length) {
                g.save();
                g.beginPath();
                g.rect(left, top, bw, bh);
                g.clip();
                g.font = FONT_SMALL.replace("11px", 11 * k + "px");
                g.textBaseline = "bottom";
                g.textAlign = "right";
                for (const hl of spec.hlines) {
                  const sc = hl.scale || "y";
                  if (!u.scales[sc]) continue;
                  const py = u.valToPos(hl.value, sc, true);
                  if (py < top - 2 * k || py > top + bh + 2 * k) continue;
                  g.save();
                  g.strokeStyle = hl.color || INK_2;
                  g.lineWidth = 1.25 * k;
                  if (hl.dash && hl.dash.length) g.setLineDash(hl.dash.map((d) => d * k));
                  g.beginPath();
                  g.moveTo(left, py);
                  g.lineTo(left + bw, py);
                  g.stroke();
                  g.restore();
                  if (hl.label) {
                    const text = hl.label;
                    const tw = g.measureText(text).width;
                    const tx = left + bw - 6 * k;
                    const ty = Math.max(top + 13 * k, py - 3 * k);
                    g.fillStyle = "rgba(255,255,255,0.88)";
                    g.fillRect(tx - tw - 3 * k, ty - 12 * k, tw + 6 * k, 13 * k);
                    g.fillStyle = hl.color || INK_2;
                    g.fillText(text, tx, ty);
                  }
                }
                g.restore();
              }
            },
          ],
          draw: [
            (u) => {
              const g = u.ctx;
              const k = devicePixelRatio || 1;
              const { left, top, width: bw, height: bh } = u.bbox;
              const xMin = u.scales.x.min;
              const xMax = u.scales.x.max;
              const xs = u.data[0];

              g.save();
              g.beginPath();
              g.rect(left - 6 * k, top - 6 * k, bw + 12 * k, bh + 12 * k);
              g.clip();

              seriesMeta.forEach((s, si) => {
                if (hidden.has(s.name)) return;
                const ys = u.data[si + 1];
                const ms = markers[si];
                const scale = s.scale || "y";

                // 1. Lab diamonds, scatter points, or show_points series
                if (s.kind === "lab" || s.style === "scatter" || s.show_points) {
                  const r = (s.kind === "lab" ? 5 : 4) * k;
                  for (let i = 0; i < xs.length; i++) {
                    if (xs[i] < xMin || xs[i] > xMax || ys[i] == null) continue;
                    const m = ms[i];
                    const shape = m?.symbol || (s.kind === "lab" ? "diamond" : "circle");
                    const color = m?.color || s.color;
                    const hollow = m?.hollow ?? (s.kind === "lab");
                    const dashed = Boolean(m?.dashed);
                    const px = u.valToPos(xs[i], "x", true);
                    const py = u.valToPos(ys[i], scale, true);
                    drawSymbol(g, shape, px, py, r, color, hollow, dashed, k);
                  }
                  return;
                }

                // 2. Line series: isolated points & gap edges + explicit QC-flagged markers
                const lm = lineMarks[si];
                if (lm) {
                  g.fillStyle = s.color;
                  for (const i of lm.iso) {
                    if (xs[i] < xMin || xs[i] > xMax || ys[i] == null) continue;
                    const px = Math.round(u.valToPos(xs[i], "x", true));
                    const py = Math.round(u.valToPos(ys[i], scale, true));
                    const r = 2 * k;
                    g.fillRect(px - r, py - r, 2 * r, 2 * r);
                  }
                  for (const i of lm.edge) {
                    if (xs[i] < xMin || xs[i] > xMax || ys[i] == null) continue;
                    const px = Math.round(u.valToPos(xs[i], "x", true));
                    const py = Math.round(u.valToPos(ys[i], scale, true));
                    const r = 1.2 * k;
                    g.fillRect(px - r, py - r, 2 * r, 2 * r);
                  }
                }
                for (let i = 0; i < xs.length; i++) {
                  const m = ms[i];
                  if (!m || !m.symbol || xs[i] < xMin || xs[i] > xMax || ys[i] == null) continue;
                  const px = u.valToPos(xs[i], "x", true);
                  const py = u.valToPos(ys[i], scale, true);
                  drawSymbol(g, m.symbol, px, py, 3.8 * k, m.color || s.color, Boolean(m.hollow), Boolean(m.dashed), k);
                }
              });

              g.restore();
            },
          ],
          setScale: [
            (u, key) => {
              if (key !== "x" || syncingScale) return;
              const { min, max } = u.scales.x;
              if (min == null || max == null) return;
              syncingScale = true;
              for (const other of instances) {
                if (other.u && other.u !== u) {
                  other.u.setScale("x", { min, max });
                }
              }
              syncingScale = false;
              updateResetBtn(min, max);
            },
          ],
          setCursor: [
            (u) => {
              if (syncingCursor) return;
              const { left, top, idx } = u.cursor;
              syncingCursor = true;
              for (const other of instances) {
                if (other.u && other.u !== u) {
                  if (left < 0) other.u.setCursor({ left: -10, top: -10 });
                  else other.u.setCursor({ left, top: -10 });
                }
              }
              syncingCursor = false;

              if (left < 0 || idx == null) {
                hideTip();
                return;
              }
              const hostRect = host.getBoundingClientRect();
              const overRect = u.over.getBoundingClientRect();
              const cx = overRect.left - hostRect.left + left;
              const cy = overRect.top - hostRect.top + Math.max(0, top);
              showTip(inst, idx, cx, cy);
            },
          ],
        },
      };

      plotHost.innerHTML = "";
      inst.u = new uPlot(opts, data, plotHost);
      inst.u.over.addEventListener("dblclick", resetZoom);
      instances.push(inst);
    });
  };

  buildAll();

  let resizeTimer = null;
  ro = new ResizeObserver(() => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      for (const inst of instances) {
        const rect = inst.plotHost.getBoundingClientRect();
        const w = Math.max(200, Math.floor(rect.width));
        const h = Math.max(90, Math.floor(rect.height));
        inst.u?.setSize({ width: w, height: h });
      }
    }, 30);
  });
  ro.observe(host);

  return cleanup;
}

export default render;
