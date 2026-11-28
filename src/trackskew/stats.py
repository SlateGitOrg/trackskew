"""Multiple-testing helpers."""

from __future__ import annotations

import numpy as np


def benjamini_hochberg(p_values) -> np.ndarray:
    """BH adjusted p-values (q-values), returned in the input order.

    q_(i) = min over j >= i of p_(j) * m / j, where p_(1) <= ... <= p_(m). Ties are ordered by
    input position so the result is deterministic.
    """
    p = np.asarray(p_values, dtype=float)
    m = p.size
    if m == 0:
        return p.copy()
    order = np.argsort(p, kind="stable")
    scaled = p[order] * m / np.arange(1, m + 1)
    q_sorted = np.minimum.accumulate(scaled[::-1])[::-1]
    q = np.empty(m)
    q[order] = np.clip(q_sorted, 0.0, 1.0)
    return q


def bh_reject(p_values, alpha: float) -> np.ndarray:
    """Boolean mask of hypotheses rejected at false discovery rate ``alpha``."""
    return benjamini_hochberg(p_values) <= alpha
