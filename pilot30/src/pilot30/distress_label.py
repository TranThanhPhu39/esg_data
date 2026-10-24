from __future__ import annotations

import pandas as pd

from .common import number, truth

FD_FIELDS = ["ticker", "label_fiscal_year", "ebit", "interest_expense", "icr", "fd_label", "fd_label_status", "fd_missing_reason",
             "document_id", "document_hash", "ebit_formula", "source_pages"]


def compute_icr(ebit, interest, zero_policy="missing", threshold=1.0):
    if zero_policy not in {"missing", "review"}:
        raise ValueError("Zero interest policy must be missing or review; no automatic FD labels")
    ebit, interest = number(ebit), number(interest)
    if interest is None:
        return dict(icr=None, fd_label=None, fd_label_status="missing", fd_missing_reason="missing_interest_expense")
    if interest < 0:
        return dict(icr=None, fd_label=None, fd_label_status="review_required", fd_missing_reason="negative_interest_expense")
    if interest == 0:
        return dict(icr=None, fd_label=None, fd_label_status="review_required" if zero_policy == "review" else "undefined",
                    fd_missing_reason="zero_interest_expense")
    if ebit is None:
        return dict(icr=None, fd_label=None, fd_label_status="missing", fd_missing_reason="missing_ebit")
    icr = ebit / interest
    if number(icr) is None:
        return dict(icr=None, fd_label=None, fd_label_status="review_required", fd_missing_reason="nonfinite_icr")
    return dict(icr=icr, fd_label=int(icr < threshold), fd_label_status="valid", fd_missing_reason="")


def label_panel(selected, target_years, values, project):
    if values.duplicated(["ticker", "fiscal_year", "variable"]).any():
        raise ValueError("Duplicate financial values in label input")
    rows = []
    for ticker in selected.get("ticker", []):
        for year in target_years:
            found = values[(values.ticker == ticker) & (values.fiscal_year.astype(str) == str(year))]
            accepted = found[found.status.isin(["approved", "derived"]) & ~found.review_required.map(truth).astype(bool)].set_index("variable")
            ebit = accepted.loc["ebit"].value if "ebit" in accepted.index else None
            interest = accepted.loc["interest_expense"].value if "interest_expense" in accepted.index else None
            label = compute_icr(ebit, interest, project["zero_interest_policy"], project["icr_threshold"])
            dependencies = accepted.loc[accepted.index.isin(["ebit", "interest_expense"])]
            if dependencies.document_id.nunique() > 1 or dependencies.document_hash.nunique() > 1:
                label.update(icr=None, fd_label=None, fd_label_status="review_required", fd_missing_reason="mixed_report_versions")
            if not found.empty and (found.status == "missing_report").all():
                label["fd_missing_reason"] = ";".join(sorted(set(found.missing_reason))) or "missing_audited_report"
            rows.append(dict(ticker=ticker, label_fiscal_year=year, ebit=ebit, interest_expense=interest, **label,
                             document_id=";".join(dependencies.document_id.unique()), document_hash=";".join(dependencies.document_hash.unique()),
                             ebit_formula=accepted.loc["ebit"].formula if "ebit" in accepted.index else "",
                             source_pages=";".join(dependencies.source_page.astype(str))))
    return pd.DataFrame(rows, columns=FD_FIELDS)
