// Column-to-Field Flow Import Work Surface (Streamlit v2 component).
// Pure vanilla JS, zero external dependencies, zero eval, safe DOM construction
// via textContent / createElement (never innerHTML with untrusted data).

const SVG_NS = "http://www.w3.org/2000/svg";
const PAGE_SIZE = 100;

const MODE_TABS = [
  { id: "live_sheet", label: "Live Sheet" },
  { id: "drop_sync", label: "Drop-to-Sync" },
  { id: "multitab", label: "Multi-Tab" },
];

const DOMAIN_LABELS = {
  lab: "Lab",
  sensor: "Sensor",
  event: "Event",
  calibration: "Calibration",
};

const TRANSFORM_GROUPS = [
  {
    title: "Table Shaping",
    items: [
      { op: "filter", label: "Filter Rows", defaults: { col: "", operator: "not_null", value: "" } },
      { op: "fill_down", label: "Fill Down", defaults: { col: "" } },
      { op: "unpivot", label: "Unpivot", defaults: { id_cols: "", value_cols: "", var_name: "parameter", value_name: "value" } },
      { op: "virtual_column", label: "Virtual Column", defaults: { name: "virtual_col", value: "" } },
    ],
  },
  {
    title: "String",
    items: [
      { op: "split", label: "Split Column", defaults: { col: "", delimiter: "_", into: "part_1,part_2" } },
      { op: "regex_extract", label: "Regex Extract", defaults: { col: "", pattern: "([0-9.]+)", output: "extracted" } },
      { op: "clean_text", label: "Clean Text", defaults: { col: "", trim: true, normalize_case: "none" } },
      { op: "find_replace", label: "Find & Replace", defaults: { col: "", find: "", replace: "" } },
      { op: "conditional_map", label: "Conditional Map", defaults: { col: "", match: "", output: "" } },
      { op: "parse_sentinel", label: "<LOD Sentinel", defaults: { col: "", multiplier: "0.5", flag_code: "BelowLOD" } },
    ],
  },
  {
    title: "Datetime",
    items: [
      { op: "combine_datetime", label: "Combine Date+Time", defaults: { date_col: "", time_col: "", output: "timestamp" } },
      { op: "parse_datetime", label: "Parse Date & TZ", defaults: { col: "", timezone: "America/Toronto", format: "auto" } },
      { op: "date_diff", label: "Date Diff", defaults: { start_col: "", end_col: "", unit: "minutes", output: "duration_min" } },
      { op: "midpoint", label: "Midpoint", defaults: { start_col: "", end_col: "", output: "midpoint_ts" } },
      { op: "row_delta_t", label: "Row \u0394t", defaults: { col: "", unit: "seconds", output: "delta_t" } },
    ],
  },
  {
    title: "Numeric & Formula",
    items: [
      { op: "parse_number", label: "Parse Number", defaults: { col: "", decimal: "." } },
      { op: "replicate_agg", label: "Replicate Aggregate", defaults: { group_col: "", value_col: "", metrics: "mean,sd,cv_pct" } },
      { op: "window_lag", label: "Window Lag/Diff", defaults: { col: "", lag: "1", mode: "diff", output: "delta_val" } },
      { op: "formula", label: "Formula", defaults: { output: "TSS_calc", expression: "(m1 - m0) * 1e6 / V" } },
    ],
  },
];

const FORMULA_PRESETS = [
  { name: "TSS", output: "TSS_mgL", expr: "(m1 - m0) * 1e6 / V" },
  { name: "VSS", output: "VSS_mgL", expr: "(m1 - m2) * 1e6 / V" },
  { name: "% diff", output: "pct_diff", expr: "(after - before) / before * 100" },
  { name: "Load", output: "load_kg_d", expr: "flow * conc / 1000" },
];

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = String(v);
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
    else if (k === "dataset" && typeof v === "object") {
      for (const [dk, dv] of Object.entries(v)) {
        if (dv !== undefined && dv !== null) node.dataset[dk] = String(dv);
      }
    } else if (v === true) node.setAttribute(k, "");
    else node.setAttribute(k, String(v));
  }
  for (const child of children) {
    if (child === undefined || child === null || child === false) continue;
    if (typeof child === "string" || typeof child === "number") {
      node.appendChild(document.createTextNode(String(child)));
    } else {
      node.appendChild(child);
    }
  }
  return node;
}

function svgIcon(pathD, size = 14) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.5");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  const p = document.createElementNS(SVG_NS, "path");
  p.setAttribute("d", pathD);
  svg.appendChild(p);
  return svg;
}

function safeId(value) {
  return String(value ?? "").replace(/[^A-Za-z0-9_.-]/g, "_");
}

function fmtCount(n) {
  return Number(n || 0).toLocaleString("en-US");
}

class FlowSurface {
  constructor(mount) {
    this.mount = mount;
    this.component = null;
    this.data = null;
    this.seq = 0;

    // Client-side UI interaction state preserved across reruns
    this.rowPickMode = "header"; // "header" | "data"
    this.wiringSource = null; // source column id currently armed
    this.dragPos = null; // {x, y} relative to .iflow-main when dragging a wire
    this.dragging = false;
    this.hoverWire = null; // {from, to}
    this.popoverOpen = false;
    this.selectedStepId = null;
    this.addingVirtual = false;
    this.statusFilter = "all"; // "all" | "new" | "changed" | "error"
    this.page = 0;
    this.editingCell = null; // {rowIdx, col}
    this.liveDraft = null; // array of row dicts for Live Sheet
    this.liveDraftRev = -1;
    this.showHistory = true;
    this.showHistoryInit = false;

    this.root = el("div", { class: "iflow", role: "region", "aria-label": "Import Flow Work Surface" });
    this.headEl = el("header", { class: "iflow-head" });
    this.mainEl = el("div", { class: "iflow-main" });
    this.wiresSvg = document.createElementNS(SVG_NS, "svg");
    this.wiresSvg.setAttribute("class", "iflow-wires");
    this.wiresSvg.setAttribute("aria-hidden", "true");
    this.wiresSvg.setAttribute("data-testid", "wire-overlay");

    this.leftLane = el("section", { class: "iflow-lane iflow-lane-left", "aria-label": "Source and shaping" });
    this.centerLane = el("section", { class: "iflow-lane iflow-lane-center", "aria-label": "Transform pipeline and preview" });
    this.rightLane = el("section", { class: "iflow-lane iflow-lane-right", "aria-label": "Target schema and entity resolution" });

    this.liveRegion = el("div", { class: "sr-only", "aria-live": "polite" });

    this.mainEl.append(this.leftLane, this.centerLane, this.rightLane, this.wiresSvg);
    this.root.append(this.headEl, this.mainEl, this.liveRegion);
    this.mount.replaceChildren(this.root);

    this._wireRaf = 0;
    this._onPointerMove = this._handlePointerMove.bind(this);
    this._onPointerUp = this._handlePointerUp.bind(this);
    this._onKeyDown = this._handleKeyDown.bind(this);
    this._onOutsideClick = this._handleOutsideClick.bind(this);

    window.addEventListener("pointermove", this._onPointerMove);
    window.addEventListener("pointerup", this._onPointerUp);
    this.root.addEventListener("keydown", this._onKeyDown);
    this.root.addEventListener("click", this._onOutsideClick);

    this.resizeObserver = new ResizeObserver(() => this.scheduleWires());
    this.resizeObserver.observe(this.mainEl);
  }

