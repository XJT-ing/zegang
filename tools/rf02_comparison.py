"""Step 7. Keep path statistics and shared-background group Shapley games separate."""
import gzip
import itertools
import json
from math import comb

import numpy as np
import pandas as pd

from . import rf02_figures as plots, shap_analysis as A, tuning_models as T
from .rf02_nodes import D, H, OUT, V, archive, digest, read, require
from .rf02_results import TITLE, csv, finish, importance, ordered

GROUPS = list(A.GROUPS)
MODELS = ["RF02", "TREE"]


def group_masks():
    names = sum(A.GROUPS.values(), [])
    require(names == D.FULL and len(set(names)) == 35 and len(GROUPS) == 7, "分组不完整")
    bits = np.array([1 << j for j, g in enumerate(GROUPS) for _ in A.GROUPS[g]])
    masks = (np.arange(128)[:, None] & bits) != 0
    require(len(np.unique(masks, axis=0)) == 128, "组合重复")
    return masks


def group_shapley(game):
    """game[case, mask, model]; exact weights for each subset of the other six groups."""
    require(game.ndim == 3 and game.shape[1] == 128 and np.isfinite(game).all(), "组合价值不全")
    result = np.empty((len(game), 7, game.shape[2]))
    for j in range(7):
        bit = 1 << j
        idx = [s for s in range(128) if not s & bit]
        w = np.array([1/(7*comb(6, s.bit_count())) for s in idx])
        np.testing.assert_allclose(w.sum(), 1, atol=1e-12, rtol=0)
        diff = game[:, np.array(idx)+bit, :] - game[:, idx, :]
        result[:, j, :] = (w[None, :, None]*diff).sum(axis=1)
    # Independent arithmetic check, averaging every possible arrival order.
    orders = np.array(list(itertools.permutations(range(7))))
    mask = np.cumsum(1 << orders, axis=1)
    previous = mask-(1 << orders)
    value = game[:, mask, :]-game[:, previous, :]
    permutation_mean = np.stack([value[:, orders == k, :].mean(axis=1) for k in range(7)], axis=1)
    error = np.max(np.abs(permutation_mean-result))
    require(error <= 1e-12, "组合加权与全排列不符")
    return result, float(error)


def common_background(data):
    identity, frozen, forest, train, scores, x, _ = data
    sample = np.random.default_rng(42).choice(len(train), 100, replace=False)
    require(len(np.unique(sample)) == 100, "训练背景重复")
    background = D.cached("train", train).iloc[sample].to_numpy()
    positions = list(identity["positions"].values())
    records = x.iloc[positions].to_numpy()
    mask = group_masks()
    # In a given hybrid row, all absent feature groups come from the SAME training record.
    mixed = np.where(mask[None, :, None, :], records[:, None, None, :], background[None, None, :, :])
    np.testing.assert_array_equal(mixed[:, 0], np.broadcast_to(background, (6, 100, 35)))
    np.testing.assert_array_equal(mixed[:, -1], np.broadcast_to(records[:, None, :], (6, 100, 35)))
    table = pd.DataFrame(mixed.reshape(-1, 35), columns=D.FULL)
    D.validate_x(table)
    params = json.loads(gzip.decompress((V.ROOT/frozen["models"]["TREE"]["file"]).read_bytes()))
    require(params["columns"] == D.FULL and params["target"] == "delivered", "基线不符")
    scores_by_mask = np.stack([T.tree_score(forest, table), H.predict(params, table)], axis=-1)
    scores_by_mask = scores_by_mask.reshape(6, 128, 100, 2)
    expected = scores[MODELS].iloc[positions].to_numpy()
    np.testing.assert_allclose(scores_by_mask[:, -1], np.broadcast_to(expected[:, None, :], (6, 100, 2)),
                               rtol=0, atol=1e-12)
    game = scores_by_mask.mean(axis=2)
    np.testing.assert_allclose(np.ptp(game[:, 0], axis=0), 0, rtol=0, atol=1e-12)
    grouped, perm_error = group_shapley(game)
    terms = np.concatenate((game[:, :1], grouped), axis=1)
    errors = np.abs(terms.sum(axis=1)-expected).max(axis=0)
    delta = terms[:, :, 0]-terms[:, :, 1]
    diff_error = np.max(np.abs(delta.sum(axis=1)-(expected[:, 0]-expected[:, 1])))
    require(max(*errors, diff_error) <= 1e-12, "同尺度解释未还原模型分数或分差")
    rows = []
    for i, case in enumerate(identity["positions"]):
        for j, key in enumerate(["base", *GROUPS, "score"]):
            a, b = expected[i] if key == "score" else terms[i, j]
            rows.append(dict(case=case, term=key, label={"base": "共同背景下的基准分", "score": "冻结分数"}.get(key, TITLE.get(key)),
                             RF02_score_units=a, TREE_score_units=b, RF02_minus_TREE=a-b))
    checks = dict(seed=42, rng="numpy.default_rng.choice without replacement", train_background=100,
                  background_key_digest=D.fingerprint(train[D.KEYS].iloc[sample]), masks=128,
                  model_input_rows=len(table), groups=GROUPS, group_columns=A.GROUPS, score_order=MODELS,
                  model_base=game[0, 0].tolist(), max_abs_errors=errors.tolist(), difference_error=diff_error,
                  permutation_count=5040, permutation_error=perm_error)
    saved = archive(train_positions=sample, cases=list(identity["positions"]), group_masks=mask,
                    models=MODELS, groups=GROUPS, coalition_means=game, group_contributions=grouped)
    return rows, saved, checks


