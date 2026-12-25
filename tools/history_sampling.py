"""负例对照仅在训练行上进行。索引均指向按人岗键升序排列的训练表。"""
import numpy as np

from .eda_evaluate import slices
from .history_data import KEYS, check_keys, kinds, require


SEEDS = (42, 43, 44)
MATCHED = ("M-B", "M-U", "M-mix")
PARAMS = dict(n_estimators=110, learning_rate=.055, num_leaves=23, min_child_samples=120,
              random_state=42, verbosity=-1, n_jobs=2, deterministic=True, force_col_wise=True)


def full_groups(rows):
    check_keys(rows[KEYS])
    p, b, u = kinds(rows)
    require(p.any() and b.any() and u.any(), "训练必须同时包含 P、B 和 U")
    all_rows = np.arange(len(rows))
    yield "N0", all_rows, None
    yield "N1", np.flatnonzero(p | b), None
    negatives = b.sum() + u.sum()
    balanced = np.where(p, negatives / p.sum(), 1.)
    balanced /= balanced.mean()
    np.testing.assert_allclose([balanced[p].sum(), balanced[~p].sum()], len(rows) / 2, rtol=1e-12)
    yield "N2", all_rows, balanced
    c = negatives / (b.sum() + .25 * u.sum())
    shifted = np.where(p, 1., np.where(b, c, .25 * c))
    np.testing.assert_allclose([shifted[p].sum(), shifted[~p].sum()], [p.sum(), negatives], rtol=1e-12)
    yield "N3", all_rows, shifted


def matched_groups(rows, seed):
    check_keys(rows[KEYS])
    p, b, u = kinds(rows)
    rng = np.random.default_rng(seed)
    masks = np.zeros((3, len(rows)), bool)
    for ix in slices(rows.user_id.to_numpy()):
        seen = np.flatnonzero(b[ix]) + ix.start
        unknown = np.flatnonzero(u[ix]) + ix.start
        m = min(len(seen), len(unknown))
        if not m:
            continue
        masks[:, ix] = p[ix]
        for mask, pool in zip(masks, (seen, unknown, np.r_[seen, unknown])):
            mask[rng.choice(pool, size=m, replace=False)] = True
            require(mask[ix].sum() == p[ix].sum() + m, "同人抽样预算不一致")
    require(not masks[0, u].any() and not masks[1, b].any(), "负例来源错误")
    require(np.all(masks[:, p] == masks[0, p]), "三组正例不一致")
    for name, mask in zip(MATCHED, masks):
        yield f"{name}-{seed}", np.flatnonzero(mask), None


def plans(rows):
    yield from full_groups(rows)
    for seed in SEEDS:
        yield from matched_groups(rows, seed)


def audit(rows, idx, weights):
    require(np.all(np.diff(idx) > 0) and idx[0] >= 0 and idx[-1] < len(rows), "抽样重复或越界")
    w = weights if weights is not None else np.ones(len(idx))
    require(len(w) == len(idx) and np.isfinite(w).all() and np.all(w > 0), "训练权重非法")
    np.testing.assert_allclose(w.mean(), 1., atol=1e-12, rtol=0)
    part = rows.iloc[idx]
    info = dict(users=part.user_id.nunique(), rows=len(idx), mean_weight=w.mean())
    for name, mask in zip("PBU", kinds(part)):
        info[name] = dict(count=int(mask.sum()), total_weight=w[mask].sum(),
                          weight=w[mask][0] if mask.any() else None)
    return info
