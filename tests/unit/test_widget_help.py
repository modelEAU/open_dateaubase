"""Every widget must be able to explain itself.

The data model is the product here: a user staring at "Sample material" or
"Operation kind" needs the dictionary's definition without leaving the page. The
YAML-derived CRUD forms get this for free (``build_form_fields`` passes each
column's description through as ``help``). Hand-rolled widgets — wizards, ingest,
explore — must ask for it themselves:

    help=describe("Sample", "sample_kind_id")   # a data-model field
    help="Rows are matched to samples by this column."  # a UI-only control

This test fails on any widget with no ``help`` at all, which is how the last
sweep rotted: nothing stopped the next page from shipping bare labels.
"""

from __future__ import annotations

import ast
import pathlib

from app.components.schema_registry import describe, describe_table, list_tables

_APP = pathlib.Path(__file__).resolve().parents[2] / "app"

# Widgets that take a `help` argument and represent a user-facing input.
_WIDGETS = {
    "selectbox",
    "multiselect",
    "text_input",
    "text_area",
    "number_input",
    "date_input",
    "time_input",
    "checkbox",
    "toggle",
    "radio",
    "slider",
    "file_uploader",
}

# st.data_editor takes no `help` — its *columns* do. A grid column is a field
# like any other, so st.column_config.XColumn(...) is where its definition goes.
_COLUMN_CONFIG = "column_config"

# Helpers that wrap a widget and take `help` themselves; calls to these count.
_WRAPPERS = {"select_or_none", "kind_select", "unit_select", "render_form_field"}


def _widget_calls(tree: ast.AST):
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if isinstance(fn, ast.Attribute) and fn.attr in _WIDGETS:
            obj = getattr(fn.value, "id", "")
            if obj == "st":
                yield node, fn.attr
        elif isinstance(fn, ast.Name) and fn.id in _WRAPPERS:
            yield node, fn.id
        # st.column_config.TextColumn(...) — an Attribute on an Attribute
        elif (
            isinstance(fn, ast.Attribute)
            and isinstance(fn.value, ast.Attribute)
            and fn.value.attr == _COLUMN_CONFIG
            and fn.attr.endswith("Column")
        ):
            yield node, f"column_config.{fn.attr}"


def test_every_widget_has_help():
    offenders = []
    for path in sorted(_APP.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node, name in _widget_calls(tree):
            # render_form_field spells it help_text (it forwards to several
            # widgets); either kwarg satisfies "this widget can explain itself".
            has_help = any(k.arg in ("help", "help_text") for k in node.keywords)
            # **kwargs forwarding (a wrapper passing help through) also counts
            forwards = any(k.arg is None for k in node.keywords)
            if not (has_help or forwards):
                rel = path.relative_to(_APP.parent)
                offenders.append(f"{rel}:{node.lineno}: {name} has no help=")
    assert not offenders, (
        f"{len(offenders)} widget(s) cannot explain themselves:\n" + "\n".join(offenders)
    )


def test_every_describe_call_resolves():
    # describe() returns "" for an unknown column so a typo can't crash a page
    # mid-render — but that means help=describe("Campaign", "start_date") renders
    # a widget with *no* tooltip and still satisfies the sweep above. The field is
    # really campaign_start_date_time. Every literal call must hit a real column.
    dead = []
    for path in sorted(_APP.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            if node.func.id != "describe" or len(node.args) != 2:
                continue
            a0, a1 = node.args
            if not (isinstance(a0, ast.Constant) and isinstance(a1, ast.Constant)):
                continue  # computed args — can't check statically
            table, field = str(a0.value), str(a1.value)
            if not describe(table, field):
                rel = path.relative_to(_APP.parent)
                dead.append(f'{rel}:{node.lineno}: describe("{table}", "{field}") → ""')
    assert not dead, "describe() calls that resolve to no definition:\n" + "\n".join(dead)


def test_describe_reads_the_dictionary():
    # Definitions come from the YAML, keyed by (table, field) — field alone is
    # ambiguous (campaign_id means something different in ten tables).
    assert "sample" in describe("Sample", "sample_kind_id").lower()
    assert describe("Sample", "SampleKind_ID") == describe("Sample", "sample_kind_id")
    assert describe("Sample", "no_such_column") == ""  # typo → no tooltip, not a crash
    assert describe("NoSuchTable", "x") == ""
    assert describe_table("Sample")


def test_dictionary_defines_everything_the_ui_can_ask_for():
    # The sweep above is only worth anything if the source it reads is complete.
    from app.components.schema_registry import load_table

    undefined = [
        f"{t}.{c.name}"
        for t in list_tables()
        for c in load_table(t).columns
        if not c.description.strip()
    ]
    assert not undefined, f"columns with no definition: {undefined}"


def test_max_length_reads_the_dictionary():
    # A text field must stop at the column's width; letting the user type past it
    # turns a fixable typo into a 500 from the database.
    from app.components.schema_registry import max_length

    assert max_length("Site", "name") == 100
    assert max_length("Site", "Name") == max_length("Site", "name")
    assert max_length("Site", "latitude_wgs84") is None  # not a string column
    assert max_length("Site", "no_such_column") is None
    assert max_length("NoSuchTable", "x") is None


def test_generated_form_fields_carry_the_column_width():
    from app.components.form_specs import get_form_fields

    name_field = next(f for f in get_form_fields("site_kind") if f["name"] == "name")
    assert name_field.get("max_length"), "form field lost the column's max_length"


def test_hand_written_specs_carry_what_the_dictionary_says():
    from app.components.form_specs import get_form_fields

    specs = ("campaign", "sampling_location", "annotation", "control_loop", "lab_panel")
    fields = {(e, f["name"]): f for e in specs for f in get_form_fields(e)}
    unexplained = [key for key, f in fields.items() if not f.get("help")]
    assert unexplained == [("lab_panel", "series_ids")]  # a list, not a column
    assert fields["sampling_location", "name"]["max_length"] == 100
    assert fields["sampling_location", "latitude"]["number_kind"] == "float"
    assert fields["control_loop", "fallback_control_loop_id"]["number_kind"] == "int"
    assert "max_length" not in fields["annotation", "comment"]  # ``max``: no limit
