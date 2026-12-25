"""验证定阈、锁定阈值评测及按完整用户配对的探索性区间。"""
import numpy as np
import pandas as pd
from scipy.stats import rankdata
from sklearn.metrics import average_precision_score, precision_recall_curve, roc_auc_score, roc_curve

from . import eda_evaluate as E
from .history_data import check_keys, require


METRICS = ("auc", "ap", "ndcg10", "recall10", "user_auc")
REPEATS = 2000


def classify(y, scores, threshold):
    require(np.isfinite(threshold) and 0 <= threshold <= 1, "无效阈值")
    hit = scores >= threshold
    tp, fp = int(y[hit].sum()), int((1 - y[hit]).sum())
    fn, tn = int(y.sum() - tp), int(len(y) - y.sum() - fp)
    return dict(threshold=float(threshold), tp=tp, fp=fp, fn=fn, tn=tn,
                precision=tp / max(1, tp + fp), recall=tp / max(1, tp + fn),
                f1=2 * tp / max(1, 2 * tp + fp + fn))


def best_cut(y, scores):
    # 比较 2TP/(P + 预测正例数)，避免精确并列时被两次浮点除法打破。
    order = np.argsort(scores, kind="stable")
    vals = scores[order]
    starts = np.flatnonzero(np.r_[True, vals[1:] != vals[:-1]])
    tp = np.cumsum(y[order][::-1])[::-1][starts]
    f1 = 2 * tp / (int(y.sum()) + len(y) - starts)
    return float(vals[starts[np.argmax(f1)]])


def check_score(s, n):
    require(s.shape == (n,) and np.isfinite(s).all() and (s >= 0).all() and (s <= 1).all(),
            "预测行数或分数非法")


def curves(y, s):
    """完整拐点和阈值存档，ROC 的首个阈值为 +inf，PR 尾点无阈值。"""
    fpr, tpr, rcuts = roc_curve(y, s, drop_intermediate=False)
    precision, recall, pcuts = precision_recall_curve(y, s)
    return dict(fpr=fpr, tpr=tpr, roc_thresholds=rcuts,
                precision=precision, recall=recall, pr_thresholds=pcuts)


def local_auc(y, score):
    p = int(y.sum())
    n = len(y) - p
    if not p or not n:
        return np.nan
    return (rankdata(score)[y == 1].sum() - p * (p + 1) / 2) / (p * n)


class Evaluation:
    def __init__(self, users, y):
        self.y = np.asarray(y, dtype=int)
        require(len(users) == len(y) and set(np.unique(y)) == {0, 1}, "评测要求二分类且两类均非空")
        self.uid, ids = pd.factorize(users, sort=False)
        self.parts = E.slices(np.asarray(users))
        require(len(ids) == len(self.parts) and self.uid.min() >= 0, "同人候选需相邻")
        self.rank = np.array([self.y[ix].any() for ix in self.parts])
        self.both = self.rank & np.array([not self.y[ix].all() for ix in self.parts])
        self.counts = dict(pairs=len(y), positives=int(self.y.sum()), negatives=int(len(y)-self.y.sum()),
                           users=len(ids), rank_users=int(self.rank.sum()), auc_users=int(self.both.sum()))

    def measure(self, scores, *, threshold):
        y = self.y
        check_score(scores, len(y))
        ranks = E.top_metrics(y, scores, self.parts)
        macro = np.array([local_auc(y[ix], scores[ix]) for ix in self.parts])
        require(np.array_equal(np.isfinite(macro), self.both) and len(ranks) == self.rank.sum(),
                "用户指标分母变化")
        metrics = dict(auc=roc_auc_score(y, scores), ap=average_precision_score(y, scores),
                       ndcg10=ranks[:, 0].mean(), recall10=ranks[:, 1].mean(),
                       user_auc=macro[self.both].mean() if self.both.any() else None,
                       classification=classify(y, scores, threshold))
        return metrics, (ranks[:, :2], macro[self.both])

    def validation(self, scores):
        check_score(scores, len(self.y))
        return self.measure(scores, threshold=best_cut(self.y, scores))


def locked_replay(keys, models, load_labels):
    """模拟留出评测。先完成所有模型的预测，再一次性关联标签，绝不重选阈值。"""
    check_keys(keys)
    require(bool(models), "缺少已定阈模型")
    scores = {}
    for name, (predict, threshold) in models.items():
        require(threshold is not None and np.isfinite(threshold) and 0 <= threshold <= 1, "须提供锁定阈值")
        scores[name] = np.asarray(predict())
        check_score(scores[name], len(keys))
    rows = load_labels()
    require(rows[list(keys.columns)].equals(keys), "留出集键不一致")
    ev = Evaluation(rows.user_id, rows.delivered)
    result = {k: ev.measure(s, threshold=models[k][1])[0] for k, s in scores.items()}
    return rows, scores, result


class WeightedScores:
    """正例分数升序。负例按小于、等于、介于正例分数之间的区间计数。

    重抽时只需重算分箱计数，保留同分半胜和 AP 每个阈值处的整组精确率。
    """
    def __init__(self, uid, y, scores):
        pos = y == 1
        self.pu, self.nu = uid[pos], uid[~pos]
        levels, self.pi = np.unique(scores[pos], return_inverse=True)
        self.n = len(levels)
        neg = scores[~pos]
        self.ni = levels.searchsorted(neg, side="left") + levels.searchsorted(neg, side="right")

    def calculate(self, weights):
        p = np.bincount(self.pi, weights=weights[self.pu], minlength=self.n)
        n = np.bincount(self.ni, weights=weights[self.nu], minlength=2*self.n + 1)
        ps, ns = p.sum(), n.sum()
        if not ps or not ns:
            return np.nan, np.nan
        below = n.cumsum()[:-1:2]
        auc = np.sum(p * (below + .5 * n[1::2])) / (ps * ns)
        above = p[::-1].cumsum()[::-1]
        ap = np.sum(p * above / np.maximum(1, above + ns - below)) / ps
        return auc, ap


def user_draws(n, repeats=REPEATS):
    rng = np.random.default_rng(42)
    return np.array([np.bincount(rng.integers(n, size=n), minlength=n)
                     for _ in range(repeats)], dtype=np.float64)


def bootstrap(ev, scores, metrics, per_user, draws):
    calc = WeightedScores(ev.uid, ev.y, scores)
    np.testing.assert_allclose(calc.calculate(np.ones(len(ev.parts))), [metrics["auc"], metrics["ap"]],
                               atol=1e-12, rtol=0)
    pair = np.array([calc.calculate(w) for w in draws])
    ranks, macro = per_user

    def mean(mask, values):
        w = draws[:, mask]
        count = w.sum(axis=1, keepdims=True)
        return (w @ values) / np.where(count > 0, count, np.nan)

    return np.column_stack((pair, mean(ev.rank, ranks), mean(ev.both, macro[:, None])))


def interval(point, differences):
    valid = differences[np.isfinite(differences)]
    require(len(valid) > 0, "没有有效的重抽结果")
    low, high = np.quantile(valid, [.025, .975])
    return dict(delta=float(point), low=float(low), high=float(high), valid=len(valid))


def comparison(metrics, samples, pairs):
    """先在每个共同用户重抽中算逐种子差，再跨固定种子平均。"""
    result = {}
    for j, key in enumerate(METRICS):
        points = [metrics[a][key] - metrics[b][key] for a, b in pairs]
        delta = np.mean([samples[a][:, j] - samples[b][:, j] for a, b in pairs], axis=0)
        result[key] = interval(np.mean(points), delta)
        result[key]["by_run"] = points
    return result