  destroy() {
    if (this._wireRaf) cancelAnimationFrame(this._wireRaf);
    this.resizeObserver.disconnect();
    window.removeEventListener("pointermove", this._onPointerMove);
    window.removeEventListener("pointerup", this._onPointerUp);
    this.root.removeEventListener("keydown", this._onKeyDown);
    this.root.removeEventListener("click", this._onOutsideClick);
  }

  announce(text) {
    this.liveRegion.textContent = text;
  }

  emit(type, payload = {}) {
    if (!this.component) return;
    this.seq += 1;
    const action = { type, ...payload, seq: this.seq };
    this.component.setTriggerValue("action", action);
  }

  update(component) {
    this.component = component;
    const d = component.data || {};
    const prevRev = this.data?.state_rev ?? -1;
    this.data = d;
    this.root.dataset.mode = d.mode || "drop_sync";
    this.root.dataset.stateRev = String(d.state_rev ?? 0);

    if (!this.showHistoryInit || d.state_rev !== prevRev) {
      this.showHistory = d.show_history !== false;
      this.showHistoryInit = true;
    }

    // Initialize or sync Live Sheet draft rows when revision changes or first load
    if (this.liveDraft === null || d.state_rev !== this.liveDraftRev) {
      const cols = d.live_columns || [];
      const incoming = Array.isArray(d.live_rows) && d.live_rows.length ? d.live_rows : [this._blankLiveRow(cols)];
      this.liveDraft = incoming.map((r) => ({ ...r }));
      this.liveDraftRev = d.state_rev ?? 0;
    }

    // Keep selectedStepId valid if step still exists
    const steps = d.steps || [];
    if (this.selectedStepId && !steps.some((s) => s.id === this.selectedStepId)) {
      this.selectedStepId = null;
    }

    // Keep wiringSource valid
    const cols = d.source_columns || [];
    if (this.wiringSource && !cols.some((c) => c.id === this.wiringSource)) {
      this.wiringSource = null;
    }

    this.render();
  }

  _blankLiveRow(cols) {
    const row = {};
    for (const c of cols) row[c.key] = "";
    return row;
  }

  _saveScrolls() {
    return {
      left: this.leftLane.querySelector(".lane-body")?.scrollTop ?? 0,
      right: this.rightLane.querySelector(".lane-body")?.scrollTop ?? 0,
      gridTop: this.centerLane.querySelector(".grid-wrap")?.scrollTop ?? 0,
      gridLeft: this.centerLane.querySelector(".grid-wrap")?.scrollLeft ?? 0,
    };
  }

  _restoreScrolls(s) {
    const lb = this.leftLane.querySelector(".lane-body");
    const rb = this.rightLane.querySelector(".lane-body");
    const gw = this.centerLane.querySelector(".grid-wrap");
    if (lb) lb.scrollTop = s.left;
    if (rb) rb.scrollTop = s.right;
    if (gw) {
      gw.scrollTop = s.gridTop;
      gw.scrollLeft = s.gridLeft;
    }
  }

  render() {
    if (!this.data) return;
    const scrolls = this._saveScrolls();
    this.renderHeader();
    this.renderLeftLane();
    this.renderCenterLane();
    this.renderRightLane();
    this._restoreScrolls(scrolls);
    this.scheduleWires();
  }

  // ==================== HEADER STRIP ====================

  renderHeader() {
    const d = this.data;
    const acc = d.accounting || {};

    const tabs = el("div", { class: "iflow-tabs", role: "tablist", "aria-label": "Import mode" });
    for (const tab of MODE_TABS) {
      const selected = d.mode === tab.id;
      tabs.appendChild(
        el("button", {
          class: "iflow-tab",
          type: "button",
          role: "tab",
          "aria-selected": String(selected),
          "data-mode": tab.id,
          "data-testid": `mode-tab-${tab.id}`,
          text: tab.label,
          onclick: () => {
            if (d.mode !== tab.id) {
              this.wiringSource = null;
              this.popoverOpen = false;
              this.emit("set_mode", { mode: tab.id });
            }
          },
        })
      );
    }

    const domainText = DOMAIN_LABELS[d.target_kind] || String(d.target_kind || "Lab");
    const domainBadge = el("span", {
      class: "iflow-domain-badge",
      "data-testid": "target-kind-badge",
      text: domainText,
    });

    const left = el("div", { class: "iflow-head-left" }, tabs, el("span", { class: "iflow-sep" }), domainBadge);
    if (d.workbook_name && d.mode !== "live_sheet") {
      left.appendChild(
        el("span", { class: "iflow-workbook", title: d.workbook_name, text: d.workbook_name })
      );
    }

    // Accounting pill
    const accPill = el(
      "div",
      { class: "iflow-accounting", "data-testid": "accounting-pill", title: "Row accounting invariant" },
      el("span", { text: `${fmtCount(acc.input_rows)} in` }),
      el("span", { class: "acc-muted", text: "=" }),
      el("span", { text: `${fmtCount(acc.emitted_rows)} emitted` }),
      el("span", { class: "acc-muted", text: "\u00b7" }),
      el("span", { class: "acc-muted", text: `${fmtCount(acc.filtered_rows)} filtered` }),
      el("span", { class: "acc-muted", text: "\u00b7" }),
      el("span", {
        class: acc.errored_rows > 0 ? "acc-err" : "acc-muted",
        text: `${fmtCount(acc.errored_rows)} err`,
      })
    );

    // Sync diff pills
    const diffPills = el(
      "div",
      { class: "iflow-diff-pills", "data-testid": "diff-pills" },
      el("span", { class: "diff-pill new", title: "New rows to insert" }, el("span", { class: "mark mark-new" }), `+${fmtCount(acc.new_rows)} new`),
      el("span", { class: "diff-pill unchanged", title: "Unchanged rows" }, el("span", { class: "mark mark-unchanged" }), `${fmtCount(acc.unchanged_rows)} unchanged`),
      el("span", { class: "diff-pill changed", title: "Changed rows" }, el("span", { class: "mark mark-changed" }), `~${fmtCount(acc.changed_rows)} changed`)
    );

    const liveFilledCount =
      d.mode === "live_sheet"
        ? (this.liveDraft || []).filter((r) => Object.values(r).some((v) => String(v ?? "").trim() !== "")).length
        : 0;
    const commitCount = d.mode === "live_sheet" ? liveFilledCount : (acc.new_rows || 0) + (acc.changed_rows || 0);
    const commitLabel = d.commit_label || (d.mode === "live_sheet" ? `Append ${commitCount} rows` : `Append ${commitCount} rows`);
    const canCommit = commitCount > 0 && (d.mode === "live_sheet" || (acc.errored_rows || 0) === 0);

    const commitBtn = el(
      "button",
      {
        class: "btn-primary",
        type: "button",
        "data-testid": "commit-btn",
        disabled: !canCommit,
        onclick: () => {
          if (d.mode === "live_sheet") {
            this.emit("commit", { mode: d.mode, rows: this._cleanLiveRows() });
          } else {
            this.emit("commit", { mode: d.mode });
          }
        },
      },
      svgIcon("M3 8.5 6.5 12 13 4.5", 13),
      commitLabel
    );

    const right = el("div", { class: "iflow-head-right" }, accPill, diffPills, commitBtn);
    this.headEl.replaceChildren(left, right);
  }

  // ==================== LANE 1: LEFT ====================

