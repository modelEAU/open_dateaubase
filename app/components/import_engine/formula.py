"""AST-whitelisted sandboxed formula evaluator for the deterministic import DAG.

Security model:
- ZERO ``eval``, ``exec``, or ``compile`` calls.
- Parses expressions with ``ast.parse(expr, mode="eval")`` and evaluates only
  an explicit whitelist of AST node types and safe functions.
- Rejects attribute access (``x.__class__``), subscripts, comprehensions,
  lambdas, imports, f-strings, assignments, dunder names, excessive AST depth
  or node counts, and huge exponents (DoS prevention) with
  :class:`FormulaSecurityError`.

Performance:
- Operates directly on vectorized ``pd.Series`` / ``np.ndarray`` columns so
  100k-row sheets evaluate in milliseconds.

Pure: no Streamlit, no database.
"""

from __future__ import annotations

import ast
import math
from collections.abc import Callable
from typing import Any, cast

import numpy as np
from numpy.typing import NDArray
import pandas as pd

MAX_FORMULA_LENGTH = 2000
MAX_AST_DEPTH = 40
MAX_AST_NODES = 256
MAX_EXPONENT = 100.0


class FormulaError(ValueError):
    """Raised when a formula is syntactically invalid or fails evaluation."""


class FormulaSecurityError(FormulaError):
    """Raised when a formula uses a forbidden AST construct, name, or exponent."""


_CONSTANTS: dict[str, Any] = {
    "pi": math.pi,
    "e": math.e,
    "nan": np.nan,
    "true": True,
    "false": False,
    "null": np.nan,
}


def _series_to_float64(ser: pd.Series) -> NDArray[np.float64]:
    num = cast(pd.Series, pd.to_numeric(ser, errors="coerce"))
    return np.asarray(num.to_numpy(dtype=np.dtype(np.float64), copy=False), dtype=np.float64)


def _to_numeric_array(val: Any, length: int) -> np.ndarray:
    if isinstance(val, pd.Series):
        return _series_to_float64(val)
    if isinstance(val, np.ndarray):
        return val.astype(np.float64, copy=False)
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return np.full(length, np.nan, dtype=np.float64)
    return np.full(length, float(val), dtype=np.float64)


def _to_series(val: Any, index: pd.Index) -> pd.Series:
    if isinstance(val, pd.Series):
        return val
    if isinstance(val, np.ndarray):
        return pd.Series(val, index=index)
    return pd.Series([val] * len(index), index=index)


def _to_bool_array(val: Any, length: int) -> np.ndarray:
    if isinstance(val, pd.Series):
        return val.fillna(False).to_numpy(dtype=bool, copy=False)
    if isinstance(val, np.ndarray):
        if val.dtype == bool:
            return val
        return np.where(pd.isna(val), False, val.astype(bool))
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return np.zeros(length, dtype=bool)
    return np.full(length, bool(val), dtype=bool)


def _is_scalar(val: Any) -> bool:
    return not isinstance(val, (pd.Series, np.ndarray))


def _safe_div(a: Any, b: Any, length: int) -> Any:
    if _is_scalar(a) and _is_scalar(b):
        bf = float(b)
        if bf == 0.0 or math.isnan(bf):
            return np.nan
        return float(a) / bf
    aa = _to_numeric_array(a, length)
    bb = _to_numeric_array(b, length)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where((bb == 0.0) | np.isnan(bb), np.nan, aa / bb)
    return out


def _safe_floordiv(a: Any, b: Any, length: int) -> Any:
    if _is_scalar(a) and _is_scalar(b):
        bf = float(b)
        if bf == 0.0 or math.isnan(bf):
            return np.nan
        return float(a) // bf
    aa = _to_numeric_array(a, length)
    bb = _to_numeric_array(b, length)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where((bb == 0.0) | np.isnan(bb), np.nan, np.floor_divide(aa, bb))
    return out


def _safe_mod(a: Any, b: Any, length: int) -> Any:
    if _is_scalar(a) and _is_scalar(b):
        bf = float(b)
        if bf == 0.0 or math.isnan(bf):
            return np.nan
        return float(a) % bf
    aa = _to_numeric_array(a, length)
    bb = _to_numeric_array(b, length)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where((bb == 0.0) | np.isnan(bb), np.nan, np.remainder(aa, bb))
    return out


