// Import Data — Progressive 4-Step Import Workbench (vendored st.components.v2).
// Zero CDN requests, zero SVG wires, DESIGN.md light quiet work surface.

const TARGET_NOUNS = {
  lab: "lab measurements",
  sensor: "sensor readings",
  event: "events",
  calibration: "calibration readings",
};

const TRANSFORM_GROUPS = [
  {
    group: "Dates & timezones",
    items: [
      { op: "parse_datetime", label: "Parse date & timezone", desc: "Convert local dates to UTC" },
      { op: "combine_datetime", label: "Combine date + time", desc: "Join separate Date and Time columns" },
      { op: "midpoint", label: "Composite midpoint", desc: "Midpoint between start and end time" },
      { op: "date_diff", label: "Date difference", desc: "Duration between two timestamps" },
      { op: "row_delta_t", label: "Row time interval", desc: "Elapsed time between consecutive rows" },
    ],
  },
  {
    group: "Numbers & sentinels",
    items: [
      { op: "parse_sentinel", label: "Handle <LOD / ND sentinels", desc: "Convert <0.5 or ND to value + flag" },
      { op: "parse_number", label: "Parse number (decimal comma)", desc: "Convert 12,4 or text numbers to float" },
      { op: "replicate_agg", label: "Aggregate replicates", desc: "Compute mean, SD, and CV% across columns" },
      { op: "window_lag", label: "Row lag / diff", desc: "Difference from previous row" },
      { op: "formula", label: "Formula", desc: "Compute a new column safely" },
    ],
  },
  {
    group: "Rows & reshaping",
    items: [
      { op: "filter", label: "Filter rows", desc: "Remove blank, summary, or unmatched rows" },
      { op: "unpivot", label: "Unpivot wide columns", desc: "Turn many analyte columns into long rows" },
      { op: "fill_down", label: "Fill down merged cells", desc: "Carry values down blank merged cells" },
      { op: "virtual_column", label: "Add constant / virtual column", desc: "Stamp a fixed value, sheet name, or file name" },
    ],
  },
  {
    group: "Text cleanup",
    items: [
      { op: "clean_text", label: "Clean text", desc: "Trim whitespace, normalize case, strip accents" },
      { op: "find_replace", label: "Find & replace", desc: "Substitute text or regex patterns" },
      { op: "split", label: "Split column", desc: "Divide one column by a delimiter" },
      { op: "regex_extract", label: "Extract with regex", desc: "Pull a capture group into a new column" },
      { op: "conditional_map", label: "Map values", desc: "Translate raw codes to clean labels" },
    ],
  },
];

const COL_QUICK_OPS = [
  "parse_datetime",
  "parse_sentinel",
  "filter",
  "parse_number",
  "clean_text",
  "find_replace",
  "split",
  "fill_down",
  "unpivot",
];

const OP_FIELDS = {
  filter: [
    { key: "col", label: "Column", type: "col" },
    {
      key: "operator",
      label: "Keep rows where",
      type: "select",
      options: [
        ["not_null", "Column is not blank"],
        ["not_error", "No spreadsheet error (#N/A, #DIV/0!)"],
        ["summary", "Drop summary / total rows"],
        ["gt", "Greater than value"],
        ["gte", "Greater than or equal"],
        ["lt", "Less than value"],
        ["lte", "Less than or equal"],
      ],
    },
    { key: "value", label: "Comparison value (optional)", type: "text", placeholder: "e.g. 0 or 2022-01-01" },
  ],
  parse_sentinel: [
    { key: "col", label: "Column", type: "col" },
    {
      key: "multiplier",
      label: "Below-LOD substitution",
      type: "select",
      options: [
        ["0.5", "Half detection limit (0.5 × LOD)"],
        ["0", "Zero (0)"],
        ["1", "Detection limit (1 × LOD)"],
      ],
    },
    { key: "flag_code", label: "Quality flag label", type: "text", placeholder: "BelowLOD" },
  ],
  parse_datetime: [
    { key: "col", label: "Date column", type: "col" },
    { key: "timezone", label: "Source timezone", type: "text", placeholder: "America/Toronto" },
    { key: "format", label: "Format (blank = auto)", type: "text", placeholder: "auto" },
    {
      key: "dayfirst",
      label: "Dates like 03/04/2025",
      type: "select",
      options: [["true", "Day first (3 April)"], ["false", "Month first (4 March)"]],
    },
  ],
  combine_datetime: [
    { key: "date_col", label: "Date column", type: "col" },
    { key: "time_col", label: "Time column", type: "col" },
    { key: "output", label: "New column name", type: "text", placeholder: "timestamp" },
    {
      key: "dayfirst",
      label: "Dates like 03/04/2025",
      type: "select",
      options: [["true", "Day first (3 April)"], ["false", "Month first (4 March)"]],
    },
  ],
  midpoint: [
    { key: "start_col", label: "Start datetime column", type: "col" },
    { key: "end_col", label: "End datetime column", type: "col" },
    { key: "output", label: "New column name", type: "text", placeholder: "midpoint_ts" },
  ],
  date_diff: [
    { key: "start_col", label: "Start column", type: "col" },
    { key: "end_col", label: "End column", type: "col" },
    { key: "unit", label: "Unit", type: "select", options: [["minutes", "Minutes"], ["hours", "Hours"], ["seconds", "Seconds"], ["days", "Days"]] },
    { key: "output", label: "New column name", type: "text", placeholder: "duration_min" },
  ],
  row_delta_t: [
    { key: "col", label: "Datetime column", type: "col" },
    { key: "unit", label: "Unit", type: "select", options: [["seconds", "Seconds"], ["minutes", "Minutes"], ["hours", "Hours"]] },
    { key: "output", label: "New column name", type: "text", placeholder: "delta_t" },
  ],
  parse_number: [
    { key: "col", label: "Column", type: "col" },
    { key: "decimal", label: "Decimal separator", type: "select", options: [[",", "Comma (12,5)"], [".", "Dot (12.5)"]] },
  ],
  fill_down: [{ key: "col", label: "Columns (comma-separated)", type: "text", placeholder: "Date, Station" }],
  unpivot: [
    { key: "id_cols", label: "Keep columns (comma-separated)", type: "text", placeholder: "Date, Station" },
    { key: "value_cols", label: "Wide analyte columns (comma-separated)", type: "text", placeholder: "TSS, COD, NH4" },
    { key: "var_name", label: "Parameter column name", type: "text", placeholder: "parameter" },
    { key: "value_name", label: "Value column name", type: "text", placeholder: "value" },
  ],
  virtual_column: [
    { key: "name", label: "New column name", type: "text", placeholder: "station" },
    { key: "value", label: "Value (or {{sheet_name}} / {{file_name}})", type: "text", placeholder: "Influent" },
  ],
  clean_text: [
    { key: "col", label: "Column", type: "col" },
    { key: "case", label: "Case", type: "select", options: [["none", "Keep case"], ["lower", "lowercase"], ["upper", "UPPERCASE"], ["title", "Title Case"]] },
  ],
  find_replace: [
    { key: "col", label: "Column", type: "col" },
    { key: "find", label: "Find", type: "text", placeholder: "old text" },
    { key: "replace", label: "Replace with", type: "text", placeholder: "new text" },
  ],
  split: [
    { key: "col", label: "Column", type: "col" },
    { key: "delimiter", label: "Delimiter", type: "text", placeholder: "_" },
    { key: "into", label: "Output columns (comma-separated)", type: "text", placeholder: "part_1, part_2" },
  ],
  regex_extract: [
    { key: "col", label: "Column", type: "col" },
    { key: "pattern", label: "Regex with capture group", type: "text", placeholder: "([A-Z0-9]+)" },
    { key: "output", label: "Output column name", type: "text", placeholder: "extracted" },
  ],
  conditional_map: [
    { key: "col", label: "Column", type: "col" },
    { key: "match", label: "Raw value", type: "text", placeholder: "Effl-Weir" },
    { key: "output", label: "Mapped label", type: "text", placeholder: "Effluent" },
  ],
  replicate_agg: [
    { key: "value_col", label: "Replicate columns (comma-separated)", type: "text", placeholder: "TSS_1, TSS_2" },
    { key: "metrics", label: "Metrics", type: "text", placeholder: "mean,std,cv_pct" },
    { key: "prefix", label: "Output prefix", type: "text", placeholder: "rep" },
  ],
  window_lag: [
    { key: "col", label: "Column", type: "col" },
    { key: "mode", label: "Operation", type: "select", options: [["diff", "Difference from previous"], ["lag", "Previous value"], ["pct_change", "Percent change"]] },
    { key: "lag", label: "Periods", type: "text", placeholder: "1" },
  ],
  formula: [
    { key: "output", label: "New column name", type: "text", placeholder: "TSS_calc" },
    { key: "expression", label: "Expression (column names + math)", type: "text", placeholder: "TSS_mgL * 1.0" },
  ],
};