  renderLeftLane() {
    const d = this.data;
    const isLive = d.mode === "live_sheet";

    const headAction = isLive
      ? el(
          "button",
          {
            class: "btn-secondary",
            type: "button",
            "data-testid": "toggle-history",
            "aria-pressed": String(this.showHistory),
            onclick: () => {
              this.showHistory = !this.showHistory;
              this.emit("toggle_history", { show: this.showHistory });
              this.render();
            },
          },
          this.showHistory ? "Hide committed history" : "Show committed history"
        )
      : el(
          "button",
          {
            class: "btn-secondary",
            type: "button",
            "data-testid": "add-virtual-btn",
            onclick: () => {
              this.addingVirtual = !this.addingVirtual;
              this.renderLeftLane();
              this.scheduleWires();
            },
          },
          svgIcon("M8 3v10M3 8h10", 12),
          "Virtual"
        );

    const head = el(
      "div",
      { class: "lane-head" },
      el("span", { class: "lane-title", text: isLive ? "Sheet Columns" : "Source & Shaping" }),
      headAction
    );

    const body = el("div", {
      class: "lane-body",
      onscroll: () => this.scheduleWires(),
    });

    // Multi-Tab sheets selector
    if (d.mode === "multitab" && (d.sheets || []).length > 0) {
      const strip = el(
        "div",
        { class: "sheets-strip", "data-testid": "sheets-strip" },
        el("div", { class: "section-sub" }, el("span", { text: "Workbook Sheets" }), el("span", { class: "mono", text: `${d.sheets.length} tabs` }))
      );
      for (const sh of d.sheets) {
        strip.appendChild(
          el(
            "button",
            {
              class: "sheet-item",
              type: "button",
              "aria-selected": String(Boolean(sh.active)),
              "data-testid": `sheet-tab-${safeId(sh.name)}`,
              onclick: () => this.emit("select_sheet", { sheet: sh.name }),
            },
            el("span", { class: "status-badge" }, el("span", { class: `mark ${sh.matched ? "mark-new" : "mark-unchanged"}` }), sh.name),
            el("span", { class: "sheet-meta", text: `${sh.rows_count}r \u00d7 ${sh.cols_count}c` })
          )
        );
      }
      body.appendChild(strip);
    }

    // Visual Header & Data-Row mini-selector (Drop-to-Sync / Multi-Tab)
    if (!isLive && (d.raw_preview_rows || []).length > 0) {
      const picker = el("div", { class: "row-picker", "data-testid": "row-picker" });
      picker.appendChild(
        el(
          "div",
          { class: "row-picker-head" },
          el("span", { class: "section-sub", text: "Rows" }),
          el(
            "div",
            { class: "row-picker-btns" },
            el("button", {
              class: "row-mode-btn",
              type: "button",
              "aria-pressed": String(this.rowPickMode === "header"),
              "data-testid": "pick-header-mode",
              text: `Hdr R${d.header_row}`,
              onclick: () => {
                this.rowPickMode = "header";
                this.renderLeftLane();
                this.scheduleWires();
              },
            }),
            el("button", {
              class: "row-mode-btn",
              type: "button",
              "aria-pressed": String(this.rowPickMode === "data"),
              "data-testid": "pick-data-mode",
              text: `Data R${d.data_start_row}`,
              onclick: () => {
                this.rowPickMode = "data";
                this.renderLeftLane();
                this.scheduleWires();
              },
            })
          )
        )
      );

      const grid = el("div", { class: "row-picker-grid" });
      d.raw_preview_rows.slice(0, 12).forEach((cells, idx) => {
        const rowNum = idx + 1;
        const isHeader = rowNum === d.header_row;
        const isData = rowNum === d.data_start_row;
        const cls = `raw-row${isHeader ? " is-header" : ""}${isData ? " is-data" : ""}`;
        const rowEl = el(
          "div",
          {
            class: cls,
            role: "button",
            tabindex: "0",
            "data-testid": `raw-row-${rowNum}`,
            onclick: () => this._pickRawRow(rowNum),
            onkeydown: (e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                this._pickRawRow(rowNum);
              }
            },
          },
          el("span", { class: "raw-row-num", text: `R${rowNum}` }),
          isHeader ? el("span", { class: "raw-row-tag", text: "HDR" }) : null,
          isData ? el("span", { class: "raw-row-tag", text: "DATA" }) : null,
          el("span", { class: "raw-row-cells", text: (cells || []).map((c) => String(c ?? "")).join(" | ") })
        );
        grid.appendChild(rowEl);
      });
      picker.appendChild(grid);
      body.appendChild(picker);
    }

    // Inline + Virtual Column creator
    if (!isLive && this.addingVirtual) {
      const nameInput = el("input", { type: "text", placeholder: "Column name (e.g. campaign)", "data-testid": "virtual-name-input" });
      const valInput = el("input", { type: "text", placeholder: "Constant value (e.g. Winter 2026)", "data-testid": "virtual-value-input" });
      const form = el(
        "div",
        { class: "virtual-inline", "data-testid": "virtual-form" },
        el("div", { class: "section-sub", text: "New virtual column" }),
        nameInput,
        valInput,
        el(
          "div",
          { class: "virtual-inline-actions" },
          el("button", {
            class: "btn-secondary",
            type: "button",
            text: "Cancel",
            onclick: () => {
              this.addingVirtual = false;
              this.renderLeftLane();
              this.scheduleWires();
            },
          }),
          el("button", {
            class: "btn-primary",
            type: "button",
            "data-testid": "virtual-submit-btn",
            text: "Add",
            onclick: () => {
              const name = nameInput.value.trim();
              if (!name) return;
              this.addingVirtual = false;
              this.emit("add_step", { op: "virtual_column", params: { name, value: valInput.value } });
              this.renderLeftLane();
            },
          })
        )
      );
      body.appendChild(form);
    }

    // Source columns (or Live Sheet columns)
    const mappedSources = new Set((d.target_fields || []).map((f) => f.mapped_from).filter(Boolean));
    const list = el("div", { class: "source-list", "data-testid": "source-columns" });

    if (isLive) {
      const liveCols = d.live_columns || [];
      for (const lc of liveCols) {
        const isMapped = mappedSources.has(lc.key);
        const card = el(
          "div",
          {
            class: `col-card${isMapped ? " mapped" : ""}${this.wiringSource === lc.key ? " wiring-source" : ""}`,
            "data-testid": `source-col-${safeId(lc.key)}`,
          },
          el(
            "div",
            { class: "col-card-top" },
            el("span", { class: "col-name", text: lc.label }),
            el(
              "span",
              { class: "col-badges" },
              lc.required ? el("span", { class: "req-star", text: "*" }) : null,
              el("span", { class: "mini-tag", text: lc.value_type || "text" })
            )
          ),
          lc.options && lc.options.length
            ? el("div", { class: "col-samples" }, ...lc.options.slice(0, 2).map((o) => el("span", { class: "sample-chip", text: o })))
            : null,
          this._makeOutPort(lc.key, lc.label, isMapped)
        );
        list.appendChild(card);
      }
    } else {
      for (const col of d.source_columns || []) {
        const isMapped = mappedSources.has(col.id);
        const isWiring = this.wiringSource === col.id;
        const nullPct = Number(col.null_pct || 0);
        const card = el(
          "div",
          {
            class: `col-card${isMapped ? " mapped" : ""}${isWiring ? " wiring-source" : ""}`,
            "data-testid": `source-col-${safeId(col.id)}`,
            onmouseenter: () => {
              if (isMapped) {
                this.hoverWire = { from: col.id, to: null };
                this.drawWires();
              }
            },
            onmouseleave: () => {
              if (this.hoverWire?.from === col.id) {
                this.hoverWire = null;
                this.drawWires();
              }
            },
          },
          el(
            "div",
            { class: "col-card-top" },
            el("span", { class: "col-name", title: col.name, text: col.name }),
            el(
              "span",
              { class: "col-badges" },
              col.kind && col.kind !== "source"
                ? el("span", { class: `mini-tag kind-${col.kind}`, text: col.kind })
                : null,
              el("span", { class: "mini-tag", text: col.dtype || "text" }),
              nullPct > 0
                ? el("span", { class: `mini-tag${nullPct >= 10 ? " null-warn" : ""}`, text: `${Math.round(nullPct)}% null` })
                : null
            )
          ),
          col.banner ? el("div", { class: "col-banner", title: col.banner, text: col.banner }) : null,
          col.samples && col.samples.length
            ? el(
                "div",
                { class: "col-samples" },
                ...col.samples.slice(0, 2).map((s) => el("span", { class: "sample-chip", title: String(s), text: String(s) }))
              )
            : null,
          this._makeOutPort(col.id, col.name, isMapped)
        );
        list.appendChild(card);
      }
    }

