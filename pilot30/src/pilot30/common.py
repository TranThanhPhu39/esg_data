from __future__ import annotations

import hashlib
import json
import os
import tempfile
import math
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yaml
from openpyxl.styles import Alignment, Font, PatternFill


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def load_config(root, name):
    with (Path(root) / "configs" / f"{name}.yaml").open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def read_table(path, columns=None):
    path = Path(path)
    if not path.exists():
        return pd.DataFrame(columns=columns or [])
    if path.suffix.lower() == ".xlsx":
        return pd.read_excel(path, dtype=object).fillna("")
    return pd.read_csv(path, dtype=object, keep_default_na=False)


def atomic_csv(frame, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    os.close(handle)
    try:
        frame.to_csv(temp, index=False, encoding="utf-8-sig")
        replace_with_retry(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def atomic_json(data, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str, allow_nan=False), encoding="utf-8")
    replace_with_retry(temp, path)


def replace_with_retry(source, destination):
    """Windows readers/AV can briefly lock a destination during an atomic save."""
    for attempt in range(7):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if attempt == 6:
                raise
            time.sleep(min(0.05 * 2**attempt, 0.5))


def write_workbook(path, sheets):
    """Static snapshots; researcher inputs live in external files, never overwritten here."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.stem + ".tmp.xlsx")
    with pd.ExcelWriter(temp, engine="openpyxl") as writer:
        for name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=name[:31], index=False)
            ws = writer.sheets[name[:31]]
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            ws.sheet_view.showGridLines = False
            for cell in ws[1]:
                cell.font = Font(name="Arial", bold=True, color="FFFFFF", size=11)
                cell.fill = PatternFill("solid", fgColor="164E63")
                cell.alignment = Alignment(wrap_text=True, vertical="center")
            ws.row_dimensions[1].height = 34
            for col in ws.columns:
                length = max([len(str(c.value or "")) for c in list(col)[:100]] + [10])
                ws.column_dimensions[col[0].column_letter].width = min(52, max(16, length + 2))
                for cell in list(col)[1:]:
                    cell.font = Font(name="Arial", size=11, color="1F2937")
                    # Source text may begin with '='; keep it as text, never Excel code.
                    if isinstance(cell.value, str) and cell.value.startswith(("=", "+", "-", "@")):
                        cell.data_type = "s"
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
                    if isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                        field = str(col[0].value).lower()
                        if "rate" in field or "probability" in field:
                            cell.number_format = "0.0%"
                        elif field == "icr":
                            cell.number_format = "0.000000"
                        else:
                            cell.number_format = "#,##0" if float(cell.value).is_integer() else "#,##0.00"
            for row in range(2, ws.max_row + 1):
                lines = max([sum(max(1, math.ceil(len(part) / max(8, ws.column_dimensions[c.column_letter].width - 2)))
                                 for part in str(c.value or "").split("\n")) for c in ws[row]] + [1])
                ws.row_dimensions[row].height = min(409, max(24, 15*lines + 6))
    os.replace(temp, path)


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def stable_id(*values):
    return hashlib.sha256("|".join(map(str, values)).encode()).hexdigest()[:24]


def truth(value):
    return str(value).lower() in {"true", "1", "yes"}


def number(value):
    try:
        n = float(value)
        return n if pd.notna(n) and abs(n) != float("inf") else None
    except (TypeError, ValueError):
        return None


def date(value):
    if value is None or str(value).strip() == "":
        return None
    parsed = pd.to_datetime(value, errors="coerce", utc=True)
    return None if pd.isna(parsed) else parsed
