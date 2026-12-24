"""Property test on real pixels: what the Explore graph draws never hides a reading.

Runs the page's own drawing code (``feed.js``, ``plot.js``, uPlot) on random series in a
blank page; it needs no app and no API. For six kinds of timing, with and without missing
values, alone and two to a plot, at eight zoom levels:

- every reading in view, spikes included, has ink on it;
- no line crosses an outage or a missing value;
- no line between two ordinary readings is broken;
- outages are found exactly where the test put them, and nowhere in the timings without any;
- every flagged reading is in a run of its own code, and no other reading is.

One counterexample fails.
"""

from __future__ import annotations

from pathlib import Path

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

PACKAGE = Path(__file__).resolve().parents[2] / "app" / "components" / "workspace"

CHECK = r"""async ([seed, dpr]) => {
  const { Series, merge, marks, lineOpts, yRange, lower, uPlot } = T;
  let state = seed;
  const R = () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const walk = (step) => (n) => { let t = 0; return Array.from({ length: n }, (_, i) => (t += step(i, n))); };
  const timings = {
    regular: walk(() => 60),
    gaps: walk(() => (R() < 0.004 ? 60 * (5 + R() * 3000) : 60)),
    jitter: walk(() => 60 * (0.5 + R())),
    irregular: walk(() => 60 * Math.exp(R() * 6)),
    cadence: walk((i, n) => (i < n / 4 ? 60 : 900)),
    duplicates: walk(() => (R() < 0.1 ? 0 : 60)),
  };
  // Where the outages are, known from how each timing is made and not from the page's own
  // rule. "irregular" has no answer to check against.
  const outageAt = { regular: () => false, jitter: () => false, cadence: () => false,
    duplicates: () => false, gaps: (step) => step >= 300 };
  const found = { points: 0, outages: 0, steps: 0, flagged: 0, bad: [] };
  const bad = (...what) => found.bad.length < 8 && found.bad.push(what.join(" "));
  const host = document.createElement("div");
  document.body.replaceChildren(host);

  const make = (timing, n, missing, color) => {
    const t = timings[timing](n);
    const v = t.map(() => R());
    const q = new Uint16Array(n).fill(1);
    for (let j = 0; j < n / 2000 + 1; j++) v[(R() * n) | 0] = 100 * (R() - 0.5);
    for (let j = 0; j < n / 1000 + 1; j++) {
      const a = (R() * n) | 0;
      q.fill([0, 2, 3, 6][(R() * 4) | 0], a, Math.min(n, a + 1 + R() * 40));
    }
    if (missing)
      for (let j = 0; j < n / 500 + 1; j++) {
        const a = (R() * n) | 0;
        v.fill(NaN, a, Math.min(n, a + 1 + R() * Math.min(n / 5, 200)));
      }
    return new Series({ color, kind: "sensor" }, Float64Array.from(t), Float32Array.from(v), q);
  };

  for (const timing in timings) for (const missing of [0, 1]) for (const pair of [0, 1])
  for (const n of [1, 2, 50, 300, 4096, 20000, 60000]) {
    const where = `${timing} missing=${missing} pair=${pair} n=${n}`;
    const all = [make(timing, n, missing, "rgb(255,0,0)")];
    if (pair) all.push(make(timing, n, missing, "rgb(0,0,255)"));
    for (const s of all) {
      if (n >= 50 && outageAt[timing])
        for (let i = 1; i < n; i++)
          if (!!s.brk[i] !== outageAt[timing](s.t[i] - s.t[i - 1])) bad("wrong outage", where, i);
      let r = 0;
      for (let i = 0; i < n; i++) {
        if (s.q[i] <= 1) continue;
        found.flagged++;
        while (r < s.runs.length && s.runs[r].b < s.t[i]) r++;
        const near = s.runs.slice(r, r + 60);
        if (!near.some((run) => run.q === s.q[i] && run.a <= s.t[i] && s.t[i] <= run.b)) bad("unflagged", where, i);
      }
      for (const run of s.runs)
        for (let i = lower(s.t, run.a); i < n && s.t[i] <= run.b; i++)
          if (s.q[i] !== run.q && s.t[i] > run.a && s.t[i] < run.b) bad("wrongly flagged", where, i);
    }
    const t0 = all[0].t[0];
    const length = Math.max(300, all[0].t[n - 1] - t0);
    const u = new uPlot({
      width: 1000, height: 220, padding: [4, 4, 4, 4], legend: { show: false }, cursor: { show: false },
      axes: [{ show: false }, { show: false }],
      scales: { x: { time: true, auto: false, min: t0, max: t0 + length }, y: { range: (u, a, b) => yRange(a, b) } },
      series: [{}, ...all.map(lineOpts)], hooks: { draw: [(u) => marks(u, all)] },
    }, merge(all), host);
    await 0;
    for (let z = 0; z < 8; z++) {
      const width = Math.max(300, length * 2 ** -(z * 0.9));
      const a = z ? t0 + R() * (length - width) : t0;
      const b = a + width;
      u.setScale("x", { min: a, max: b });
      await new Promise((r) => queueMicrotask(r));
      await 0;
      for (let k = 0; k < all.length; k++) {
        const s = all[k];
        if (pair) { // one may paint over the other, so look at each alone
          u.batch(() => { u.setSeries(1, { show: k === 0 }); u.setSeries(2, { show: k === 1 }); });
          await 0;
          u.hooks.draw = [(u) => marks(u, [s])];
          u.redraw(false);
          await 0;
        }
        if (u.scales.y.min == null) continue;
        const { width: W, height: H } = u.ctx.canvas;
        const pixels = u.ctx.getImageData(0, 0, W, H).data;
        const ink = (x, y) => x >= 0 && y >= 0 && x < W && y < H && pixels[(y * W + x) * 4 + 3] > 20;
        const r = Math.ceil(dpr);
        const near = (x, y) => {
          x = Math.round(x); y = Math.round(y);
          for (let i = -r - 1; i <= r; i++) for (let j = -r - 1; j <= r; j++) if (ink(x + i, y + j)) return true;
          return false;
        };
        const column = (x) => { for (let y = 0; y < H; y++) if (ink(x, y)) return true; return false; };
        const X = (i) => u.valToPos(s.t[i], "x", true);
        const Y = (i) => u.valToPos(s.v[i], "y", true);
        let p = -1;
        for (let i = lower(s.t, a); i < lower(s.t, b + 1e-6); i++) {
          if (s.v[i] !== s.v[i]) continue;
          found.points++;
          if (!near(X(i), Y(i))) bad("hidden", where, "zoom", z, "reading", i);
          if (p >= 0) {
            const [xa, xb] = [X(p), X(i)];
            let outage = i - p > 1;
            for (let m = p + 1; m <= i; m++) if (s.brk[m]) outage = true;
            if (outage && xb - xa > 8 * dpr) {
              found.outages++;
              for (let x = Math.ceil(xa + 3 * dpr); x < xb - 3 * dpr; x++)
                if (column(x)) { bad("bridged", where, "zoom", z, "reading", i); break; }
            } else if (!outage && xb - xa > 3) {
              found.steps++;
              if (!near((xa + xb) / 2, (Y(p) + Y(i)) / 2)) bad("broken", where, "zoom", z, "reading", i);
            }
          }
          p = i;
        }
      }
      if (pair) {
        u.batch(() => { u.setSeries(1, { show: true }); u.setSeries(2, { show: true }); });
        await 0;
      }
    }
    u.destroy();
  }
  return found;
}"""


@pytest.mark.browser
@pytest.mark.parametrize("dpr", [1, 2])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_no_reading_is_hidden_and_no_outage_is_bridged(browser, seed, dpr):
    names = ("shared.js", "uPlot.iife.min.js", "plot.js", "feed.js")
    source = "\n".join((PACKAGE / name).read_text(encoding="utf-8") for name in names)
    source = source.replace("export default feed;", "")
    source += "\nwindow.T = { Series, merge, marks, lineOpts, yRange, lower, uPlot };"
    context = browser.new_context(viewport={"width": 1100, "height": 400}, device_scale_factor=dpr)
    page = context.new_page()
    page.set_content("<body></body>")
    page.add_script_tag(content=source, type="module")
    page.wait_for_function("window.T")
    found = page.evaluate(CHECK, [seed, dpr])
    context.close()
    assert found["bad"] == []
    # The check means nothing if it looked at nothing.
    assert min(found["points"], found["outages"], found["steps"], found["flagged"]) > 1000, found
