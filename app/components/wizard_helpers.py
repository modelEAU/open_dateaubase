"""Shared utilities for multi-step wizard pages."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitPageNotFoundError

from app.components import theme
from app.components.labels import NONE_LABEL

_SUBMIT_KEYWORDS = ("confirm", "create", "submit", "move", "rewire")
_DEFAULT_SENTINELS = {NONE_LABEL, "None", "Select existing", "Existing"}


def is_blank(value: object) -> bool:
    """Whether a grid cell holds nothing: ``None``, NaN, ``pd.NA`` or only whitespace."""
    if isinstance(value, str):
        return not value.strip()
    return bool(pd.api.types.is_scalar(value) and pd.isna(value))


def cell(value: object) -> Any:
    """A grid cell as plain Python: ``None`` when blank, text stripped, numbers unboxed."""
    if is_blank(value):
        return None
    if isinstance(value, str):
        return value.strip()
    item = getattr(value, "item", None)
    return item() if callable(item) else value


def edit_rows(
    wiz_id: str,
    name: str,
    columns: Sequence[str],
    column_config: Callable[[pd.DataFrame], Mapping[str, Any]],
    *,
    show: Callable[[str, Any], Any] | None = None,
    read: Callable[[str, Any], Any] | None = None,
) -> list[dict]:
    """Draw a grid of rows to type or paste into, and return its rows in order.

    Each row maps the column names to plain values (``None`` where blank) and
    carries ``uid``, a number that stays with the row when it is edited or
    when other rows are deleted, and is never given to another row. Rows left
    blank are dropped.

    The grid is drawn from a seed that does not change while the grid is on
    screen; what the user edits flows forward as the returned rows, kept in
    ``{wiz_id}_{name}_rows``. The seed is rebuilt from those rows when the grid
    is drawn again after another step. ``column_config`` receives the seed and
    returns the grid's column settings.

    A column may hold something other than what it displays: ``show(column,
    value)`` turns a kept value into the cell text when the seed is built, and
    ``read(column, text)`` turns a cell's text, already blank-cleaned, back into
    the value kept.
    """
    base = f"{wiz_id}_{name}"
    shown = show or (lambda _column, value: value)
    kept = read or (lambda _column, text: text)
    rows_key, seed_key, editor_key = f"{base}_rows", f"{base}_seed", f"{base}_editor"
    seed_uids_key, next_key = f"{base}_seed_uids", f"{base}_next"
    if editor_key not in st.session_state:
        stored: list[dict] = st.session_state.get(rows_key, [])
        st.session_state[next_key] = max([st.session_state.get(next_key, 0), *(r["uid"] + 1 for r in stored)])
        st.session_state[seed_uids_key] = [r["uid"] for r in stored]
        st.session_state[seed_key] = pd.DataFrame(
            [{c: shown(c, r.get(c)) for c in columns} for r in stored], columns=pd.Index(list(columns))
        ).astype(object)
    seed: pd.DataFrame = st.session_state[seed_key]
    seed_uids: list[int] = st.session_state[seed_uids_key]
    edited = st.data_editor(
        seed,
        num_rows="dynamic",
        width="stretch",
        hide_index=True,
        key=editor_key,
        column_config=dict(column_config(seed)),
    )

    deleted = (st.session_state.get(editor_key) or {}).get("deleted_rows", [])
    removed = {seed.index[i] for i in deleted if i < len(seed)}
    next_uid = st.session_state[next_key]
    rows: list[dict] = []
    for label, record in zip(edited.index, edited.to_dict("records"), strict=True):
        values = {c: kept(c, cell(record.get(c))) for c in columns}
        if all(v is None for v in values.values()):
            continue
        if label in seed.index and label not in removed:
            uid = seed_uids[label]
        else:
            uid, next_uid = next_uid, next_uid + 1
        rows.append({**values, "uid": uid})
    st.session_state[rows_key] = rows
    return rows


def render_page_link(path: str, label: str, *, icon: str | None = None) -> None:
    """Render a clickable ``st.page_link``; degrades gracefully in standalone AppTest."""
    try:
        st.page_link(path, label=label, icon=icon)
    except StreamlitPageNotFoundError:
        st.caption(f"{label} ({path})")


def render_wizard_header(step: int, steps: list[str]) -> None:
    """Render step progress bar, visual step breadcrumbs, and active step heading."""
    total = max(len(steps), 1)
    clamped = min(max(step, 0), total - 1)
    fraction = (clamped + 1) / total
    st.progress(fraction)

    crumbs = []
    for idx, label in enumerate(steps):
        kind = "done" if idx < clamped else ("focus" if idx == clamped else "todo")
        crumbs.append(theme.mark(kind, f"{idx + 1}. {label}"))
    st.markdown(" &nbsp;·&nbsp; ".join(crumbs), unsafe_allow_html=True)
    st.caption(f"Step {clamped + 1} / {total}: **{steps[clamped]}**")
    st.markdown(f"## {steps[clamped]}")


def _is_nonempty_user_value(val: object) -> bool:
    if val is None or val is False or val == 0 or val == 0.0:
        return False
    if isinstance(val, str):
        stripped = val.strip()
        return bool(stripped) and stripped not in _DEFAULT_SENTINELS
    if isinstance(val, (list, tuple, set)):
        return any(_is_nonempty_user_value(item) for item in val)
    if isinstance(val, dict):
        return any(_is_nonempty_user_value(v) for v in val.values())
    return True


def _wizard_is_dirty(
    wiz_id: str,
    step: int,
    step_prefixes: dict[int, list[str]],
) -> bool:
    """Return True when the user has progressed past step 0 or entered data."""
    if step > 0:
        return True
    snap_prefix = f"_{wiz_id}_snap_"
    if any(
        isinstance(k, str) and k.startswith(snap_prefix) and bool(v)
        for k, v in st.session_state.items()
    ):
        return True
    prefixes = step_prefixes.get(step, [])
    for key, val in st.session_state.items():
        if not isinstance(key, str) or not any(key.startswith(p) for p in prefixes):
            continue
        if key.endswith(("_kind", "_kind_idx", "_person_label", "_select", "_mode")):
            continue
        if _is_nonempty_user_value(val):
            return True
    return False


@st.dialog("Cancel wizard?")
def _confirm_cancel_dialog(wiz_id: str, on_cancel: Callable[[], None]) -> None:
    st.write("Any unsaved entries in this wizard will be discarded.")
    with st.container(horizontal=True):
        if st.button("Keep editing", key=f"{wiz_id}_cancel_keep", type="secondary"):
            st.rerun()
        if st.button("Discard & cancel", key=f"{wiz_id}_cancel_confirm", type="secondary"):
            on_cancel()
            st.rerun()


def nav(
    *,
    wiz_id: str,
    step: int,
    steps: list[str],
    step_prefixes: dict[int, list[str]],
    on_next: Callable[[], list[str]],
    on_cancel: Callable[[], None],
    next_label: str | None = None,
    is_dirty: bool | None = None,
    show_spinner: bool | None = None,
    spinner_text: str | None = None,
) -> None:
    """Render Cancel / Back / Next row and handle step transitions.

    Pass ``next_label`` to override the default ("Next" or "Confirm & Create")
    — useful when the wizard has a terminal Summary step that follows the
    review step, so the review step still reads "Confirm & Create".

    When ``is_dirty`` is True (or auto-detected from step > 0 / entered state),
    clicking Cancel opens a confirmation dialog instead of silently wiping
    progress. Submit steps wrap ``on_next()`` in ``st.spinner(...)``, and any
    returned validation errors render full-width above the action buttons.
    """
    error_box = st.container()
    st.divider()
    col_cancel, col_back, _, col_next = st.columns([1, 1, 5, 2])

    dirty = _wizard_is_dirty(wiz_id, step, step_prefixes) if is_dirty is None else is_dirty
    with col_cancel:
        if st.button("Cancel", key=f"{wiz_id}_cancel_{step}"):
            if dirty:
                _confirm_cancel_dialog(wiz_id, on_cancel)
            else:
                on_cancel()
                st.rerun()

    with col_back:
        if st.button("Back", key=f"{wiz_id}_back_{step}", disabled=step == 0):
            _save_snapshot(wiz_id, step, step_prefixes)
            st.session_state[f"{wiz_id}_step"] -= 1
            st.rerun()

    with col_next:
        is_last = step == len(steps) - 1
        label = next_label or ("Confirm & Create" if is_last else "Next")
        use_spinner = (
            show_spinner
            if show_spinner is not None
            else (is_last or any(kw in label.lower() for kw in _SUBMIT_KEYWORDS))
        )
        clicked = st.button(label, key=f"{wiz_id}_next_{step}", type="primary")

    if clicked:
        if use_spinner:
            with st.spinner(spinner_text or f"{label}…"):
                errors = on_next()
        else:
            errors = on_next()

        if errors:
            with error_box:
                for err in errors:
                    st.error(err)
        elif not is_last:
            _save_snapshot(wiz_id, step, step_prefixes)
            st.session_state[f"{wiz_id}_step"] += 1
            st.rerun()
        # Last step: on_next handles toast + clear + rerun on success


def restore_snapshot(wiz_id: str, step: int) -> None:
    """Restore previously captured session-state keys for this step."""
    snap: dict = st.session_state.get(f"_{wiz_id}_snap_{step}", {})
    for key, val in snap.items():
        if key not in st.session_state:
            st.session_state[key] = val


def snapshot_get(wiz_id: str, step: int, key: str, default=None):
    """Read a value a prior step captured in its snapshot.

    Streamlit drops a widget's session-state entry on any rerun where that
    widget is not rendered. A later step that reads an earlier step's widget key
    directly therefore sees ``None`` after the first in-step rerun (e.g. a
    selectbox change), losing the earlier selection. The snapshot is a plain
    dict that survives, so cross-step reads must come from it. Live state wins
    when present (most up to date); fall back to the snapshot when dropped.
    """
    if key in st.session_state:
        return st.session_state[key]
    return st.session_state.get(f"_{wiz_id}_snap_{step}", {}).get(key, default)


def clear_wizard(wiz_id: str) -> None:
    """Remove all wizard state keys from session_state."""
    prefix = f"{wiz_id}_"
    snap_prefix = f"_{wiz_id}_snap_"
    to_del = [
        k
        for k in list(st.session_state.keys())
        if isinstance(k, str)
        and (k.startswith(prefix) or k.startswith(snap_prefix))
    ]
    for k in to_del:
        del st.session_state[k]


def render_wizard_result(
    *,
    wiz_id: str,
    title: str,
    created: list[dict],
    errors: list[str],
    on_restart: Callable[[], None],
    next_links: list[tuple[str, str]] | None = None,
    restart_label: str = "Create another",
) -> None:
    """Render the terminal "Summary" step of a wizard.

    Shows a success/partial/failure banner, lists everything that was created
    (with optional details), lists any errors, renders clickable ``next_links``
    to related pages / next workflow stages, and offers a "Create another"
    button that calls ``on_restart`` (typically ``clear_wizard``) and reruns.

    ``created`` items should be ``{"label": str, "detail": str | None}`` dicts;
    plain strings are accepted and rendered as labels.
    """
    if errors and not created:
        st.error(f"{title} could not be created.")
    elif errors:
        st.warning(f"{title} created with errors — review below.")
    else:
        st.success(f"{title} created successfully!")

    if created:
        st.markdown("### What was created")
        for item in created:
            if isinstance(item, str):
                st.markdown(f"- {item}")
            else:
                label = item.get("label", "")
                detail = item.get("detail")
                if detail:
                    st.markdown(f"- **{label}** — {detail}")
                else:
                    st.markdown(f"- {label}")

    if errors:
        st.markdown("### Errors")
        for err in errors:
            st.error(err)

    st.divider()

    if next_links:
        st.markdown("### Where to go next")
        with st.container(gap=None):
            for path, label in next_links:
                render_page_link(path, label=label)
        st.write("")

    if st.button(
        restart_label,
        key=f"{wiz_id}_summary_restart",
        type="secondary" if next_links else "primary",
        width="content",
    ):
        on_restart()
        st.rerun()


def resolve_id(label: str | None, opts: list[dict]) -> int | None:
    """Return the `id` field for the first option whose `label` matches."""
    if not label:
        return None
    match = next((o for o in opts if o.get("label") == label), None)
    return match["id"] if match else None


def _save_snapshot(wiz_id: str, step: int, step_prefixes: dict[int, list[str]]) -> None:
    prefixes = step_prefixes.get(step, [])
    snap: dict = {}
    for key, val in st.session_state.items():
        if isinstance(key, str) and any(key.startswith(p) for p in prefixes):
            if (
                key.endswith("_remove")
                or key.endswith("_remove_confirm")
                or key.endswith("_remove_yes")
                or key.endswith("_add")
                or "_add_" in key
            ):
                continue
            snap[key] = val
    st.session_state[f"_{wiz_id}_snap_{step}"] = snap