def _safe_pow(a: Any, b: Any, length: int) -> Any:
    if _is_scalar(b):
        bf = float(b)
        if not math.isnan(bf) and abs(bf) > MAX_EXPONENT:
            raise FormulaSecurityError(
                f"Exponent {bf} exceeds maximum allowed magnitude ({MAX_EXPONENT})."
            )
    else:
        bb_check = _to_numeric_array(b, length)
        finite = bb_check[np.isfinite(bb_check)]
        if finite.size and float(np.max(np.abs(finite))) > MAX_EXPONENT:
            raise FormulaSecurityError(
                f"Exponent array exceeds maximum allowed magnitude ({MAX_EXPONENT})."
            )
    if _is_scalar(a) and _is_scalar(b):
        with np.errstate(over="ignore", invalid="ignore"):
            return float(np.power(float(a), float(b)))
    aa = _to_numeric_array(a, length)
    bb = _to_numeric_array(b, length)
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        out = np.power(aa, bb)
    return np.where(np.isfinite(out), out, np.nan)


# --- Whitelisted vectorized functions -----------------------------------------


def _fn_abs(x: Any, index: pd.Index) -> Any:
    if _is_scalar(x):
        return abs(float(x))
    return np.abs(_to_numeric_array(x, len(index)))


def _fn_round(x: Any, *args: Any, index: pd.Index) -> Any:
    if len(args) > 1:
        raise FormulaError("round() accepts 1 or 2 arguments")
    ndigits = int(args[0]) if args else 0
    if _is_scalar(x):
        xf = float(x)
        return np.nan if math.isnan(xf) else round(xf, ndigits)
    return np.round(_to_numeric_array(x, len(index)), ndigits)


def _stack_numeric(args: tuple[Any, ...], length: int) -> np.ndarray:
    return np.vstack([_to_numeric_array(a, length) for a in args])


def _fn_min(*args: Any, index: pd.Index) -> Any:
    if not args:
        raise FormulaError("min() requires at least 1 argument")
    if len(args) == 1:
        arr = _to_numeric_array(args[0], len(index))
        return float(np.nanmin(arr)) if np.any(~np.isnan(arr)) else np.nan
    stacked = _stack_numeric(args, len(index))
    with np.errstate(all="ignore"):
        return np.nanmin(stacked, axis=0)


def _fn_max(*args: Any, index: pd.Index) -> Any:
    if not args:
        raise FormulaError("max() requires at least 1 argument")
    if len(args) == 1:
        arr = _to_numeric_array(args[0], len(index))
        return float(np.nanmax(arr)) if np.any(~np.isnan(arr)) else np.nan
    stacked = _stack_numeric(args, len(index))
    with np.errstate(all="ignore"):
        return np.nanmax(stacked, axis=0)


def _fn_sqrt(x: Any, index: pd.Index) -> Any:
    arr = _to_numeric_array(x, len(index)) if not _is_scalar(x) else float(x)
    with np.errstate(invalid="ignore"):
        return np.sqrt(arr)


def _fn_log(x: Any, index: pd.Index) -> Any:
    arr = _to_numeric_array(x, len(index)) if not _is_scalar(x) else float(x)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.log(arr)
    return np.where(np.isfinite(out), out, np.nan) if isinstance(out, np.ndarray) else (out if math.isfinite(float(out)) else np.nan)


def _fn_log10(x: Any, index: pd.Index) -> Any:
    arr = _to_numeric_array(x, len(index)) if not _is_scalar(x) else float(x)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.log10(arr)
    return np.where(np.isfinite(out), out, np.nan) if isinstance(out, np.ndarray) else (out if math.isfinite(float(out)) else np.nan)


def _fn_exp(x: Any, index: pd.Index) -> Any:
    arr = _to_numeric_array(x, len(index)) if not _is_scalar(x) else float(x)
    with np.errstate(over="ignore", invalid="ignore"):
        out = np.exp(arr)
    return np.where(np.isfinite(out), out, np.nan) if isinstance(out, np.ndarray) else (out if math.isfinite(float(out)) else np.nan)


def _fn_floor(x: Any, index: pd.Index) -> Any:
    arr = _to_numeric_array(x, len(index)) if not _is_scalar(x) else float(x)
    return np.floor(arr)


