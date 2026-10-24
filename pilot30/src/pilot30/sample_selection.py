from __future__ import annotations

import numpy as np
import pandas as pd


def select_sample(frame, config, n=None, seed=None):
    n = config["n"] if n is None else n
    seed = config["seed"] if seed is None else seed
    if n <= 0:
        raise ValueError("n must be positive")
    candidates = frame[frame.eligibility_status == "eligible"].copy().sort_values("ticker").reset_index(drop=True)
    if candidates.ticker.duplicated().any():
        raise ValueError("Sample must contain unique companies")
    extra = ["risk_group", "sample_selection_date", "stratum", "stratum_candidates", "stratum_selected", "selection_probability", "selection_reason"]
    if candidates.empty:
        return pd.DataFrame(columns=list(frame.columns) + extra), pd.DataFrame(columns=["stratum", "candidates", "allocated"]), {
            "requested": n, "selected": 0, "shortfall": n, "adjustments": ["No verified eligible firms"], "seed": seed}
    assets = pd.to_numeric(candidates.total_assets)
    fixed = config.get("fixed_size_thresholds")
    cutoffs = list(fixed) if fixed else assets.quantile(config["size_quantiles"]).tolist()
    if len(cutoffs) != 2 or cutoffs[0] > cutoffs[1]:
        raise ValueError("Need two ordered size thresholds")
    candidates["size_group"] = np.where(assets <= cutoffs[0], "Small", np.where(assets <= cutoffs[1], "Medium", "Large"))
    risk = pd.to_numeric(candidates.financial_risk_proxy)
    candidates["risk_group"] = np.where(risk < config["risk_threshold"], "risk", "healthy")
    candidates["sample_selection_date"] = config.get("selection_date", "")
    candidates["stratum"] = candidates[["industry", "size_group", "risk_group"]].agg(" | ".join, axis=1)
    counts = candidates.groupby("stratum", sort=True).size()
    target = min(n, len(candidates))
    allocation = {s: 0 for s in counts.index}
    rng = np.random.default_rng(seed)
    adjustments = []
    minimum = int(config.get("minimum_per_stratum", 1))
    if minimum < 0:
        raise ValueError("minimum_per_stratum must be nonnegative")
    # Seeded, random ordering resolves over-capacity minima without privileging a named sector.
    order = rng.permutation(counts.index).tolist()
    attributes = candidates.drop_duplicates("stratum").set_index("stratum")[["industry", "size_group", "risk_group"]]
    required_groups = {(field, str(value)) for field in attributes for value in attributes[field].unique()}
    uncovered = required_groups.copy()
    # First cover marginal industry, size and risk groups whenever capacity permits.
    while uncovered and sum(allocation.values()) < target:
        available = [s for s in order if allocation[s] < counts[s]]
        choice = max(available, key=lambda s: sum((field, str(attributes.loc[s, field])) in uncovered for field in attributes))
        coverage = {(field, str(attributes.loc[choice, field])) for field in attributes}
        if not coverage & uncovered:
            break
        allocation[choice] += 1
        uncovered -= coverage
    if uncovered:
        adjustments.append("Capacity prevented full marginal representation: " + str(sorted(uncovered)))
    for _ in range(minimum):
        for s in order:
            if sum(allocation.values()) < target and allocation[s] < min(minimum, counts[s]):
                allocation[s] += 1
    if target < sum(min(minimum, int(c)) for c in counts):
        adjustments.append("Insufficient slots for all stratum minima; seeded randomized stratum priority used")
    if (counts < minimum).any():
        adjustments.append("Some strata contain fewer candidates than the configured minimum; capped at availability")
    if len(set(candidates.size_group)) < 3:
        adjustments.append("Asset thresholds/ties produced fewer than three nonempty size groups; no artificial tie splitting")
    # Allocate remaining seats by the greatest proportional deficit, bounded by capacity.
    while sum(allocation.values()) < target:
        available = [s for s in counts.index if allocation[s] < counts[s]]
        chosen = max(available, key=lambda s: (target * counts[s] / len(candidates) - allocation[s], -order.index(s)))
        allocation[chosen] += 1
    selected = []
    for s in counts.index:
        group = candidates[candidates.stratum == s]
        chosen = group.iloc[rng.choice(len(group), allocation[s], replace=False)].copy()
        chosen["stratum_candidates"] = int(counts[s])
        chosen["stratum_selected"] = allocation[s]
        chosen["selection_probability"] = allocation[s] / counts[s]
        chosen["selection_reason"] = "Seeded simple random sample within allocated industry/size/historical-ICR stratum"
        selected.append(chosen)
    result = pd.concat(selected, ignore_index=True).sort_values("ticker").reset_index(drop=True)
    return result, pd.DataFrame([{"stratum": s, "candidates": int(counts[s]), "allocated": allocation[s]} for s in counts.index]), {
        "requested": n, "selected": len(result), "shortfall": n - len(result), "seed": seed,
        "size_thresholds_vnd": cutoffs, "adjustments": adjustments,
        "probability_note": "Conditional inclusion probability given realized allocation; over-capacity random stratum allocation also contributes to unconditional probability.",
        "method": "Provisional stratified purposive pilot design; no future FD or ESG quality used"}