function defaultParamsFor(op, col, allCols, timezone) {
  const c = col || (allCols && allCols[0]) || "";
  switch (op) {
    case "filter":
      return { col: c, operator: "not_null", value: "" };
    case "parse_sentinel":
      return { col: c, multiplier: "0.5", flag_code: "BelowLOD" };
    case "parse_datetime":
      return { col: c, timezone, format: "" };
    case "combine_datetime":
      return { date_col: c, time_col: (allCols && allCols[1]) || c, output: "timestamp" };
    case "midpoint":
      return { start_col: c, end_col: (allCols && allCols[1]) || c, output: "midpoint_ts" };
    case "date_diff":
      return { start_col: c, end_col: (allCols && allCols[1]) || c, unit: "minutes", output: "duration_min" };
    case "row_delta_t":
      return { col: c, unit: "seconds", output: "delta_t" };
    case "parse_number":
      return { col: c, decimal: "," };
    case "fill_down":
      return { col: c };
    case "unpivot":
      return { id_cols: (allCols && allCols[0]) || "", value_cols: c, var_name: "parameter", value_name: "value" };
    case "virtual_column":
      return { name: "virtual_col", value: "{{sheet_name}}" };
    case "clean_text":
      return { col: c, case: "none" };
    case "find_replace":
      return { col: c, find: "", replace: "" };
    case "split":
      return { col: c, delimiter: "_", into: `${c || "col"}_1, ${c || "col"}_2` };
    case "regex_extract":
      return { col: c, pattern: "(.+)", output: `${c || "col"}_match` };
    case "conditional_map":
      return { col: c, match: "", output: "" };
    case "replicate_agg":
      return { value_col: c, metrics: "mean,std,cv_pct", prefix: "rep" };
    case "window_lag":
      return { col: c, mode: "diff", lag: "1" };
    case "formula":
      return { output: "TSS_calc", expression: c ? `${c} * 1` : "0" };
    default:
      return { col: c };
  }
}

function el(tag, attrs, children) {
  const node = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = String(v);
      else if (k === "value") node.value = String(v);
      else if (k === "checked") node.checked = Boolean(v);
      else if (k === "disabled") node.disabled = Boolean(v);
      else if (k === "open") node.open = Boolean(v);
      else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2).toLowerCase(), v);
      else node.setAttribute(k, String(v));
    }
  }
  if (children) {
    for (const ch of Array.isArray(children) ? children : [children]) {
      if (ch === null || ch === undefined || ch === false) continue;
      node.appendChild(typeof ch === "string" ? document.createTextNode(ch) : ch);
    }
  }
  return node;
}

function stateBox(kind) {
  return el("i", { class: `iw-box ${kind}`, "aria-hidden": "true" });
}

function colLetter(idx) {
  let s = "";
  let n = idx + 1;
  while (n > 0) {
    const r = (n - 1) % 26;
    s = String.fromCharCode(65 + r) + s;
    n = Math.floor((n - 1) / 26);
  }
  return s;
}

function stepSummaryText(s) {
  const filtered = Number(s.filtered_rows || 0);
  const errored = Number(s.errored_rows || 0);
  const parts = [];
  if (filtered > 0) parts.push(`Removed ${filtered} row${filtered === 1 ? "" : "s"}`);
  else parts.push(`${s.emitted_rows ?? 0} rows`);
  if (errored > 0) parts.push(`${errored} error${errored === 1 ? "" : "s"}`);
  return parts.join(" · ");
}