def _fn_ceil(x: Any, index: pd.Index) -> Any:
    arr = _to_numeric_array(x, len(index)) if not _is_scalar(x) else float(x)
    return np.ceil(arr)


def _fn_coalesce(*args: Any, index: pd.Index) -> Any:
    if not args:
        raise FormulaError("coalesce() requires at least 1 argument")
    result = _to_series(args[0], index).copy()
    for arg in args[1:]:
        other = _to_series(arg, index)
        result = result.combine_first(other)
    return result


def _fn_if_else(cond: Any, true_val: Any, false_val: Any, index: pd.Index) -> Any:
    mask = _to_bool_array(cond, len(index))
    t_ser = _to_series(true_val, index)
    f_ser = _to_series(false_val, index)
    return pd.Series(np.where(mask, t_ser, f_ser), index=index)


def _fn_mean(*args: Any, index: pd.Index) -> Any:
    if not args:
        raise FormulaError("mean() requires at least 1 argument")
    if len(args) == 1:
        arr = _to_numeric_array(args[0], len(index))
        return float(np.nanmean(arr)) if np.any(~np.isnan(arr)) else np.nan
    stacked = _stack_numeric(args, len(index))
    with np.errstate(all="ignore"):
        return np.nanmean(stacked, axis=0)


def _fn_median(*args: Any, index: pd.Index) -> Any:
    if not args:
        raise FormulaError("median() requires at least 1 argument")
    if len(args) == 1:
        arr = _to_numeric_array(args[0], len(index))
        return float(np.nanmedian(arr)) if np.any(~np.isnan(arr)) else np.nan
    stacked = _stack_numeric(args, len(index))
    with np.errstate(all="ignore"):
        return np.nanmedian(stacked, axis=0)


def _fn_std(*args: Any, index: pd.Index) -> Any:
    if not args:
        raise FormulaError("std() requires at least 1 argument")
    if len(args) == 1:
        arr = _to_numeric_array(args[0], len(index))
        valid = arr[~np.isnan(arr)]
        return float(np.std(valid, ddof=1)) if valid.size >= 2 else np.nan
    stacked = _stack_numeric(args, len(index))
    counts = np.sum(~np.isnan(stacked), axis=0)
    with np.errstate(all="ignore"):
        sd = np.nanstd(stacked, axis=0, ddof=1)
    return np.where(counts >= 2, sd, np.nan)


def _fn_cv_pct(*args: Any, index: pd.Index) -> Any:
    if not args:
        raise FormulaError("cv_pct() requires at least 1 argument")
    if len(args) == 1:
        arr = _to_numeric_array(args[0], len(index))
        valid = arr[~np.isnan(arr)]
        if valid.size < 2:
            return np.nan
        mu = float(np.mean(valid))
        return float(np.std(valid, ddof=1) / abs(mu) * 100.0) if mu != 0.0 else np.nan
    stacked = _stack_numeric(args, len(index))
    counts = np.sum(~np.isnan(stacked), axis=0)
    with np.errstate(all="ignore"):
        mu = np.nanmean(stacked, axis=0)
        sd = np.nanstd(stacked, axis=0, ddof=1)
        out = np.where((counts >= 2) & (mu != 0.0), (sd / np.abs(mu)) * 100.0, np.nan)
    return out


def _fn_is_null(x: Any, index: pd.Index) -> Any:
    if _is_scalar(x):
        return bool(pd.isna(x))
    return pd.isna(x)


def _fn_to_float(x: Any, index: pd.Index) -> Any:
    if _is_scalar(x):
        if x is None or (isinstance(x, float) and math.isnan(x)):
            return np.nan
        try:
            return float(str(x).replace("\u00a0", "").replace(" ", "").replace(",", "."))
        except ValueError:
            return np.nan
    ser = _to_series(x, index)
    if pd.api.types.is_numeric_dtype(ser):
        return ser.to_numpy(dtype=np.float64, copy=False)
    cleaned = ser.astype("string").str.replace("\u00a0", "", regex=False).str.replace(" ", "", regex=False).str.replace(",", ".", regex=False)
    return _series_to_float64(cleaned)


def _fn_lower(x: Any, index: pd.Index) -> Any:
    if _is_scalar(x):
        return None if x is None else str(x).lower()
    return _to_series(x, index).astype("string").str.lower()