def compare_paths(data):
    identity, _, _, _, scores, _, matrix = data
    with np.load(V.TREE/"contributions.npz", allow_pickle=False) as z:
        require(z["columns"].tolist() == D.FULL+["base"], "TREE 列序变化")
        tree = z["contributions"]
        check = A.check_sum(tree, z["raw"], scores.TREE.to_numpy())
    baseline = read(V.TREE/"summary.json")
    rf, rf_g = importance(matrix, scores)
    gb, gb_g = importance(tree[:, :-1], scores)
    for key, stats in (("features", gb), ("groups", gb_g)):
        for name, v in stats.items():
            for field in ("pair", "pair_rank", "user", "within"):
                np.testing.assert_allclose(v[field], baseline[key][name][field], atol=1e-12, rtol=0)
    rows = []
    for kind, first, second in (("feature", rf, gb), ("group", rf_g, gb_g)):
        for k in ordered(first):
            u, v = first[k], second[k]
            row = dict(kind=kind, key=k, label=TITLE[k], RF02_score_abs=u["pair"], TREE_logodds_abs=v["pair"],
                       RF02_rank=u["pair_rank"], TREE_rank=v["pair_rank"], RF02_rank_gain=v["pair_rank"]-u["pair_rank"],
                       RF02_share=None, TREE_share=None, share_gap_pp=None)
            if kind == "group":
                row.update(RF02_share=u["share"], TREE_share=v["share"], share_gap_pp=100*(u["share"]-v["share"]))
            rows.append(row)
    top1, top2 = ordered(rf)[:10], ordered(gb)[:10]
    overlap = [k for k in top1 if k in top2]
    paths = []
    for case, i in identity["positions"].items():
        for model, values in zip(MODELS, [matrix[i], tree[i, :-1]]):
            for order, j in enumerate(np.argsort(-np.abs(values), kind="stable"), 1):
                key = D.FULL[j]
                paths.append(dict(case=case, model=model, unit="score" if model == "RF02" else "log_odds",
                                  abs_rank=order, feature=key, label=TITLE[key], contribution=values[j]))
    checks = dict(validation_rows=len(scores), tree_reconstruction=check, top_RF02=top1, top_TREE=top2,
                  overlap=overlap, RF02_only=[k for k in top1 if k not in top2],
                  TREE_only=[k for k in top2 if k not in top1], tree_file=digest(V.TREE/"contributions.npz"),
                  rank_ties="minimum rank", group_normalization="mean abs signed sum / sum over seven groups")
    return rows, paths, checks


def seen_reference():
    check = read(OUT/"job_seen_checks.json")
    V.F.verify_hash(OUT/"job_seen.csv", check["csv_sha256"])
    seen = pd.read_csv(OUT/"job_seen.csv", encoding="utf-8-sig", float_precision="round_trip").set_index("layer")
    for field in ("pairs", "positives", "jobs"):
        require(seen.loc["seen", field]+seen.loc["unseen", field] == seen.loc["all", field], "岗位分层不完整")
    require(seen.loc["all", "pairs"] == 72894 and seen.loc["all", "positives"] == 9802, "验证总量变化")
    return dict(file="job_seen.csv", sha256=check["csv_sha256"], unseen=seen.loc["unseen"].to_dict())


def compare_step(data, verify):
    rows, paths, path_checks = compare_paths(data)
    case_groups, games, group_checks = common_background(data)
    checks = dict(path=path_checks, shared_background=group_checks, step2=seen_reference())
    finish(7, {"comparison.csv": csv(rows), "case_paths.csv": csv(paths),
               "case_groups.csv": csv(case_groups), "group_games.npz": games},
           {"10_comparison": lambda: plots.comparison(rows, path_checks)}, checks, verify)