    body.appendChild(list);
    this.leftLane.replaceChildren(head, body);
  }

  _pickRawRow(rowNum) {
    const d = this.data;
    let headerRow = d.header_row;
    let dataStartRow = d.data_start_row;
    if (this.rowPickMode === "header") {
      headerRow = rowNum;
      if (dataStartRow <= headerRow) dataStartRow = headerRow + 1;
    } else {
      dataStartRow = Math.max(rowNum, headerRow + 1);
    }
    this.emit("set_rows", { header_row: headerRow, data_start_row: dataStartRow });
  }

  _makeOutPort(colId, label, isMapped) {
    const isArmed = this.wiringSource === colId;
    return el("button", {
      class: `port port-out${isMapped ? " connected" : ""}${isArmed ? " armed" : ""}`,
      type: "button",
      "data-port-out": colId,
      "data-testid": `port-out-${safeId(colId)}`,
      "aria-label": `Connect column ${label}`,
      "aria-pressed": String(isArmed),
      title: `Wire ${label} to a target field`,
      onpointerdown: (e) => {
        if (e.button !== 0) return;
        this.wiringSource = colId;
        this.dragging = true;
        this.dragPos = this._relPoint(e.clientX, e.clientY);
        this.render();
      },
      onclick: (e) => {
        e.stopPropagation();
        if (this.dragging) return;
        this.wiringSource = this.wiringSource === colId ? null : colId;
        this.announce(this.wiringSource ? `Selected source ${label}. Choose a target field port to connect.` : "Wiring cancelled.");
        this.render();
      },
      onkeydown: (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          this.wiringSource = this.wiringSource === colId ? null : colId;
          this.announce(this.wiringSource ? `Selected source ${label}. Focus a target port and press Enter.` : "Wiring cancelled.");
          this.render();
        }
      },
    });
  }

  // ==================== LANE 2: CENTER (PIPELINE + GRID) ====================

  renderCenterLane() {
    const d = this.data;
    const pipeline = this._buildPipelineSection(d);
    const gridPane = d.mode === "live_sheet" ? this._buildLiveSheetPane(d) : this._buildPreviewPane(d);
    this.centerLane.replaceChildren(pipeline, gridPane);
  }

  _buildPipelineSection(d) {
    const steps = d.steps || [];
    const wrap = el("div", { class: "iflow-pipeline", "data-testid": "transform-pipeline" });

    const leftBar = el(
      "div",
      { class: "pipeline-bar-left" },
      el("span", { class: "lane-title", text: "Transform Pipeline" }),
      el("span", { class: "lane-meta", text: `${steps.length} ${steps.length === 1 ? "step" : "steps"}` }),
      this.wiringSource
        ? el("span", { class: "wiring-hint", "data-testid": "wiring-hint", text: `Wiring "${this.wiringSource}" \u2192 click target port (Esc cancels)` })
        : null
    );

    const addBtn = el(
      "button",
      {
        class: "btn-secondary",
        type: "button",
        "data-testid": "add-transform-btn",
        "aria-expanded": String(this.popoverOpen),
        onclick: (e) => {
          e.stopPropagation();
          this.popoverOpen = !this.popoverOpen;
          this.renderCenterLane();
          this.scheduleWires();
        },
      },
      svgIcon("M8 3v10M3 8h10", 12),
      "Add transform"
    );

    wrap.appendChild(el("div", { class: "pipeline-bar" }, leftBar, addBtn));

    // Categorized transform popover
    if (this.popoverOpen) {
      const pop = el("div", {
        class: "transform-popover",
        role: "menu",
        "data-testid": "transform-popover",
        onclick: (e) => e.stopPropagation(),
      });
      const firstCol = (d.source_columns || [])[0]?.name || "";
      for (const grp of TRANSFORM_GROUPS) {
        const gEl = el("div", { class: "tpop-group" }, el("div", { class: "tpop-title", text: grp.title }));
        for (const item of grp.items) {
          gEl.appendChild(
            el(
              "button",
              {
                class: "tpop-item",
                type: "button",
                role: "menuitem",
                "data-testid": `transform-opt-${item.op}`,
                onclick: () => {
                  const params = { ...item.defaults };
                  if ("col" in params && !params.col && firstCol) params.col = firstCol;
                  this.popoverOpen = false;
                  this.emit("add_step", { op: item.op, params });
                  this.renderCenterLane();
                  this.scheduleWires();
                },
              },
              el("span", { text: item.label }),
              el("span", { class: "tpop-op", text: item.op })
            )
          );
        }
        pop.appendChild(gEl);
      }
      wrap.appendChild(pop);
    }

    // Pipeline step cards
    const strip = el("div", { class: "pipeline-steps", "data-testid": "pipeline-steps" });
    if (steps.length === 0) {
      strip.appendChild(
        el("span", {
          class: "pipeline-empty",
          text: d.mode === "live_sheet"
            ? "Optional transforms apply before validation."
            : "No transforms yet. Add a step or wire source columns directly to target fields.",
        })
      );
    } else {
      steps.forEach((step, idx) => {
        const selected = this.selectedStepId === step.id;
        const card = el(
          "div",
          {
            class: "step-card",
            role: "button",
            tabindex: "0",
            "aria-selected": String(selected),
            "data-testid": `step-card-${safeId(step.id)}`,
            "data-step-op": step.op,
            onclick: () => {
              this.selectedStepId = selected ? null : step.id;
              this.renderCenterLane();
              this.scheduleWires();
            },
            onkeydown: (e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                this.selectedStepId = selected ? null : step.id;
                this.renderCenterLane();
                this.scheduleWires();
              }
            },
          },
          el("span", { class: "step-idx", text: String(idx + 1) }),
          el("span", { class: "step-label", text: step.label || step.op }),
          el(
            "span",
            { class: "step-stats" },
            `${fmtCount(step.input_rows)}\u2192${fmtCount(step.emitted_rows)}`,
            step.filtered_rows ? ` \u00b7 ${fmtCount(step.filtered_rows)}f` : "",
            step.errored_rows ? el("span", { class: "err-count", text: ` \u00b7 ${fmtCount(step.errored_rows)}e` }) : "",
            step.duration_ms !== undefined ? ` \u00b7 ${Number(step.duration_ms).toFixed(1)}ms` : ""
          ),
          el(
            "span",
            { class: "step-controls" },
            el("button", {
              class: "btn-ghost",
              type: "button",
              disabled: idx === 0,
              "aria-label": `Move ${step.label || step.op} up`,
              "data-testid": `step-up-${safeId(step.id)}`,
              onclick: (e) => {
                e.stopPropagation();
                this.emit("reorder_step", { step_id: step.id, direction: "up" });
              },
            }, svgIcon("M4 10l4-4 4 4", 12)),
            el("button", {
              class: "btn-ghost",
              type: "button",
              disabled: idx === steps.length - 1,
              "aria-label": `Move ${step.label || step.op} down`,
              "data-testid": `step-down-${safeId(step.id)}`,
              onclick: (e) => {
                e.stopPropagation();
                this.emit("reorder_step", { step_id: step.id, direction: "down" });
              },
            }, svgIcon("M4 6l4 4 4-4", 12)),
            el("button", {
              class: "btn-ghost",
              type: "button",
              "aria-label": `Remove ${step.label || step.op}`,
              "data-testid": `step-remove-${safeId(step.id)}`,
              onclick: (e) => {
                e.stopPropagation();
                if (this.selectedStepId === step.id) this.selectedStepId = null;
                this.emit("remove_step", { step_id: step.id });
              },
            }, svgIcon("M4 4l8 8M12 4l-8 8", 12))
          )
        );
        strip.appendChild(card);
      });
    }
    wrap.appendChild(strip);

    // Inline step parameter editor
    const activeStep = steps.find((s) => s.id === this.selectedStepId);
    if (activeStep) {
      wrap.appendChild(this._buildStepEditor(activeStep));
    }

    return wrap;
  }

  _buildStepEditor(step) {
    const params = { ...(step.params || {}) };
    const editor = el("div", { class: "step-editor", "data-testid": "step-editor" });
    const inputs = {};

    const row = el("div", { class: "step-editor-row" });
    if (step.op === "formula") {
      const outIn = el("input", {
        type: "text",
        value: params.output || "calc_col",
        "data-testid": "formula-output-input",
      });
      const exprIn = el("input", {
        type: "text",
        class: "expr-input",
        value: params.expression || "",
        placeholder: "(m1 - m0) * 1e6 / V",
        "data-testid": "formula-expr-input",
      });
      inputs.output = outIn;
      inputs.expression = exprIn;
      row.append(
        el("label", {}, "Output", outIn),
        el("label", {}, "Formula", exprIn)
      );
      const presets = el("div", { class: "formula-presets" }, el("span", { class: "lane-meta", text: "WRRF:" }));
      for (const p of FORMULA_PRESETS) {
        presets.appendChild(
          el("button", {
            class: "preset-chip",
            type: "button",
            "data-testid": `formula-preset-${safeId(p.name)}`,
            text: `${p.name} = ${p.expr}`,
            onclick: () => {
              outIn.value = p.output;
              exprIn.value = p.expr;
            },
          })
        );
      }
      editor.appendChild(presets);
    } else {
      const keys = Object.keys(params);
      if (keys.length === 0) {
        params.col = (this.data.source_columns || [])[0]?.name || "";
        keys.push("col");
      }
      for (const k of keys) {
        const inp = el("input", {
          type: "text",
          value: String(params[k] ?? ""),
          "data-testid": `step-param-${safeId(k)}`,
        });
        inputs[k] = inp;
        row.appendChild(el("label", {}, k, inp));
      }
    }

    const applyBtn = el("button", {
      class: "btn-primary",
      type: "button",
      "data-testid": "step-apply-btn",
      text: "Apply",
      onclick: () => {
        const updated = {};
        for (const [k, inp] of Object.entries(inputs)) updated[k] = inp.value;
        this.emit("update_step", { step_id: step.id, params: updated });
      },
    });
    row.appendChild(applyBtn);
    editor.appendChild(row);
    return editor;
  }

  _buildPreviewPane(d) {
    const pane = el("div", { class: "iflow-grid-pane", "data-testid": "preview-pane" });
    const allRows = d.preview_rows || [];
    const cols = d.preview_columns || [];
    const errCount = allRows.filter((r) => r.status === "error" || (r.errors && Object.keys(r.errors).length > 0)).length;

    const filtered = allRows.filter((r) => {
      if (this.statusFilter === "all") return true;
      if (this.statusFilter === "error") return r.status === "error" || (r.errors && Object.keys(r.errors).length > 0);
      return r.status === this.statusFilter;
    });

    const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
    if (this.page >= totalPages) this.page = totalPages - 1;
    const start = this.page * PAGE_SIZE;
    const slice = filtered.slice(start, start + PAGE_SIZE);

    const makeFilter = (id, label, extraCls = "") =>
      el("button", {
        class: `filter-pill${extraCls}`,
        type: "button",
        "aria-pressed": String(this.statusFilter === id),
        "data-testid": `filter-${id}-btn`,
        text: label,
        onclick: () => {
          this.statusFilter = id;
          this.page = 0;
          this.renderCenterLane();
        },
      });

    const barLeft = el(
      "div",
      { class: "grid-bar-left" },
      el("span", { class: "lane-title", text: "Transformed Preview" }),
      el("span", { class: "lane-meta", text: `${filtered.length} rows` })
    );

    const barRight = el(
      "div",
      { class: "grid-bar-right" },
      makeFilter("all", "All"),
      makeFilter("new", "New"),
      makeFilter("changed", "Changed"),
      makeFilter("error", `Errors (${errCount})`, errCount > 0 ? " has-errors" : "")
    );

    if (totalPages > 1) {
      barRight.append(
        el("button", {
          class: "btn-secondary",
          type: "button",
          disabled: this.page === 0,
          text: "Prev",
          onclick: () => {
            this.page = Math.max(0, this.page - 1);
            this.renderCenterLane();
          },
        }),
        el("span", { class: "lane-meta", text: `${this.page + 1}/${totalPages}` }),
        el("button", {
          class: "btn-secondary",
          type: "button",
          disabled: this.page >= totalPages - 1,
          text: "Next",
          onclick: () => {
            this.page = Math.min(totalPages - 1, this.page + 1);
            this.renderCenterLane();
          },
        })
      );
    }

    pane.appendChild(el("div", { class: "grid-bar" }, barLeft, barRight));

    const wrap = el("div", { class: "grid-wrap" });
    const table = el("table", { class: "data-grid", "data-testid": "preview-table" });
    const thead = el("thead");
    const hrow = el(
      "tr",
      {},
      el("th", { text: "#" }),
      el("th", { text: "Status" }),
      ...cols.map((c) => el("th", { text: c }))
    );
    thead.appendChild(hrow);

    const tbody = el("tbody");
    const statusLabels = { new: "New", unchanged: "Same", changed: "Mod", error: "Err", committed: "Saved" };

    for (const row of slice) {
      const tr = el("tr", {
        "data-testid": `preview-row-${row.row_idx}`,
        "data-status": row.status || "new",
      });
      tr.appendChild(el("td", { class: "cell-num", text: String(row.row_idx) }));
      const stKey = row.status || "new";
      tr.appendChild(
        el(
          "td",
          {},
          el(
            "span",
            { class: `status-badge st-${stKey}` },
            el("span", { class: `mark mark-${stKey}` }),
            statusLabels[stKey] || stKey
          )
        )
      );

      for (const col of cols) {
        const rawVal = row.values?.[col];
        const displayVal = rawVal === undefined || rawVal === null ? "" : String(rawVal);
        const errMsg = row.errors?.[col];
        const isEditing = this.editingCell && this.editingCell.rowIdx === row.row_idx && this.editingCell.col === col;

        const td = el("td", {
          class: `cell-editable${errMsg ? " cell-error" : ""}`,
          title: errMsg || "Click to edit cell",
          "data-testid": `cell-${row.row_idx}-${safeId(col)}`,
          tabindex: "0",
        });

        if (isEditing) {
          const inp = el("input", {
            class: "cell-input",
            type: "text",
            value: displayVal,
            "data-testid": "cell-editor-input",
            "aria-label": `Edit row ${row.row_idx} ${col}`,
          });
          let settled = false;
          const finish = (commit) => {
            if (settled) return;
            settled = true;
            const nextVal = inp.value;
            this.editingCell = null;
            if (commit && nextVal !== displayVal) {
              // Immediate local DOM feedback + verbatim propagation to Python (F47)
              row.values = { ...(row.values || {}), [col]: nextVal };
              this.emit("cell_edit", { row_idx: row.row_idx, col, value: nextVal });
            }
            this.renderCenterLane();
          };
          inp.addEventListener("keydown", (e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              finish(true);
            } else if (e.key === "Escape") {
              e.preventDefault();
              finish(false);
            } else if (e.key === "Tab") {
              finish(true);
            }
          });
          inp.addEventListener("blur", () => finish(true));
          td.appendChild(inp);
          queueMicrotask(() => {
            inp.focus();
            inp.select();
          });
        } else {
          td.textContent = displayVal;
          const startEdit = () => {
            this.editingCell = { rowIdx: row.row_idx, col };
            this.renderCenterLane();
          };
          td.addEventListener("click", startEdit);
          td.addEventListener("keydown", (e) => {
            if (e.key === "Enter" || e.key === "F2") {
              e.preventDefault();
              startEdit();
            }
          });
        }
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    }

    table.append(thead, tbody);
    wrap.appendChild(table);
    pane.appendChild(wrap);
    return pane;
  }

  _cleanLiveRows() {
    return (this.liveDraft || []).map((r) => ({ ...r }));
  }

  _buildLiveSheetPane(d) {
    const pane = el("div", { class: "iflow-grid-pane", "data-testid": "live-sheet-pane" });
    const cols = d.live_columns || [];
    const committed = d.committed_rows || [];
    const rows = this.liveDraft || [];

    const bar = el(
      "div",
      { class: "grid-bar" },
      el(
        "div",
        { class: "grid-bar-left" },
        el("span", { class: "lane-title", text: "Live Entry Sheet" }),
        el("span", {
          class: "lane-meta",
          text: `${rows.length} editable${this.showHistory ? ` \u00b7 ${committed.length} committed` : ""}`,
        })
      ),
      el(
        "div",
        { class: "grid-bar-right" },
        el("span", { class: "lane-meta", text: "Tab / Enter to navigate" }),
        el(
          "button",
          {
            class: "btn-secondary",
            type: "button",
            "data-testid": "live-add-row-btn",
            onclick: () => {
              this.liveDraft.push(this._blankLiveRow(cols));
              this.emit("live_rows_change", { rows: this._cleanLiveRows() });
              this.render();
            },
          },
          svgIcon("M8 3v10M3 8h10", 12),
          "Add row"
        )
      )
    );
    pane.appendChild(bar);

    const wrap = el("div", { class: "grid-wrap" });
    const table = el("table", { class: "data-grid", "data-testid": "live-sheet-table" });
    const thead = el(
      "thead",
      {},
      el(
        "tr",
        {},
        el("th", { text: "#" }),
        el("th", { text: "State" }),
        ...cols.map((c) =>
          el("th", {}, c.label, c.required ? el("span", { class: "req-star", text: " *" }) : null)
        )
      )
    );

    const tbody = el("tbody");

    // Optional read-only committed history above editable rows
    if (this.showHistory && committed.length > 0) {
      tbody.appendChild(
        el(
          "tr",
          { class: "row-divider", "data-testid": "committed-history-divider" },
          el("td", { colspan: String(cols.length + 2), text: `Committed history (${committed.length} read-only)` })
        )
      );
      for (const crow of committed) {
        tbody.appendChild(
          el(
            "tr",
            { class: "row-committed", "data-testid": `committed-row-${crow.row_idx}` },
            el("td", { class: "cell-num", text: String(crow.row_idx) }),
            el("td", {}, el("span", { class: "status-badge st-committed" }, el("span", { class: "mark mark-committed" }), "Saved")),
            ...cols.map((c) => el("td", { class: "mono", text: String(crow.values?.[c.key] ?? "") }))
          )
        );
      }
      tbody.appendChild(
        el(
          "tr",
          { class: "row-divider" },
          el("td", { colspan: String(cols.length + 2), text: "New rows (editable)" })
        )
      );
    }

    rows.forEach((row, rIdx) => {
      const hasAnyValue = Object.values(row).some((v) => String(v ?? "").trim() !== "");
      const tr = el("tr", { "data-testid": `live-row-${rIdx}` });
      tr.appendChild(el("td", { class: "cell-num", text: String(rIdx + 1) }));
      tr.appendChild(
        el(
          "td",
          {},
          el(
            "span",
            { class: `status-badge ${hasAnyValue ? "st-new" : "st-unchanged"}` },
            el("span", { class: `mark ${hasAnyValue ? "mark-new" : "mark-unchanged"}` }),
            hasAnyValue ? "New" : "Blank"
          )
        )
      );

      cols.forEach((col, cIdx) => {
        const val = String(row[col.key] ?? "");
        const missingReq = hasAnyValue && col.required && val.trim() === "";
        let ctrl;
        if (Array.isArray(col.options) && col.options.length > 0) {
          ctrl = el(
            "select",
            {
              class: "live-select",
              "data-testid": `live-cell-${rIdx}-${safeId(col.key)}`,
              "data-live-r": String(rIdx),
              "data-live-c": String(cIdx),
              "aria-label": `${col.label} row ${rIdx + 1}`,
              "aria-invalid": missingReq ? "true" : undefined,
            },
            el("option", { value: "", text: "" }),
            ...col.options.map((opt) => el("option", { value: opt, text: opt, selected: opt === val }))
          );
        } else {
          ctrl = el("input", {
            class: "live-input",
            type: "text",
            value: val,
            placeholder: col.required ? "Required" : "",
            "data-testid": `live-cell-${rIdx}-${safeId(col.key)}`,
            "data-live-r": String(rIdx),
            "data-live-c": String(cIdx),
            "aria-label": `${col.label} row ${rIdx + 1}`,
            "aria-invalid": missingReq ? "true" : undefined,
          });
        }

        const syncRow = () => {
          row[col.key] = ctrl.value;
          this.emit("live_rows_change", { rows: this._cleanLiveRows() });
          this.renderHeader();
        };

        ctrl.addEventListener("change", syncRow);
        ctrl.addEventListener("keydown", (e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            row[col.key] = ctrl.value;
            if (rIdx === rows.length - 1) {
              this.liveDraft.push(this._blankLiveRow(cols));
            }
            this.emit("live_rows_change", { rows: this._cleanLiveRows() });
            this.render();
            queueMicrotask(() => {
              const next = this.centerLane.querySelector(`[data-live-r="${rIdx + 1}"][data-live-c="${cIdx}"]`);
              next?.focus();
            });
          }
        });
        tr.appendChild(el("td", {}, ctrl));
      });
      tbody.appendChild(tr);
    });

    table.append(thead, tbody);
    wrap.appendChild(table);
    pane.appendChild(wrap);
    return pane;
  }

  // ==================== LANE 3: RIGHT (TARGET SCHEMA & ENTITIES) ====================

  renderRightLane() {
    const d = this.data;
    const fields = d.target_fields || [];
    const reqFields = fields.filter((f) => f.required);
    const reqSatisfied = reqFields.filter((f) => f.mapped_from || (f.constant_value && String(f.constant_value).trim() !== "")).length;

    const head = el(
      "div",
      { class: "lane-head" },
      el("span", { class: "lane-title", text: "Target Schema" }),
      el("span", { class: "lane-meta", "data-testid": "req-progress", text: `${reqSatisfied}/${reqFields.length} req` })
    );

    const body = el("div", {
      class: "lane-body",
      onscroll: () => this.scheduleWires(),
    });

    // Preserve group ordering
    const groupOrder = [];
    const byGroup = new Map();
    for (const f of fields) {
      const g = f.group || "Fields";
      if (!byGroup.has(g)) {
        groupOrder.push(g);
        byGroup.set(g, []);
      }
      byGroup.get(g).push(f);
    }

    const colNameById = new Map((d.source_columns || []).map((c) => [c.id, c.name]));

    for (const gName of groupOrder) {
      const grpEl = el("div", { class: "target-group" }, el("div", { class: "target-group-title", text: gName }));
      for (const f of byGroup.get(gName)) {
        const isMapped = Boolean(f.mapped_from);
        const hasConst = f.constant_value !== undefined && f.constant_value !== null && String(f.constant_value).trim() !== "";
        const satisfied = isMapped || hasConst;
        const missingReq = f.required && !satisfied;

        const inPort = el("button", {
          class: `port port-in${isMapped ? " connected" : ""}${this.wiringSource ? " target-ready" : ""}`,
          type: "button",
          "data-port-in": f.key,
          "data-testid": `port-in-${safeId(f.key)}`,
          "aria-label": `Connect to ${f.label}`,
          title: this.wiringSource ? `Connect "${this.wiringSource}" to ${f.label}` : `Target port for ${f.label}`,
          onclick: (e) => {
            e.stopPropagation();
            this._connectToTarget(f.key, f.label);
          },
          onkeydown: (e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              this._connectToTarget(f.key, f.label);
            }
          },
        });

        const helpBtn = f.help
          ? el(
              "button",
              {
                class: "help-btn",
                type: "button",
                "data-testid": `help-${safeId(f.key)}`,
                "aria-label": `Help for ${f.label}`,
              },
              "?",
              el("span", { class: "help-tip", role: "tooltip" }, f.help, f.ref ? el("span", { class: "help-ref", text: f.ref }) : null)
            )
          : null;

        let mappingBody;
        if (isMapped) {
          const srcName = colNameById.get(f.mapped_from) || f.mapped_from;
          mappingBody = el(
            "div",
            { class: "mapped-chip", "data-testid": `mapped-chip-${safeId(f.key)}` },
            el("span", { class: "mapped-chip-name", title: srcName, text: srcName }),
            el("button", {
              class: "chip-x",
              type: "button",
              "data-testid": `disconnect-${safeId(f.key)}`,
              "aria-label": `Disconnect ${f.label}`,
              onclick: () => this.emit("disconnect", { target_key: f.key }),
            }, svgIcon("M4 4l8 8M12 4l-8 8", 11))
          );
        } else {
          const constInput = el("input", {
            class: "const-input",
            type: "text",
            value: f.constant_value ?? "",
            placeholder: "Wire a column or enter constant",
            "data-testid": `constant-${safeId(f.key)}`,
            "aria-label": `Constant value for ${f.label}`,
          });
          const commitConst = () => {
            if (constInput.value !== String(f.constant_value ?? "")) {
              this.emit("set_constant", { target_key: f.key, value: constInput.value });
            }
          };
          constInput.addEventListener("change", commitConst);
          constInput.addEventListener("keydown", (e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              commitConst();
            }
          });
          mappingBody = constInput;
        }

        const card = el(
          "div",
          {
            class: `target-card${isMapped ? " mapped" : ""}${missingReq ? " missing-req" : ""}`,
            "data-testid": `target-field-${safeId(f.key)}`,
            onmouseenter: () => {
              if (isMapped) {
                this.hoverWire = { from: f.mapped_from, to: f.key };
                this.drawWires();
              }
            },
            onmouseleave: () => {
              if (this.hoverWire?.to === f.key) {
                this.hoverWire = null;
                this.drawWires();
              }
            },
          },
          inPort,
          el(
            "div",
            { class: "target-top" },
            el(
              "span",
              { class: "target-label-wrap" },
              el("span", { class: "target-label", title: f.label, text: f.label }),
              f.required ? el("span", { class: `req-star${satisfied ? " satisfied" : ""}`, text: "*" }) : null
            ),
            el(
              "span",
              { class: "target-meta" },
              el("span", { class: "mini-tag", text: f.fk_table ? "fk" : f.value_type || "text" }),
              helpBtn
            )
          ),
          mappingBody
        );
        grpEl.appendChild(card);
      }
      body.appendChild(grpEl);
    }

    // Missing Entity Resolution Panel (#65)
    const unresolved = d.unresolved_entities || [];
    if (unresolved.length > 0) {
      const panel = el(
        "div",
        { class: "entity-panel", "data-testid": "entity-resolution-panel" },
        el(
          "div",
          { class: "entity-panel-head" },
          el("span", { text: "Unresolved Entities" }),
          el("span", { class: "mono", text: String(unresolved.length) })
        )
      );
      for (const ent of unresolved) {
        panel.appendChild(
          el(
            "div",
            { class: "entity-row", "data-testid": `entity-row-${safeId(ent.table)}-${safeId(ent.raw_value)}` },
            el(
              "div",
              { class: "entity-row-top" },
              el("span", { class: "entity-raw", text: ent.raw_value }),
              el("span", { class: "mini-tag", text: `${ent.table} \u00b7 ${ent.count}r` })
            ),
            ent.suggestion
              ? el("div", { class: "entity-suggest", text: `Suggested: ${ent.suggestion}` })
              : null,
            el(
              "div",
              { class: "entity-actions" },
              el("button", {
                class: "btn-secondary",
                type: "button",
                "data-testid": `resolve-map-${safeId(ent.table)}-${safeId(ent.raw_value)}`,
                text: ent.suggestion ? `Map \u2192 ${ent.suggestion}` : "Map",
                onclick: () =>
                  this.emit("resolve_entity", {
                    table: ent.table,
                    raw_value: ent.raw_value,
                    action: "map",
                    target_id: ent.suggestion_id ?? null,
                  }),
              }),
              el("button", {
                class: "btn-secondary",
                type: "button",
                "data-testid": `resolve-create-${safeId(ent.table)}-${safeId(ent.raw_value)}`,
                text: "+ Create",
                onclick: () =>
                  this.emit("resolve_entity", {
                    table: ent.table,
                    raw_value: ent.raw_value,
                    action: "create",
                    target_id: null,
                  }),
              })
            )
          )
        );
      }
      body.appendChild(panel);
    } else {
      body.appendChild(
        el(
          "div",
          { class: "entity-panel all-ok", "data-testid": "entity-resolution-panel" },
          el("span", { class: "mark mark-new" }),
          "All referenced entities resolved"
        )
      );
    }

    this.rightLane.replaceChildren(head, body);
  }

  _connectToTarget(targetKey, targetLabel) {
    if (!this.wiringSource) return;
    const src = this.wiringSource;
    this.wiringSource = null;
    this.dragging = false;
    this.dragPos = null;
    this.announce(`Connected ${src} to ${targetLabel}.`);
    this.emit("connect", { source_col: src, target_key: targetKey });
    this.render();
  }

  // ==================== POINTER DRAG & KEYBOARD ====================

  _relPoint(clientX, clientY) {
    const r = this.mainEl.getBoundingClientRect();
    return { x: clientX - r.left, y: clientY - r.top };
  }

  _handlePointerMove(e) {
    if (!this.dragging || !this.wiringSource) return;
    this.dragPos = this._relPoint(e.clientX, e.clientY);
    this.scheduleWires();
  }

  _handlePointerUp(e) {
    if (!this.dragging) return;
    const src = this.wiringSource;
    const hit = this.root.getRootNode().elementFromPoint?.(e.clientX, e.clientY);
    const inPort = hit?.closest?.("[data-port-in]");
    const targetCard = hit?.closest?.(".target-card");
    const targetPort = inPort || targetCard?.querySelector?.("[data-port-in]");
    const startPort = hit?.closest?.("[data-port-out]");

    this.dragging = false;
    this.dragPos = null;

    if (targetPort && src) {
      const key = targetPort.dataset.portIn;
      this.wiringSource = null;
      this.emit("connect", { source_col: src, target_key: key });
      this.render();
      return;
    }

    // If user simply clicked the out port (released on the same out port), keep armed for click-to-wire
    if (startPort && startPort.dataset.portOut === src) {
      this.scheduleWires();
      return;
    }

    // Released on empty space after dragging
    this.scheduleWires();
  }

  _handleKeyDown(e) {
    if (e.key === "Escape") {
      let changed = false;
      if (this.wiringSource) {
        this.wiringSource = null;
        this.dragging = false;
        this.dragPos = null;
        this.announce("Wiring cancelled.");
        changed = true;
      }
      if (this.popoverOpen) {
        this.popoverOpen = false;
        changed = true;
      }
      if (changed) this.render();
    }
  }

  _handleOutsideClick() {
    if (this.popoverOpen) {
      this.popoverOpen = false;
      this.renderCenterLane();
    }
  }

  // ==================== SVG BEZIER WIRES ====================

  scheduleWires() {
    if (this._wireRaf) cancelAnimationFrame(this._wireRaf);
    this._wireRaf = requestAnimationFrame(() => {
      this._wireRaf = 0;
      this.drawWires();
    });
  }

  drawWires() {
    const svg = this.wiresSvg;
    svg.replaceChildren();
    if (!this.data) return;

    const mainRect = this.mainEl.getBoundingClientRect();
    if (mainRect.width <= 0 || mainRect.height <= 0) return;
    svg.setAttribute("viewBox", `0 0 ${mainRect.width} ${mainRect.height}`);

    const leftBody = this.leftLane.querySelector(".lane-body");
    const rightBody = this.rightLane.querySelector(".lane-body");
    const leftClip = leftBody ? leftBody.getBoundingClientRect() : mainRect;
    const rightClip = rightBody ? rightBody.getBoundingClientRect() : mainRect;

    const clampY = (y, clip) => {
      const lo = clip.top - mainRect.top + 4;
      const hi = clip.bottom - mainRect.top - 4;
      return Math.max(lo, Math.min(hi, y));
    };

    const portCenter = (node, clip) => {
      const r = node.getBoundingClientRect();
      return {
        x: r.left + r.width / 2 - mainRect.left,
        y: clampY(r.top + r.height / 2 - mainRect.top, clip),
      };
    };

    const fields = this.data.target_fields || [];
    for (const f of fields) {
      if (!f.mapped_from) continue;
      const outEl = this.leftLane.querySelector(`[data-port-out="${CSS.escape(f.mapped_from)}"]`);
      const inEl = this.rightLane.querySelector(`[data-port-in="${CSS.escape(f.key)}"]`);
      if (!outEl || !inEl) continue;

      const p1 = portCenter(outEl, leftClip);
      const p2 = portCenter(inEl, rightClip);
      const dx = Math.max(60, Math.abs(p2.x - p1.x) * 0.42);
      const dStr = `M ${p1.x.toFixed(1)} ${p1.y.toFixed(1)} C ${(p1.x + dx).toFixed(1)} ${p1.y.toFixed(1)}, ${(p2.x - dx).toFixed(1)} ${p2.y.toFixed(1)}, ${p2.x.toFixed(1)} ${p2.y.toFixed(1)}`;

      const isHi =
        (this.hoverWire && (this.hoverWire.from === f.mapped_from || this.hoverWire.to === f.key)) ||
        this.wiringSource === f.mapped_from;

      const path = document.createElementNS(SVG_NS, "path");
      path.setAttribute("d", dStr);
      path.setAttribute("class", `iflow-wire${isHi ? " highlighted" : ""}`);
      path.setAttribute("data-wire-from", f.mapped_from);
      path.setAttribute("data-wire-to", f.key);
      path.setAttribute("data-testid", `wire-${safeId(f.mapped_from)}-${safeId(f.key)}`);
      svg.appendChild(path);

      for (const pt of [p1, p2]) {
        const dot = document.createElementNS(SVG_NS, "circle");
        dot.setAttribute("cx", pt.x.toFixed(1));
        dot.setAttribute("cy", pt.y.toFixed(1));
        dot.setAttribute("r", "3");
        dot.setAttribute("class", "iflow-wire-dot");
        svg.appendChild(dot);
      }
    }

    // Live drag wire preview
    if (this.dragging && this.wiringSource && this.dragPos) {
      const outEl = this.leftLane.querySelector(`[data-port-out="${CSS.escape(this.wiringSource)}"]`);
      if (outEl) {
        const p1 = portCenter(outEl, leftClip);
        const p2 = this.dragPos;
        const dx = Math.max(48, Math.abs(p2.x - p1.x) * 0.42);
        const draft = document.createElementNS(SVG_NS, "path");
        draft.setAttribute(
          "d",
          `M ${p1.x.toFixed(1)} ${p1.y.toFixed(1)} C ${(p1.x + dx).toFixed(1)} ${p1.y.toFixed(1)}, ${(p2.x - dx).toFixed(1)} ${p2.y.toFixed(1)}, ${p2.x.toFixed(1)} ${p2.y.toFixed(1)}`
        );
        draft.setAttribute("class", "iflow-wire-draft");
        draft.setAttribute("data-testid", "wire-draft");
        svg.appendChild(draft);
      }
    }
  }
}

export default function (component) {
  const mount = component.parentElement.querySelector(".iflow-mount");
  const surface = (mount.__importFlow ??= new FlowSurface(mount));
  window.__importFlow = surface;
  surface.update(component);
  return () =>
    setTimeout(() => {
      if (mount.isConnected) return;
      surface.destroy();
      if (window.__importFlow === surface) window.__importFlow = null;
    }, 0);
}