def _fn_upper(x: Any, index: pd.Index) -> Any:
    if _is_scalar(x):
        return None if x is None else str(x).upper()
    return _to_series(x, index).astype("string").str.upper()


def _fn_strip(x: Any, index: pd.Index) -> Any:
    if _is_scalar(x):
        return None if x is None else str(x).strip()
    return _to_series(x, index).astype("string").str.strip()


def _fn_len(x: Any, index: pd.Index) -> Any:
    if _is_scalar(x):
        return np.nan if x is None else len(str(x))
    return _to_series(x, index).astype("string").str.len()


def _fn_contains(x: Any, pattern: Any, index: pd.Index) -> Any:
    pat = str(pattern)
    if _is_scalar(x):
        return False if x is None else (pat in str(x))
    return _to_series(x, index).astype("string").str.contains(pat, regex=False, na=False)


def _fn_replace(x: Any, old: Any, new: Any, index: pd.Index) -> Any:
    old_s, new_s = str(old), str(new)
    if _is_scalar(x):
        return None if x is None else str(x).replace(old_s, new_s)
    return _to_series(x, index).astype("string").str.replace(old_s, new_s, regex=False)


ALLOWED_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "abs": _fn_abs,
    "round": _fn_round,
    "min": _fn_min,
    "max": _fn_max,
    "sqrt": _fn_sqrt,
    "log": _fn_log,
    "log10": _fn_log10,
    "exp": _fn_exp,
    "floor": _fn_floor,
    "ceil": _fn_ceil,
    "coalesce": _fn_coalesce,
    "if_else": _fn_if_else,
    "mean": _fn_mean,
    "median": _fn_median,
    "std": _fn_std,
    "cv_pct": _fn_cv_pct,
    "is_null": _fn_is_null,
    "to_float": _fn_to_float,
    "lower": _fn_lower,
    "upper": _fn_upper,
    "strip": _fn_strip,
    "len": _fn_len,
    "contains": _fn_contains,
    "replace": _fn_replace,
}

_ALLOWED_BINOPS = (
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Pow,
)
_ALLOWED_UNARYOPS = (ast.UAdd, ast.USub, ast.Not)
_ALLOWED_BOOLOPS = (ast.And, ast.Or)
_ALLOWED_CMPOPS = (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)