export default function (component) {
  const root = component.parentElement.querySelector(".iflow-mount") || component.parentElement;
  // Streamlit calls this again on every update: what the reader opened or typed stays on the element
  const ui = (root.iwUi ??= {
    stepOverride: null,
    lastRev: -1,
    lastStepCount: 0,
    pickRowTarget: "header", // "header" | "data"
    colFilter: "",
    mapColSearch: "",
    selectedStepId: null,
    stepDraftParams: {},
    popover: null, // { type: "add_step" | "col_menu", col?: string, x: number, y: number }
    previewFilter: "all", // "all" | "new" | "changed" | "error"
    previewPage: 0,
    editingCell: null, // { rowIdx: number, col: string, value: string }
    optionalOpen: false,
    liveRowsDraft: null,
    unresolvedChoices: {},
    lastData: null,
  });

  function emit(action) {
    ui.popover = null;
    component.setTriggerValue("action", action);
  }

  function currentStep(d) {
    if (ui.stepOverride !== null) return ui.stepOverride;
    return Math.min(4, Math.max(1, Number(d.active_step || 1)));
  }

  function goStep(step) {
    const s = Math.min(4, Math.max(1, step));
    ui.stepOverride = s;
    ui.popover = null;
    ui.previewPage = 0;
    emit({ type: "set_step", step: s });
    if (ui.lastData) render(ui.lastData);
  }

  function closePopoverOnOutside(ev) {
    if (!ui.popover) return;
    if (ev.target && ev.target.closest && ev.target.closest(".iw-popover, [data-pop-trigger]")) return;
    ui.popover = null;
    if (ui.lastData) render(ui.lastData);
  }
  if (root.iwOutside) root.removeEventListener("pointerdown", root.iwOutside);
  root.iwOutside = closePopoverOnOutside;
  root.addEventListener("pointerdown", closePopoverOnOutside);

  function renderStepper(d) {
    const isLive = d.mode === "live_sheet";
    const active = currentStep(d);
    const hasFile = (d.raw_preview_rows && d.raw_preview_rows.length > 0) || (d.sheets && d.sheets.length > 0);
    const activeSheet = (d.sheets || []).find((s) => s.active) || (d.sheets || [])[0];
    const reqFields = (d.target_fields || []).filter((f) => f.required);
    const reqReady = reqFields.filter((f) => Boolean(f.mapped_from || (f.constant_value && String(f.constant_value).trim()))).length;
    const acc = d.accounting || {};

    const stepDefs = [
      {
        num: 1,
        label: "1. Sheet & rows",
        meta: hasFile ? `${activeSheet ? activeSheet.name.slice(0, 18) : "Sheet"} · R${d.header_row}` : "No file",
        state: active === 1 ? "focus" : hasFile ? "done" : "todo",
      },
      {
        num: 2,
        label: "2. Clean & reshape",
        meta: (d.steps || []).length ? `${d.steps.length} step${d.steps.length === 1 ? "" : "s"}` : "Optional",
        state: active === 2 ? "focus" : (d.steps || []).length > 0 ? "done" : "todo",
      },
      {
        num: 3,
        label: "3. Map fields",
        meta: `${reqReady}/${reqFields.length} required`,
        state:
          active === 3
            ? "focus"
            : reqFields.length > 0 && reqReady === reqFields.length && !(d.unresolved_entities || []).length
            ? "done"
            : (d.unresolved_entities || []).length > 0
            ? "flag"
            : "todo",
      },
      {
        num: 4,
        label: "4. Review & import",
        meta: `+${acc.new_rows || 0} new`,
        state:
          active === 4
            ? "focus"
            : (acc.errored_rows || 0) > 0
            ? "critical"
            : (acc.unchanged_rows || 0) > 0 && (acc.new_rows || 0) === 0
            ? "done"
            : "todo",
      },
    ];

    const nav = el("div", { class: "iw-steps-nav", role: "tablist", "aria-label": "Import steps" });
    if (isLive) {
      nav.appendChild(
        el("span", { class: "iw-mark" }, [
          stateBox("focus"),
          el("span", { text: "Live Sheet — enter rows directly" }),
        ])
      );
    } else {
      stepDefs.forEach((sd, i) => {
        if (i > 0) nav.appendChild(el("span", { class: "iw-step-sep", "aria-hidden": "true", text: "›" }));
        nav.appendChild(
          el(
            "button",
            {
              type: "button",
              role: "tab",
              "aria-selected": active === sd.num ? "true" : "false",
              class: `iw-step-btn${active === sd.num ? " active" : ""}`,
              "data-testid": `step-tab-${sd.num}`,
              onClick: () => goStep(sd.num),
            },
            [stateBox(sd.state), el("span", { text: sd.label }), el("span", { class: "iw-step-meta", text: sd.meta })]
          )
        );
      });
    }

    const modeBtn = el("button", {
      type: "button",
      class: "iw-mode-link",
      "data-testid": isLive ? "mode-tab-drop_sync" : "mode-tab-live_sheet",
      text: isLive ? "← Import from file" : "Enter rows manually",
      onClick: () => emit({ type: "set_mode", mode: isLive ? "drop_sync" : "live_sheet" }),
    });

    return el("header", { class: "iw-stepper" }, [nav, modeBtn]);
  }

  // --- Step 1: Pick sheet & rows ------------------------------------------
  function renderStep1(d) {
    const rawRows = d.raw_preview_rows || [];
    const sheets = d.sheets || [];
    if (!rawRows.length && !sheets.length) {
      return el("div", { class: "iw-step-panel", "data-testid": "step-panel-1" }, [
        el("div", { class: "iw-empty" }, [
          el("div", { class: "iw-empty-card" }, [
            el("h2", { text: "Start by uploading a spreadsheet" }),
            el("p", {
              text:
                "Click Upload file in the bar above to load a CSV or Excel workbook (.xlsx / .xls). " +
                "You can pick the worksheet, clean columns, map fields, and preview every row before anything is written to the database.",
            }),
            el("div", { class: "iw-empty-actions" }, [
              el("button", {
                type: "button",
                class: "iw-btn",
                "data-testid": "empty-live-sheet-btn",
                text: "Or enter rows directly in a Live Sheet",
                onClick: () => emit({ type: "set_mode", mode: "live_sheet" }),
              }),
            ]),
          ]),
        ]),
      ]);
    }

    const parts = [];

    if (sheets.length > 1) {
      const tabs = el("div", { class: "iw-sheets-tabs", "data-testid": "sheets-strip" });
      for (const sh of sheets) {
        tabs.appendChild(
          el(
            "button",
            {
              type: "button",
              class: `iw-sheet-tab${sh.active ? " active" : ""}`,
              "data-testid": `sheet-tab-${sh.name}`,
              onClick: () => emit({ type: "select_sheet", sheet: sh.name }),
            },
            [el("span", { text: sh.name }), el("span", { class: "cnt", text: `${sh.rows_count}r` })]
          )
        );
      }
      const multiToggle = el("label", { class: "iw-check-label" }, [
        el("input", {
          type: "checkbox",
          checked: d.mode === "multitab",
          "data-testid": "mode-tab-multitab",
          onChange: (ev) => emit({ type: "set_mode", mode: ev.target.checked ? "multitab" : "drop_sync" }),
        }),
        el("span", { text: "Apply recipe to all matching sheets" }),
      ]);
      parts.push(el("div", { class: "iw-sheets-bar" }, [tabs, multiToggle]));
    }

    const hRow = Number(d.header_row || 1);
    const hEnd = d.header_end_row ? Number(d.header_end_row) : "";
    const dRow = Number(d.data_start_row || hRow + 1);
    const colCount = (d.source_columns || []).length;
    const acc = d.accounting || {};

    const emitRows = (nh, nhe, nd) => {
      const hr = Math.max(1, Number(nh) || 1);
      const he = nhe !== "" && nhe !== null && Number(nhe) > hr ? Number(nhe) : null;
      const minD = (he || hr) + 1;
      const dr = Math.max(minD, Number(nd) || minD);
      emit({ type: "set_rows", header_row: hr, header_end_row: he, data_start_row: dr });
    };

    const rowControls = el("div", { class: "iw-subbar" }, [
      el("div", { class: "iw-subbar-group" }, [
        el("label", { class: "iw-field-inline" }, [
          el("span", { text: "Header row" }),
          el("input", {
            type: "number",
            min: "1",
            class: "iw-input sm num",
            "data-testid": "input-header-row",
            value: hRow,
            onChange: (ev) => emitRows(ev.target.value, hEnd, Math.max(Number(ev.target.value) + 1, dRow)),
          }),
        ]),
        el("label", { class: "iw-field-inline" }, [
          el("span", { text: "Header ends (optional)" }),
          el("input", {
            type: "number",
            min: String(hRow),
            placeholder: "—",
            class: "iw-input sm num",
            "data-testid": "input-header-end-row",
            value: hEnd,
            onChange: (ev) => emitRows(hRow, ev.target.value, dRow),
          }),
        ]),
        el("label", { class: "iw-field-inline" }, [
          el("span", { text: "First data row" }),
          el("input", {
            type: "number",
            min: String((hEnd || hRow) + 1),
            class: "iw-input sm num",
            "data-testid": "input-data-start-row",
            value: dRow,
            onChange: (ev) => emitRows(hRow, hEnd, ev.target.value),
          }),
        ]),
      ]),
      el("div", { class: "iw-subbar-group" }, [
        el("button", {
          type: "button",
          class: `iw-btn sm${ui.pickRowTarget === "header" ? " active-toggle" : ""}`,
          "data-testid": "pick-mode-header",
          text: "Click row → Header",
          onClick: () => {
            ui.pickRowTarget = "header";
            render(d);
          },
        }),
        el("button", {
          type: "button",
          class: `iw-btn sm${ui.pickRowTarget === "data" ? " active-toggle" : ""}`,
          "data-testid": "pick-mode-data",
          text: "Click row → Data start",
          onClick: () => {
            ui.pickRowTarget = "data";
            render(d);
          },
        }),
        el("span", {
          class: "iw-tag",
          "data-testid": "step1-summary",
          text: `${acc.input_rows || 0} rows × ${colCount} columns`,
        }),
      ]),
    ]);
    parts.push(rowControls);

    // Raw sheet preview table
    const maxCols = Math.min(
      60,
      rawRows.reduce((m, r) => Math.max(m, (r || []).length), 0)
    );
    const theadRow = el("tr", null, [
      el("th", { class: "row-num", text: "Row" }),
      ...Array.from({ length: maxCols }, (_, c) => el("th", { text: colLetter(c) })),
    ]);
    const tbody = el("tbody");
    rawRows.forEach((rowVals, idx) => {
      const r1 = idx + 1;
      const isHdr = r1 >= hRow && r1 <= (hEnd || hRow);
      const isData = r1 === dRow;
      const isSkipped = r1 < dRow && !isHdr;
      const cls = `iw-raw-row${isHdr ? " is-header" : isData ? " is-data-start" : isSkipped ? " is-skipped" : ""}`;
      const badge = isHdr ? " Hdr" : isData ? " Data" : "";
      const tr = el(
        "tr",
        {
          class: cls,
          "data-testid": `raw-row-${r1}`,
          onClick: () => {
            if (ui.pickRowTarget === "header") emitRows(r1, "", r1 + 1);
            else emitRows(hRow, hEnd, Math.max((hEnd || hRow) + 1, r1));
          },
        },
        [
          el("td", { class: "row-num", text: `R${r1}${badge}` }),
          ...Array.from({ length: maxCols }, (_, c) => {
            const val = rowVals && rowVals[c] !== undefined ? String(rowVals[c]) : "";
            return el("td", { text: val, title: val });
          }),
        ]
      );
      tbody.appendChild(tr);
    });

    parts.push(
      el("div", { class: "iw-table-wrap", "data-testid": "raw-preview-table" }, [
        el("table", { class: "iw-grid" }, [el("thead", null, theadRow), tbody]),
      ])
    );

    return el("div", { class: "iw-step-panel", "data-testid": "step-panel-1" }, parts);
  }

  // --- Shared Preview Table (used in Step 2 and Step 4) --------------------
  function renderPreviewTable(d, { clickableHeaders, showStatusCol, filterMode }) {
    const allCols = d.preview_columns || [];
    const colQuery = ui.colFilter.trim().toLowerCase();
    const visibleCols =
      clickableHeaders && colQuery
        ? allCols.filter((c) => c.toLowerCase().includes(colQuery))
        : allCols;

    const allRows = d.preview_rows || [];
    const filteredRows = allRows.filter((r) => {
      if (filterMode === "new") return r.status === "new";
      if (filterMode === "changed") return r.status === "changed";
      if (filterMode === "error") return r.status === "error" || Object.keys(r.errors || {}).length > 0;
      return true;
    });

    const pageSize = 50;
    const totalPages = Math.max(1, Math.ceil(filteredRows.length / pageSize));
    if (ui.previewPage >= totalPages) ui.previewPage = 0;
    const slice = filteredRows.slice(ui.previewPage * pageSize, (ui.previewPage + 1) * pageSize);

    const headCells = [el("th", { class: "row-num", text: "#" })];
    if (showStatusCol) headCells.push(el("th", { text: "Status" }));
    for (const col of visibleCols) {
      headCells.push(
        el("th", {
          class: clickableHeaders ? "col-actionable" : "",
          "data-pop-trigger": clickableHeaders ? "1" : null,
          "data-testid": `preview-col-hdr-${col}`,
          title: clickableHeaders ? `Click to clean or transform "${col}"` : col,
          text: clickableHeaders ? `${col} ▾` : col,
          onClick: clickableHeaders
            ? (ev) => {
                const rect = ev.currentTarget.getBoundingClientRect();
                ui.popover = {
                  type: "col_menu",
                  col,
                  x: Math.min(window.innerWidth - 316, Math.max(8, rect.left)),
                  y: Math.min(window.innerHeight - 360, rect.bottom + 4),
                };
                render(d);
              }
            : null,
        })
      );
    }

    const tbody = el("tbody");
    if (!slice.length) {
      tbody.appendChild(
        el("tr", null, [
          el("td", {
            colspan: String(headCells.length),
            text: "No rows match this view.",
          }),
        ])
      );
    } else {
      for (const row of slice) {
        const tds = [el("td", { class: "row-num", text: String(row.sheet_row ?? row.row_idx) })];
        if (showStatusCol) {
          const stMap = {
            new: ["done", "New"],
            unchanged: ["todo", "Same"],
            changed: ["flag", "Changed"],
            error: ["critical", "Error"],
            ignored: ["todo", "Nothing to import"],
            unchecked: ["todo", "Not checked yet"],
          };
          const [boxKind, lbl] = stMap[row.status] || ["todo", row.status || "New"];
          tds.push(el("td", null, [el("span", { class: "iw-mark" }, [stateBox(boxKind), el("span", { text: lbl })])]));
        }
        for (const col of visibleCols) {
          const rawVal = row.values && row.values[col] !== undefined ? String(row.values[col]) : "";
          const errMsg = row.errors && row.errors[col];
          const isEditing = ui.editingCell && ui.editingCell.rowIdx === row.row_idx && ui.editingCell.col === col;
          if (isEditing) {
            const commitEdit = (newVal) => {
              ui.editingCell = null;
              emit({
                type: "cell_edit",
                row_idx: row.row_idx,
                sheet: row.sheet,
                sheet_row: row.sheet_row,
                part: row.part,
                col,
                value: newVal,
              });
            };
            const inp = el("input", {
              type: "text",
              class: "iw-cell-input",
              "data-testid": "cell-editor-input",
              value: ui.editingCell.value,
              onInput: (ev) => {
                ui.editingCell.value = ev.target.value;
              },
              onKeydown: (ev) => {
                if (ev.key === "Enter") {
                  ev.preventDefault();
                  commitEdit(ev.target.value);
                } else if (ev.key === "Escape") {
                  ui.editingCell = null;
                  render(d);
                }
              },
              onBlur: (ev) => {
                if (ui.editingCell) commitEdit(ev.target.value);
              },
            });
            tds.push(el("td", { "data-testid": `cell-${row.row_idx}-${col}` }, [inp]));
            setTimeout(() => inp.focus(), 0);
          } else {
            tds.push(
              el("td", {
                class: `iw-cell-editable${errMsg ? " iw-cell-error" : ""}`,
                "data-testid": `cell-${row.row_idx}-${col}`,
                title: errMsg || "Click to edit cell value verbatim",
                text: rawVal,
                onClick: () => {
                  ui.editingCell = { rowIdx: row.row_idx, col, value: rawVal };
                  render(d);
                },
              })
            );
          }
        }
        tbody.appendChild(el("tr", null, tds));
      }
    }

    const pager = el("div", { class: "iw-subbar-group" }, [
      el("button", {
        type: "button",
        class: "iw-btn sm",
        disabled: ui.previewPage === 0,
        text: "Prev",
        onClick: () => {
          ui.previewPage = Math.max(0, ui.previewPage - 1);
          render(d);
        },
      }),
      el("span", { class: "iw-tag", text: `${ui.previewPage + 1} / ${totalPages}` }),
      el("button", {
        type: "button",
        class: "iw-btn sm",
        disabled: ui.previewPage >= totalPages - 1,
        text: "Next",
        onClick: () => {
          ui.previewPage = Math.min(totalPages - 1, ui.previewPage + 1);
          render(d);
        },
      }),
    ]);

    return {
      table: el("div", { class: "iw-table-wrap" }, [
        el("table", { class: "iw-grid" }, [el("thead", null, el("tr", null, headCells)), tbody]),
      ]),
      pager,
      filteredCount: filteredRows.length,
    };
  }

  // --- Step 2: Clean & reshape --------------------------------------------
  function renderStepEditor(d, step) {
    const fields = OP_FIELDS[step.op] || [{ key: "col", label: "Column", type: "col" }];
    const allCols = d.preview_columns || [];
    const draft = ui.stepDraftParams[step.id] || { ...(step.params || {}) };
    ui.stepDraftParams[step.id] = draft;

    const rows = fields.map((f) => {
      let ctrl;
      if (f.type === "col") {
        const sel = el(
          "select",
          {
            class: "iw-select sm",
            "data-testid": `step-param-${f.key}`,
            onChange: (ev) => {
              draft[f.key] = ev.target.value;
            },
          },
          [
            el("option", { value: "", text: "— Pick column —" }),
            ...allCols.map((c) => el("option", { value: c, text: c })),
          ]
        );
        sel.value = draft[f.key] || "";
        ctrl = sel;
      } else if (f.type === "select") {
        const sel = el(
          "select",
          {
            class: "iw-select sm",
            "data-testid": `step-param-${f.key}`,
            onChange: (ev) => {
              draft[f.key] = ev.target.value;
            },
          },
          f.options.map(([val, lbl]) => el("option", { value: val, text: lbl }))
        );
        sel.value = draft[f.key] !== undefined ? String(draft[f.key]) : f.options[0][0];
        ctrl = sel;
      } else {
        ctrl = el("input", {
          type: "text",
          class: "iw-input sm",
          "data-testid": `step-param-${f.key}`,
          placeholder: f.placeholder || "",
          value: draft[f.key] !== undefined ? String(draft[f.key]) : "",
          onInput: (ev) => {
            draft[f.key] = ev.target.value;
          },
        });
      }
      return el("div", { class: "iw-form-row" }, [el("label", { text: f.label }), ctrl]);
    });

    rows.push(
      el("div", { class: "iw-subbar-group" }, [
        el("button", {
          type: "button",
          class: "iw-btn sm primary",
          "data-testid": "step-apply-btn",
          text: "Apply",
          onClick: () => emit({ type: "update_step", step_id: step.id, params: { ...draft } }),
        }),
        el("button", {
          type: "button",
          class: "iw-btn sm",
          text: "Close",
          onClick: () => {
            ui.selectedStepId = null;
            render(d);
          },
        }),
      ])
    );

    return el("div", { class: "iw-step-editor", "data-testid": `step-editor-${step.id}` }, rows);
  }

  function renderStep2(d) {
    const allCols = d.preview_columns || [];
    const steps = d.steps || [];
    const acc = d.accounting || {};

    const preview = renderPreviewTable(d, {
      clickableHeaders: true,
      showStatusCol: false,
      filterMode: "all",
    });

    const totalEmitted = Number(acc.emitted_rows || preview.filteredCount);
    const previewLabel =
      totalEmitted > preview.filteredCount
        ? `Data preview (first ${preview.filteredCount} of ${totalEmitted} rows)`
        : `Data preview (${preview.filteredCount} rows)`;
    const leftToolbar = el("div", { class: "iw-subbar" }, [
      el("div", { class: "iw-subbar-group" }, [
        el("strong", { text: previewLabel }),
        allCols.length > 8
          ? el("input", {
              type: "search",
              class: "iw-input sm",
              "data-testid": "preview-col-filter",
              placeholder: `Filter ${allCols.length} columns…`,
              value: ui.colFilter,
              onInput: (ev) => {
                ui.colFilter = ev.target.value;
                render(d);
              },
            })
          : null,
        el("span", { style: "font-size:12px;color:#555;", text: "Click any column header to transform it" }),
      ]),
      preview.pager,
    ]);

    const leftPane = el("div", { class: "iw-main-pane" }, [leftToolbar, preview.table]);

    const stepCards = [];
    if (!steps.length) {
      stepCards.push(
        el("div", {
          style: "font-size:13px;color:#555;padding:8px 2px;",
          text:
            "No cleaning steps yet. If your spreadsheet is already tidy, click Continue to map fields. " +
            "Otherwise click + Add step or click any column header on the left.",
        })
      );
    } else {
      steps.forEach((s, idx) => {
        const isSel = ui.selectedStepId === s.id;
        const head = el(
          "div",
          {
            class: "iw-step-card-head",
            onClick: () => {
              ui.selectedStepId = isSel ? null : s.id;
              render(d);
            },
          },
          [
            el("div", { style: "min-width:0;flex:1;" }, [
              el("div", { class: "iw-step-card-title", text: `${idx + 1}. ${s.label || s.op}` }),
              el("div", { class: "iw-step-card-sub", text: stepSummaryText(s) }),
            ]),
            el("div", { class: "iw-step-card-actions" }, [
              el("button", {
                type: "button",
                class: "iw-icon-btn",
                title: "Move up",
                disabled: idx === 0,
                text: "↑",
                onClick: (ev) => {
                  ev.stopPropagation();
                  emit({ type: "reorder_step", step_id: s.id, direction: "up" });
                },
              }),
              el("button", {
                type: "button",
                class: "iw-icon-btn",
                title: "Move down",
                disabled: idx === steps.length - 1,
                text: "↓",
                onClick: (ev) => {
                  ev.stopPropagation();
                  emit({ type: "reorder_step", step_id: s.id, direction: "down" });
                },
              }),
              el("button", {
                type: "button",
                class: "iw-icon-btn",
                title: "Remove step",
                "data-testid": `remove-step-${s.id}`,
                text: "×",
                onClick: (ev) => {
                  ev.stopPropagation();
                  if (ui.selectedStepId === s.id) ui.selectedStepId = null;
                  emit({ type: "remove_step", step_id: s.id });
                },
              }),
            ]),
          ]
        );
        const card = el("div", {
          class: `iw-step-card${isSel ? " selected" : ""}`,
          "data-testid": `step-card-${s.id}`,
        }, [head, isSel ? renderStepEditor(d, s) : null]);
        stepCards.push(card);
      });
    }

    const rightPane = el("aside", { class: "iw-side-pane" }, [
      el("div", { class: "iw-pane-head" }, [
        el("h3", { class: "iw-pane-title", text: `Cleaning steps (${steps.length})` }),
        el("div", { class: "iw-subbar-group" }, [
          el("button", {
            type: "button",
            class: "iw-btn sm primary",
            "data-testid": "add-transform-btn",
            "data-pop-trigger": "1",
            text: "+ Add step",
            onClick: (ev) => {
              const rect = ev.currentTarget.getBoundingClientRect();
              ui.popover = {
                type: "add_step",
                x: Math.min(window.innerWidth - 316, Math.max(8, rect.right - 300)),
                y: Math.min(window.innerHeight - 410, rect.bottom + 4),
              };
              render(d);
            },
          }),
        ]),
      ]),
      el("div", { class: "iw-pane-scroll" }, stepCards),
      el("div", {
        class: "iw-pane-foot",
        "data-testid": "accounting-pill",
        text: `${acc.input_rows || 0} in → ${acc.emitted_rows || 0} ready · ${acc.filtered_rows || 0} filtered · ${acc.errored_rows || 0} err`,
      }),
    ]);

    return el("div", { class: "iw-step-panel", "data-testid": "step-panel-2" }, [
      el("div", { class: "iw-split" }, [leftPane, rightPane]),
    ]);
  }

  // --- Step 3: Map fields (zero wires; required fields pinned at top) ------
  function renderFieldRow(d, field, allCols) {
    const isMapped = allCols.some((c) => c.id === field.mapped_from);
    const hasConst = Boolean(field.constant_value && String(field.constant_value).trim());
    const ready = isMapped || hasConst;

    const colSelect = el(
      "select",
      {
        class: "iw-select sm",
        "data-testid": `map-select-${field.key}`,
        "aria-label": `Column for ${field.label}`,
        onChange: (ev) => {
          const val = ev.target.value;
          if (val) emit({ type: "connect", source_col: val, target_key: field.key });
          else emit({ type: "disconnect", target_key: field.key });
        },
      },
      [
        el("option", { value: "", text: "— Pick column —" }),
        ...allCols.map((c) => el("option", { value: c.id, text: c.name })),
      ]
    );
    colSelect.value = field.mapped_from || "";

    const listId = field.options && field.options.length ? `dl-${field.key.replace(/[^a-zA-Z0-9_-]/g, "_")}` : null;
    const constInput = el("input", {
      type: "text",
      class: "iw-input sm",
      "data-testid": `const-input-${field.key}`,
      "aria-label": `Fixed value for ${field.label}`,
      list: listId,
      placeholder: field.options && field.options.length ? "Or pick/type fixed value…" : "Or fixed value…",
      value: field.constant_value || "",
      onChange: (ev) => emit({ type: "set_constant", target_key: field.key, value: ev.target.value.trim() }),
    });

    const dl = listId
      ? el(
          "datalist",
          { id: listId },
          field.options.map((o) => el("option", { value: o }))
        )
      : null;

    return el(
      "div",
      {
        class: `iw-field-row${ready ? " is-ready" : ""}`,
        "data-testid": `target-field-${field.key}`,
      },
      [
        el("div", { class: "iw-field-label-col" }, [
          stateBox(ready ? "done" : "todo"),
          el("span", {
            class: "iw-field-label",
            text: `${field.label}${field.required ? " *" : ""}`,
            title: field.label,
          }),
          field.help ? el("span", { class: "iw-help-q", title: field.help, text: "?" }) : null,
        ]),
        colSelect,
        el("span", { class: "iw-or", text: "or" }),
        el("div", { style: "min-width:0;" }, [constInput, dl]),
      ]
    );
  }

  function renderStep3(d) {
    const srcCols = d.source_columns || [];
    const fields = d.target_fields || [];
    const reqFields = fields.filter((f) => f.required);
    const optFields = fields.filter((f) => !f.required);
    const reqReady = reqFields.filter((f) => Boolean(f.mapped_from || (f.constant_value && String(f.constant_value).trim()))).length;
    const optMapped = optFields.filter((f) => Boolean(f.mapped_from || (f.constant_value && String(f.constant_value).trim()))).length;

    // Reverse lookup: col id -> mapped target label(s)
    const mappedByCol = {};
    for (const f of fields) {
      if (f.mapped_from) {
        mappedByCol[f.mapped_from] = mappedByCol[f.mapped_from] || [];
        mappedByCol[f.mapped_from].push(f.label);
      }
    }

    const q = ui.mapColSearch.trim().toLowerCase();
    const shownCols = q ? srcCols.filter((c) => c.name.toLowerCase().includes(q)) : srcCols;

    const leftPane = el("div", { class: "iw-map-left" }, [
      el("div", { class: "iw-pane-head" }, [
        el("h3", { class: "iw-pane-title", text: `Sheet columns (${srcCols.length})` }),
        el("button", {
          type: "button",
          class: "iw-btn sm",
          "data-testid": "auto-match-btn",
          text: "Auto-match",
          onClick: () => emit({ type: "auto_map", columns: srcCols.map((c) => c.id) }),
        }),
      ]),
      srcCols.length > 6
        ? el("div", { style: "padding:8px 14px;border-bottom:1px solid #dedede;background:#fff;" }, [
            el("input", {
              type: "search",
              class: "iw-input sm",
              style: "width:100%;",
              "data-testid": "map-col-search",
              placeholder: `Search ${srcCols.length} columns…`,
              value: ui.mapColSearch,
              onInput: (ev) => {
                ui.mapColSearch = ev.target.value;
                render(d);
              },
            }),
          ])
        : null,
      el(
        "div",
        { class: "iw-pane-scroll" },
        shownCols.map((c) => {
          const targets = mappedByCol[c.id] || [];
          return el(
            "div",
            {
              class: `iw-col-row${targets.length ? " is-mapped" : ""}`,
              "data-testid": `source-col-${c.id}`,
            },
            [
              el("div", { class: "iw-col-row-top" }, [
                el("span", { class: "iw-col-name", text: c.name, title: c.name }),
                targets.length
                  ? el("span", {
                      class: "iw-tag accent",
                      "data-testid": `col-mapped-badge-${c.id}`,
                      text: `→ ${targets.join(", ")}`,
                    })
                  : el("span", { class: "iw-tag", text: `${c.null_pct || 0}% blank` }),
              ]),
              el(
                "div",
                { class: "iw-col-samples" },
                (c.samples || []).slice(0, 2).map((s) => el("span", { class: "iw-tag", text: String(s).slice(0, 28) }))
              ),
            ]
          );
        })
      ),
    ]);

    const rightItems = [
      el("div", { class: "iw-section-head" }, [
        el("h3", { text: "Required fields" }),
        el("span", { class: "iw-mark" }, [
          stateBox(reqReady === reqFields.length ? "done" : "todo"),
          el("span", { text: `${reqReady} of ${reqFields.length} ready` }),
        ]),
      ]),
      ...reqFields.map((f) => renderFieldRow(d, f, srcCols)),
    ];
    if (d.layout_misfit) rightItems.unshift(renderMisfit(d));
    if (d.separate_time) {
      const s = d.separate_time;
      rightItems.push(
        renderNotice(`"${s.date_col}" gives no time of day, and nothing uses "${s.time_col}".`, [], {
          testid: "separate-time",
          action: el("button", {
            type: "button",
            class: "iw-btn sm",
            "data-testid": "join-time-btn",
            text: `Use "${s.time_col}" for the time`,
            onClick: () => emit({ type: "join_time", date_col: s.date_col, time_col: s.time_col, target_key: s.target_key }),
          }),
        })
      );
    }
    if (d.dates_mapped) rightItems.push(renderDateSettings(d));

    // Unresolved entities inline resolver (#65)
    const unresolved = d.unresolved_entities || [];
    if (unresolved.length > 0) {
      const box = el("div", { class: "iw-unresolved", "data-testid": "unresolved-panel" }, [
        el("span", { class: "iw-mark" }, [
          stateBox("flag"),
          el("span", { text: `${unresolved.length} unrecognized value${unresolved.length === 1 ? "" : "s"} — match or create` }),
        ]),
        ...unresolved.map((u) => {
          const key = `${u.field_key || u.table}::${u.raw_value}`;
          const opts = u.options || [];
          const defaultId = ui.unresolvedChoices[key] ?? "";
          ui.unresolvedChoices[key] = defaultId;

          const sel = el(
            "select",
            {
              class: "iw-select sm",
              "data-testid": `unresolved-select-${u.raw_value}`,
              onChange: (ev) => {
                ui.unresolvedChoices[key] = ev.target.value ? Number(ev.target.value) : "";
              },
            },
            [
              el("option", { value: "", text: "— Match existing —" }),
              ...[
                ...opts.filter((o) => o.id === u.suggestion_id),
                ...opts.filter((o) => o.id !== u.suggestion_id),
              ].map((o) => el("option", { value: String(o.id), text: o.label })),
              !opts.length && u.suggestion
                ? el("option", { value: String(u.suggestion_id || 1), text: u.suggestion })
                : null,
            ]
          );
          sel.value = String(defaultId);

          return el("div", { class: "iw-unresolved-item", "data-testid": `unresolved-item-${u.raw_value}` }, [
            el("div", null, [
              el("strong", { text: `"${u.raw_value}"` }),
              el("span", {
                style: "font-size:12px;color:#555;margin-left:8px;",
                text: `${((d.target_fields || []).find((f) => f.key === u.field_key) || {}).label || u.table} · ${u.count} row${u.count === 1 ? "" : "s"}`,
              }),
            ]),
            el("div", { class: "iw-subbar-group" }, [
              sel,
              el("button", {
                type: "button",
                class: "iw-btn sm",
                "data-testid": `unresolved-map-${u.raw_value}`,
                text: "Match",
                onClick: () => {
                  const chosen = ui.unresolvedChoices[key];
                  if (chosen) {
                    emit({
                      type: "resolve_entity",
                      table: u.table,
                      field_key: u.field_key || "",
                      raw_value: u.raw_value,
                      action: "map",
                      target_id: Number(chosen),
                    });
                  }
                },
              }),
              u.can_create !== false
                ? el("button", {
                    type: "button",
                    class: "iw-btn sm",
                    "data-testid": `unresolved-create-${u.raw_value}`,
                    text: "Create new",
                    onClick: () =>
                      emit({
                        type: "resolve_entity",
                        table: u.table,
                        field_key: u.field_key || "",
                        raw_value: u.raw_value,
                        action: "create",
                        target_id: null,
                      }),
                  })
                : null,
            ]),
          ]);
        }),
      ]);
      rightItems.push(box);
    }

    // Optional fields collapsed cleanly
    if (optFields.length > 0) {
      const det = el(
        "details",
        {
          class: "iw-optional-details",
          open: ui.optionalOpen,
          "data-testid": "optional-fields-toggle",
          onToggle: (ev) => {
            ui.optionalOpen = ev.target.open;
          },
        },
        [
          el("summary", null, [
            el("span", { text: `Optional details (${optFields.length} fields)` }),
            el("span", { class: "iw-tag", text: `${optMapped} mapped` }),
          ]),
          el(
            "div",
            { class: "iw-optional-body" },
            optFields.map((f) => renderFieldRow(d, f, srcCols))
          ),
        ]
      );
      rightItems.push(det);
    }

    const rightPane = el("div", { class: "iw-map-right" }, [
      el("div", { class: "iw-pane-scroll" }, rightItems),
    ]);

    return el("div", { class: "iw-step-panel", "data-testid": "step-panel-3" }, [
      el("div", { class: "iw-split" }, [leftPane, rightPane]),
    ]);
  }

  // --- What the last import did, and what this one leaves out or assumes ---
  function renderNotice(text, lines, { critical, testid, action }) {
    const shown = lines.slice(0, 5);
    if (lines.length > shown.length) shown.push(`… and ${lines.length - shown.length} more`);
    return el("div", { class: `iw-alert${critical ? " critical" : ""}`, "data-testid": testid }, [
      el("div", null, [
        text ? el("div", { text }) : null,
        ...shown.map((line) => el("div", { class: "iw-alert-line", text: line })),
      ]),
      action || null,
    ]);
  }

  // The steps and fields were set up for another sheet
  function renderMisfit(d) {
    return renderNotice((d.build_errors || [])[0] || "", ["The steps and fields were set up for another layout."], {
      critical: true,
      testid: "layout-misfit",
      action: el("button", {
        type: "button",
        class: "iw-btn sm",
        "data-testid": "reset-sheet-btn",
        text: "Set up this sheet afresh",
        onClick: () => emit({ type: "reset_sheet" }),
      }),
    });
  }

  function renderDateSettings(d) {
    const zones = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
    const zone = el("input", {
      type: "text",
      class: "iw-input sm",
      list: "dl-timezones",
      "data-testid": "file-timezone",
      value: d.timezone || "",
      onChange: (ev) => emit({ type: "set_dates", timezone: ev.target.value.trim() }),
    });
    const order = el(
      "select",
      {
        class: "iw-select sm",
        "data-testid": "file-dayfirst",
        onChange: (ev) => emit({ type: "set_dates", dayfirst: ev.target.value }),
      },
      [
        el("option", { value: "true", text: "Day first (3 April)" }),
        el("option", { value: "false", text: "Month first (4 March)" }),
      ]
    );
    order.value = String(d.dayfirst !== false);
    return el("div", { class: "iw-subbar", "data-testid": "date-settings" }, [
      el("label", { class: "iw-field-inline" }, [
        el("span", { text: "Times in this file are in" }),
        zone,
        el("datalist", { id: "dl-timezones" }, zones.map((z) => el("option", { value: z }))),
      ]),
      el("label", { class: "iw-field-inline" }, [el("span", { text: "Dates like 03/04/2025" }), order]),
    ]);
  }

  function renderNotices(d) {
    const last = d.last_import;
    const warnings = d.build_warnings || [];
    return [
      last
        ? renderNotice(`Last import: ${last.text}`, last.failures || [], {
            critical: (last.failures || []).length > 0,
            testid: "last-import",
          })
        : null,
      warnings.length ? renderNotice("", warnings, { testid: "build-warnings" }) : null,
    ].filter(Boolean);
  }

  // --- Step 4: Review & import --------------------------------------------
  function renderStep4(d) {
    const acc = d.accounting || {};
    const reqFields = (d.target_fields || []).filter((f) => f.required);
    const missingReq = reqFields.filter((f) => !(f.mapped_from || (f.constant_value && String(f.constant_value).trim())));
    const unresolved = d.unresolved_entities || [];
    const buildErrors = d.build_errors || [];
    const noun = TARGET_NOUNS[d.target_kind] || "rows";

    const kpis = el("div", { class: "iw-kpis" }, [
      el("div", { class: "iw-kpi" }, [
        el("span", { class: "iw-kpi-val", "data-testid": "kpi-new", text: String(acc.new_rows || 0) }),
        el("span", { class: "iw-mark" }, [stateBox("done"), el("span", { text: "New to import" })]),
      ]),
      el("div", { class: "iw-kpi" }, [
        el("span", { class: "iw-kpi-val", "data-testid": "kpi-unchanged", text: String(acc.unchanged_rows || 0) }),
        el("span", { class: "iw-mark" }, [stateBox("todo"), el("span", { text: "Already imported" })]),
      ]),
      el("div", { class: "iw-kpi" }, [
        el("span", { class: "iw-kpi-val", "data-testid": "kpi-changed", text: String(acc.changed_rows || 0) }),
        el("span", { class: "iw-mark" }, [stateBox("flag"), el("span", { text: "Changed since import" })]),
      ]),
      el("div", { class: "iw-kpi" }, [
        el("span", { class: "iw-kpi-val", "data-testid": "kpi-errors", text: String(acc.errored_rows || 0) }),
        el("span", { class: "iw-mark" }, [stateBox((acc.errored_rows || 0) > 0 ? "critical" : "todo"), el("span", { text: "Errors" })]),
      ]),
    ]);

    let summarySentence = `Ready to import ${(acc.new_rows || 0) + (acc.changed_rows || 0)} ${noun}.`;
    if (missingReq.length) {
      summarySentence = `Map the remaining ${missingReq.length} required field${missingReq.length === 1 ? "" : "s"} before importing.`;
    } else if (unresolved.length) {
      summarySentence = `Resolve ${unresolved.length} unrecognized value${unresolved.length === 1 ? "" : "s"} in Step 3 before importing.`;
    } else if ((acc.errored_rows || 0) > 0) {
      summarySentence = `${acc.errored_rows} problem${acc.errored_rows === 1 ? "" : "s"} to correct before importing.`;
    } else if ((acc.new_rows || 0) === 0 && (acc.changed_rows || 0) === 0 && (acc.unchanged_rows || 0) > 0) {
      summarySentence = `Everything in this file is already imported (${acc.unchanged_rows} unchanged rows skipped).`;
    }

    const parts = [
      el("div", { class: "iw-review-summary" }, [
        kpis,
        el("div", { style: "font-size:13px;color:#111;max-width:46ch;" }, [
          el("div", { text: summarySentence }),
          el("div", {
            style: "font-size:12px;color:#555;margin-top:2px;",
            "data-testid": "accounting-pill",
            text: `${acc.input_rows || 0} rows in · ${acc.emitted_rows || 0} emitted · ${acc.filtered_rows || 0} filtered · ${acc.errored_rows || 0} err`,
          }),
        ]),
      ]),
    ];

    parts.push(...renderNotices(d));
    if (missingReq.length || unresolved.length) {
      const msg = missingReq.length
        ? `Missing required fields: ${missingReq.map((f) => f.label).join(", ")}`
        : `Unrecognized values: ${unresolved.map((u) => `"${u.raw_value}"`).join(", ")}`;
      const fix = el("button", { type: "button", class: "iw-btn sm", text: "Fix in Step 3", onClick: () => goStep(3) });
      parts.push(renderNotice(msg, [], { critical: buildErrors.length > 0, testid: "build-errors", action: fix }));
    } else if (d.layout_misfit) {
      parts.push(renderMisfit(d));
    } else if (buildErrors.length) {
      const cells = (d.preview_rows || []).some((r) => r.status === "error");
      const show = el("button", {
        type: "button",
        class: "iw-btn sm",
        text: "Show these rows",
        onClick: () => {
          ui.previewFilter = "error";
          ui.previewPage = 0;
          render(d);
        },
      });
      parts.push(
        renderNotice(cells ? "Correct these rows below, or in the file, to import:" : "", buildErrors, {
          critical: true,
          testid: "build-errors",
          action: cells ? show : null,
        })
      );
    }

    const preview = renderPreviewTable(d, {
      clickableHeaders: false,
      showStatusCol: true,
      filterMode: ui.previewFilter,
    });

    const filters = [
      ["all", "All"],
      ["new", `New (${acc.new_rows || 0})`],
      ["changed", `Changed (${acc.changed_rows || 0})`],
      ["error", `Errors (${acc.errored_rows || 0})`],
    ];
    parts.push(
      el("div", { class: "iw-subbar" }, [
        el(
          "div",
          { class: "iw-subbar-group" },
          filters.map(([k, lbl]) =>
            el("button", {
              type: "button",
              class: `iw-btn sm${ui.previewFilter === k ? " active-toggle" : ""}`,
              "data-testid": `filter-pill-${k}`,
              text: lbl,
              onClick: () => {
                ui.previewFilter = k;
                ui.previewPage = 0;
                render(d);
              },
            })
          )
        ),
        el("div", { class: "iw-subbar-group" }, [
          el("span", { style: "font-size:12px;color:#555;", text: "Click any cell to edit before importing" }),
          preview.pager,
        ]),
      ])
    );
    parts.push(preview.table);

    return el("div", { class: "iw-step-panel", "data-testid": "step-panel-4" }, parts);
  }

  // --- Live Sheet Mode (direct manual entry) ------------------------------
  function renderLiveSheet(d) {
    const cols = d.live_columns || [];
    const committed = d.committed_rows || [];
    const showHist = d.show_history !== false;
    const rows =
      ui.liveRowsDraft && ui.liveRowsDraft.length
        ? ui.liveRowsDraft
        : (d.live_rows && d.live_rows.length
            ? d.live_rows.map((r) => ({ ...r }))
            : [Object.fromEntries(cols.map((c) => [c.key, ""]))]);
    ui.liveRowsDraft = rows;

    const pushLiveRows = () => emit({ type: "live_rows_change", rows: rows.map((r) => ({ ...r })) });

    const bar = el("div", { class: "iw-live-bar" }, [
      el("div", { class: "iw-subbar-group" }, [
        el("label", { class: "iw-check-label" }, [
          el("input", {
            type: "checkbox",
            checked: showHist,
            "data-testid": "toggle-history",
            onChange: (ev) => emit({ type: "toggle_history", show: ev.target.checked }),
          }),
          el("span", { text: `Show committed history (${committed.length})` }),
        ]),
      ]),
      el("div", { class: "iw-subbar-group" }, [
        el("span", {
          class: "iw-tag",
          "data-testid": "accounting-pill",
          text: `${rows.filter((r) => Object.values(r).some((v) => String(v || "").trim())).length} draft row(s)`,
        }),
        el("button", {
          type: "button",
          class: "iw-btn sm",
          "data-testid": "live-add-row-btn",
          text: "+ Add row",
          onClick: () => {
            rows.push(Object.fromEntries(cols.map((c) => [c.key, ""])));
            render(d);
          },
        }),
      ]),
    ]);

    const headRow = el("tr", null, [
      el("th", { class: "row-num", text: "#" }),
      ...cols.map((c) => el("th", { text: `${c.label}${c.required ? " *" : ""}` })),
    ]);

    const tbody = el("tbody");
    if (showHist && committed.length) {
      for (const cr of committed) {
        tbody.appendChild(
          el("tr", { class: "iw-committed-row", "data-testid": `committed-row-${cr.row_idx}` }, [
            el("td", { class: "row-num", text: `✓ ${cr.row_idx}` }),
            ...cols.map((c) => el("td", { text: String((cr.values || {})[c.key] || "") })),
          ])
        );
      }
      tbody.appendChild(
        el("tr", { class: "iw-committed-divider", "data-testid": "committed-history-divider" }, [
          el("td", { colspan: String(cols.length + 1), text: "New rows to append" }),
        ])
      );
    }

    rows.forEach((r, rIdx) => {
      const tds = [el("td", { class: "row-num", text: `New ${rIdx + 1}` })];
      for (const c of cols) {
        const val = r[c.key] || "";
        if (c.options && c.options.length) {
          const sel = el(
            "select",
            {
              class: "iw-live-select",
              "data-testid": `live-cell-${rIdx}-${c.key}`,
              onChange: (ev) => {
                r[c.key] = ev.target.value;
                pushLiveRows();
              },
            },
            [el("option", { value: "", text: "—" }), ...c.options.map((o) => el("option", { value: o, text: o }))]
          );
          sel.value = val;
          tds.push(el("td", null, [sel]));
        } else {
          let dirty = false;
          tds.push(
            el("td", null, [
              el("input", {
                type: "text",
                class: "iw-live-input",
                "data-testid": `live-cell-${rIdx}-${c.key}`,
                value: val,
                onInput: (ev) => {
                  r[c.key] = ev.target.value;
                  dirty = true;
                },
                onBlur: () => {
                  if (dirty) {
                    dirty = false;
                    pushLiveRows();
                  }
                },
              }),
            ])
          );
        }
      }
      tbody.appendChild(el("tr", null, tds));
    });

    return el("div", { class: "iw-step-panel" }, [
      bar,
      ...renderNotices(d),
      el("div", { class: "iw-table-wrap" }, [
        el("table", { class: "iw-grid", "data-testid": "live-sheet-table" }, [
          el("thead", null, headRow),
          tbody,
        ]),
      ]),
    ]);
  }

  // --- Contextual popover (Add step / Column header quick-transform) -------
  function renderPopover(d) {
    if (!ui.popover) return null;
    const allCols = d.preview_columns || [];
    const pop = el("div", {
      class: "iw-popover",
      "data-testid": "transform-popover",
      style: `left:${ui.popover.x}px;top:${ui.popover.y}px;`,
    });

    const addOp = (op) => {
      const params = defaultParamsFor(op, ui.popover.col, allCols, d.timezone);
      ui.popover = null;
      emit({ type: "add_step", op, params });
    };

    if (ui.popover.type === "col_menu") {
      pop.appendChild(el("div", { class: "iw-pop-group", text: `Transform "${ui.popover.col}"` }));
      for (const grp of TRANSFORM_GROUPS) {
        for (const item of grp.items) {
          if (!COL_QUICK_OPS.includes(item.op)) continue;
          pop.appendChild(
            el(
              "button",
              {
                type: "button",
                class: "iw-pop-item",
                "data-testid": `transform-opt-${item.op}`,
                onClick: () => addOp(item.op),
              },
              [el("span", { text: item.label }), el("small", { text: item.desc })]
            )
          );
        }
      }
    } else {
      for (const grp of TRANSFORM_GROUPS) {
        pop.appendChild(el("div", { class: "iw-pop-group", text: grp.group }));
        for (const item of grp.items) {
          pop.appendChild(
            el(
              "button",
              {
                type: "button",
                class: "iw-pop-item",
                "data-testid": `transform-opt-${item.op}`,
                onClick: () => addOp(item.op),
              },
              [el("span", { text: item.label }), el("small", { text: item.desc })]
            )
          );
        }
      }
    }
    return pop;
  }

  // --- Persistent Footer Bar ----------------------------------------------
  function renderFooter(d) {
    const isLive = d.mode === "live_sheet";
    const active = currentStep(d);
    const acc = d.accounting || {};
    const noun = TARGET_NOUNS[d.target_kind] || "rows";
    const reqFields = (d.target_fields || []).filter((f) => f.required);
    const reqReady = reqFields.filter((f) => Boolean(f.mapped_from || (f.constant_value && String(f.constant_value).trim()))).length;
    const hasFile = (d.raw_preview_rows && d.raw_preview_rows.length > 0) || (d.sheets && d.sheets.length > 0);
    const unresolvedCount = (d.unresolved_entities || []).length;

    const leftSlot = el("div");
    if (!isLive && active > 1) {
      leftSlot.appendChild(
        el("button", {
          type: "button",
          class: "iw-btn",
          "data-testid": "step-back-btn",
          text: "← Back",
          onClick: () => goStep(active - 1),
        })
      );
    }

    const statusText = isLive
      ? "Enter rows above, then import to append to the campaign."
      : !hasFile
      ? "Upload a CSV or Excel file to begin."
      : `${acc.emitted_rows || 0} rows ready · ${reqReady} of ${reqFields.length} required fields`;

    const rightSlot = el("div", { class: "iw-subbar-group" });
    if (isLive) {
      const filled = (ui.liveRowsDraft || d.live_rows || []).filter((r) =>
        Object.values(r || {}).some((v) => String(v || "").trim() !== "")
      );
      rightSlot.appendChild(
        el("button", {
          type: "button",
          class: "iw-btn primary",
          "data-testid": "commit-btn",
          disabled: filled.length === 0,
          text: d.commit_label || `Import ${filled.length} row${filled.length === 1 ? "" : "s"}`,
          onClick: () => emit({ type: "commit", mode: "live_sheet", rows: ui.liveRowsDraft || d.live_rows || [] }),
        })
      );
    } else if (active < 4) {
      rightSlot.appendChild(
        el("button", {
          type: "button",
          class: "iw-btn primary",
          "data-testid": "step-next-btn",
          disabled: active === 1 && !hasFile,
          text: active === 3 ? "Review & import →" : "Continue →",
          onClick: () => goStep(active + 1),
        })
      );
    } else {
      const toCommit = (acc.new_rows || 0) + (acc.changed_rows || 0);
      const blocked = reqReady < reqFields.length || unresolvedCount > 0 || (acc.errored_rows || 0) > 0 || toCommit === 0;
      rightSlot.appendChild(
        el("button", {
          type: "button",
          class: "iw-btn primary",
          "data-testid": "commit-btn",
          disabled: blocked,
          text: d.commit_label || (toCommit > 0 ? `Import ${toCommit} ${noun}` : `0 new ${noun}`),
          onClick: () => emit({ type: "commit", mode: d.mode }),
        })
      );
    }

    return el("footer", { class: "iw-footer" }, [
      leftSlot,
      el("div", { class: "iw-footer-status", text: statusText }),
      rightSlot,
    ]);
  }

  function render(d) {
    ui.lastData = d;
    if (d.state_rev !== ui.lastRev) {
      ui.lastRev = d.state_rev;
      ui.stepOverride = null;
      ui.liveRowsDraft = null;
      const steps = d.steps || [];
      if (steps.length > ui.lastStepCount && currentStep(d) === 2) {
        ui.selectedStepId = steps[steps.length - 1].id;
      } else if (ui.selectedStepId && !steps.some((s) => s.id === ui.selectedStepId)) {
        ui.selectedStepId = null;
      }
      ui.lastStepCount = steps.length;
    }

    let bodyContent;
    if (d.mode === "live_sheet") {
      bodyContent = renderLiveSheet(d);
    } else {
      const step = currentStep(d);
      if (step === 1) bodyContent = renderStep1(d);
      else if (step === 2) bodyContent = renderStep2(d);
      else if (step === 3) bodyContent = renderStep3(d);
      else bodyContent = renderStep4(d);
    }

    const shell = el("div", { class: "iw-shell" }, [
      renderStepper(d),
      el("main", { class: "iw-body" }, [bodyContent]),
      renderFooter(d),
      renderPopover(d),
    ]);

    root.replaceChildren(shell);
    const activeTab = root.querySelector(".iw-sheet-tab.active");
    if (activeTab && typeof activeTab.scrollIntoView === "function") {
      activeTab.scrollIntoView({ inline: "nearest", block: "nearest" });
    }
  }

  render(component.data || {});
  return {
    update(newData) {
      render(newData || {});
    },
    destroy() {
      root.removeEventListener("pointerdown", closePopoverOnOutside);
    },
  };
}