def validate_formula(expr: str) -> ast.Expression:
    """Parse and statically validate ``expr`` against the AST whitelist.

    Raises :class:`FormulaSecurityError` for any disallowed syntax, attribute,
    subscript, comprehension, lambda, dunder identifier, or non-whitelisted
    function call, and :class:`FormulaError` for syntax errors.
    """
    if not isinstance(expr, str) or not expr.strip():
        raise FormulaError("Formula expression must be a non-empty string.")
    if len(expr) > MAX_FORMULA_LENGTH:
        raise FormulaSecurityError(
            f"Formula exceeds maximum allowed length ({MAX_FORMULA_LENGTH} chars)."
        )
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"Invalid formula syntax: {exc.msg}") from exc

    node_count = 0

    def _walk(node: ast.AST, depth: int) -> None:
        nonlocal node_count
        node_count += 1
        if node_count > MAX_AST_NODES:
            raise FormulaSecurityError(
                f"Formula exceeds maximum allowed AST node count ({MAX_AST_NODES})."
            )
        if depth > MAX_AST_DEPTH:
            raise FormulaSecurityError(
                f"Formula exceeds maximum allowed nesting depth ({MAX_AST_DEPTH})."
            )

        if isinstance(node, ast.Expression):
            _walk(node.body, depth + 1)
            return

        if isinstance(node, ast.Constant):
            if not isinstance(node.value, (int, float, bool, str, type(None))):
                raise FormulaSecurityError(
                    f"Constant type {type(node.value).__name__!r} is not allowed."
                )
            return

        if isinstance(node, ast.Name):
            if not isinstance(node.ctx, ast.Load):
                raise FormulaSecurityError("Only variable reads are allowed in formulas.")
            if node.id.startswith("_"):
                raise FormulaSecurityError(
                    f"Identifiers starting with '_' ({node.id!r}) are forbidden."
                )
            return

        if isinstance(node, ast.BinOp):
            if not isinstance(node.op, _ALLOWED_BINOPS):
                raise FormulaSecurityError(
                    f"Binary operator {type(node.op).__name__!r} is not allowed."
                )
            _walk(node.left, depth + 1)
            _walk(node.right, depth + 1)
            return

        if isinstance(node, ast.UnaryOp):
            if not isinstance(node.op, _ALLOWED_UNARYOPS):
                raise FormulaSecurityError(
                    f"Unary operator {type(node.op).__name__!r} is not allowed."
                )
            _walk(node.operand, depth + 1)
            return

        if isinstance(node, ast.BoolOp):
            if not isinstance(node.op, _ALLOWED_BOOLOPS):
                raise FormulaSecurityError(
                    f"Boolean operator {type(node.op).__name__!r} is not allowed."
                )
            for v in node.values:
                _walk(v, depth + 1)
            return

        if isinstance(node, ast.Compare):
            _walk(node.left, depth + 1)
            for op in node.ops:
                if not isinstance(op, _ALLOWED_CMPOPS):
                    raise FormulaSecurityError(
                        f"Comparison operator {type(op).__name__!r} is not allowed."
                    )
            for comp in node.comparators:
                _walk(comp, depth + 1)
            return

        if isinstance(node, ast.IfExp):
            _walk(node.test, depth + 1)
            _walk(node.body, depth + 1)
            _walk(node.orelse, depth + 1)
            return

        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise FormulaSecurityError(
                    "Only direct calls to whitelisted functions are allowed."
                )
            fn_name = node.func.id
            if fn_name.startswith("_"):
                raise FormulaSecurityError(f"Function {fn_name!r} is forbidden.")
            if node.keywords:
                raise FormulaSecurityError("Keyword arguments are not allowed in formulas.")
            for arg in node.args:
                if isinstance(arg, ast.Starred):
                    raise FormulaSecurityError("Star-unpacked arguments are not allowed.")
            if fn_name == "col":
                if len(node.args) != 1 or not (
                    isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                ):
                    raise FormulaError('col() requires a single string literal column name, e.g. col("TSS (mg/L)").')
                return
            if fn_name not in ALLOWED_FUNCTIONS:
                raise FormulaSecurityError(
                    f"Function {fn_name!r} is not in the formula whitelist."
                )
            for arg in node.args:
                _walk(arg, depth + 1)
            return

        raise FormulaSecurityError(
            f"Construct {type(node).__name__!r} is not allowed in formulas."
        )

    _walk(tree, 0)
    return tree


def _eval_compare_pair(op: ast.cmpop, left: Any, right: Any, index: pd.Index) -> Any:
    if isinstance(left, pd.Series) or isinstance(right, pd.Series) or isinstance(left, np.ndarray) or isinstance(right, np.ndarray):
        l_ser = _to_series(left, index)
        r_ser = _to_series(right, index)
        if isinstance(op, ast.Eq):
            return (l_ser == r_ser).fillna(False).to_numpy(dtype=bool)
        if isinstance(op, ast.NotEq):
            return (l_ser != r_ser).fillna(False).to_numpy(dtype=bool)
        l_num = _series_to_float64(l_ser)
        r_num = _series_to_float64(r_ser)
        with np.errstate(invalid="ignore"):
            if isinstance(op, ast.Lt):
                return l_num < r_num
            if isinstance(op, ast.LtE):
                return l_num <= r_num
            if isinstance(op, ast.Gt):
                return l_num > r_num
            if isinstance(op, ast.GtE):
                return l_num >= r_num
    if isinstance(op, ast.Eq):
        return left == right
    if isinstance(op, ast.NotEq):
        return left != right
    if isinstance(op, ast.Lt):
        return left < right
    if isinstance(op, ast.LtE):
        return left <= right
    if isinstance(op, ast.Gt):
        return left > right
    if isinstance(op, ast.GtE):
        return left >= right
    raise FormulaSecurityError(f"Unsupported comparison operator: {type(op).__name__}")


def evaluate_formula(expr: str, df: pd.DataFrame) -> pd.Series:
    """Safely evaluate ``expr`` against ``df`` and return a Series aligned to ``df.index``."""
    tree = validate_formula(expr)
    index = df.index
    length = len(df)
    columns = set(df.columns)

    def _eval(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _eval(node.body)

        if isinstance(node, ast.Constant):
            return node.value

        if isinstance(node, ast.Name):
            name = node.id
            if name in columns:
                return df[name]
            low = name.lower()
            if low in _CONSTANTS:
                return _CONSTANTS[low]
            raise FormulaError(f"Unknown column or constant {name!r}.")

        if isinstance(node, ast.UnaryOp):
            operand = _eval(node.operand)
            if isinstance(node.op, ast.UAdd):
                return +_to_numeric_array(operand, length) if not _is_scalar(operand) else +float(operand)
            if isinstance(node.op, ast.USub):
                return -_to_numeric_array(operand, length) if not _is_scalar(operand) else -float(operand)
            if isinstance(node.op, ast.Not):
                return ~_to_bool_array(operand, length) if not _is_scalar(operand) else (not bool(operand))
            raise FormulaSecurityError(f"Unsupported unary operator: {type(node.op).__name__}")

        if isinstance(node, ast.BinOp):
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Add):
                if (isinstance(left, str) or (isinstance(left, pd.Series) and pd.api.types.is_string_dtype(left))) and (
                    isinstance(right, str) or (isinstance(right, pd.Series) and pd.api.types.is_string_dtype(right))
                ):
                    return _to_series(left, index).astype("string") + _to_series(right, index).astype("string")
                if _is_scalar(left) and _is_scalar(right):
                    return float(cast(Any, left)) + float(cast(Any, right))
                return _to_numeric_array(left, length) + _to_numeric_array(right, length)
            if isinstance(node.op, ast.Sub):
                if _is_scalar(left) and _is_scalar(right):
                    return float(left) - float(right)
                return _to_numeric_array(left, length) - _to_numeric_array(right, length)
            if isinstance(node.op, ast.Mult):
                if _is_scalar(left) and _is_scalar(right):
                    return float(left) * float(right)
                return _to_numeric_array(left, length) * _to_numeric_array(right, length)
            if isinstance(node.op, ast.Div):
                return _safe_div(left, right, length)
            if isinstance(node.op, ast.FloorDiv):
                return _safe_floordiv(left, right, length)
            if isinstance(node.op, ast.Mod):
                return _safe_mod(left, right, length)
            if isinstance(node.op, ast.Pow):
                return _safe_pow(left, right, length)
            raise FormulaSecurityError(f"Unsupported binary operator: {type(node.op).__name__}")

        if isinstance(node, ast.BoolOp):
            vals = [_eval(v) for v in node.values]
            if all(_is_scalar(v) for v in vals):
                if isinstance(node.op, ast.And):
                    return all(bool(v) for v in vals)
                return any(bool(v) for v in vals)
            acc = _to_bool_array(vals[0], length)
            for v in vals[1:]:
                arr = _to_bool_array(v, length)
                acc = (acc & arr) if isinstance(node.op, ast.And) else (acc | arr)
            return acc

        if isinstance(node, ast.Compare):
            left = _eval(node.left)
            acc: Any = None
            for op, comp_node in zip(node.ops, node.comparators):
                right = _eval(comp_node)
                res = _eval_compare_pair(op, left, right, index)
                if acc is None:
                    acc = res
                elif _is_scalar(acc) and _is_scalar(res):
                    acc = bool(acc) and bool(res)
                else:
                    acc = _to_bool_array(acc, length) & _to_bool_array(res, length)
                left = right
            return acc

        if isinstance(node, ast.IfExp):
            cond = _eval(node.test)
            body = _eval(node.body)
            orelse = _eval(node.orelse)
            return _fn_if_else(cond, body, orelse, index=index)

        if isinstance(node, ast.Call):
            assert isinstance(node.func, ast.Name)
            fn_name = node.func.id
            if fn_name == "col":
                col_name = node.args[0].value  # type: ignore[attr-defined]
                if col_name not in columns:
                    raise FormulaError(f"Column {col_name!r} does not exist in table.")
                return df[col_name]
            fn = ALLOWED_FUNCTIONS[fn_name]
            args = [_eval(arg) for arg in node.args]
            return fn(*args, index=index)

        raise FormulaSecurityError(f"Unsupported AST node: {type(node).__name__}")

    result = _eval(tree)
    return _to_series(result, index)
