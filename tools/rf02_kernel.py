"""Minimal binding to the official SHAP 0.50.0 TreeExplainer CPU extension (MIT).
No changes to jobmatch. Only --prepare downloads a pinned wheel, never project data.
"""
import argparse
from functools import lru_cache
from hashlib import sha256
import importlib.util
import io
import os
from pathlib import Path
import zipfile

import numpy as np

WHEEL = "https://files.pythonhosted.org/packages/c1/29/021db5e35636aae199a40cfdbb87794432bbe9660c5bdbff0867d754e400/shap-0.50.0-cp312-cp312-win_amd64.whl"
WHEEL_SHA = "1c9b534eb06d6b6d5f68257be2cc83be4e324aed89884876600ce86dcb6b1818"
PYD = "_cext.cp312-win_amd64.pyd"
PYD_SHA = "44b5a2f568ed8ae1171a9ab26303c5eefa0bad08d503c26f44a4f88200a5d885"


def directory():
    directory = Path(os.environ["TEMP"]).resolve()
    if not directory.is_relative_to(Path("D:/AI/temp/codex-shell").resolve()) or directory.name == "codex-shell":
        raise ValueError("请设置独立的 D:/AI/temp/codex-shell/任务名 临时目录")
    return directory


def prepare():
    from urllib.request import urlopen
    folder = directory()
    folder.mkdir(parents=True, exist_ok=True)
    with urlopen(WHEEL, timeout=45) as source:
        blob = source.read()
    if sha256(blob).hexdigest() != WHEEL_SHA:
        raise ValueError("wheel 摘要不符")
    with zipfile.ZipFile(io.BytesIO(blob)) as wheel:
        for name, target in [("shap/"+PYD, PYD), ("shap-0.50.0.dist-info/licenses/LICENSE", "LICENSE.shap")]:
            data = wheel.read(name)
            p = folder/target
            if not p.exists():
                with p.open("xb") as f:
                    f.write(data)
            if p.is_symlink() or p.read_bytes() != data:
                raise ValueError(f"临时目录存在不同版本 {p}")
    print(extension().dense_tree_shap.__doc__)


@lru_cache(maxsize=1)
def extension():
    p = directory()/PYD
    if p.is_symlink() or sha256(p.read_bytes()).hexdigest() != PYD_SHA:
        raise ValueError("SHAP 原生库摘要错误")
    spec = importlib.util.spec_from_file_location("_cext", p)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def dense(trees):
    """Each tree is (left, right, column, cut, positive_fraction, count) with local indices."""
    n = len(trees)
    shape = (n, max(len(t[0]) for t in trees))
    left, right, column = (np.full(shape, -1, np.int32) for _ in range(3))
    cut, weight = (np.zeros(shape) for _ in range(2))
    values = np.zeros((*shape, 1))
    depth = 0
    for j, (l, r, c, h, prob, w) in enumerate(trees):
        ix = (j, slice(0, len(l)))
        left[ix], right[ix], column[ix], cut[ix], weight[ix] = l, r, c, h, w
        values[j, :len(l), 0] = prob
        depth = max(depth, extension().compute_expectations(left[j], right[j], weight[j], values[j]))
        np.testing.assert_allclose(values[j, :len(l), 0], prob, rtol=0, atol=1e-12)
    # Single-output model. Apply the ensemble mean once to all positive-class node values.
    return left, right, left, column, cut, np.zeros(shape, np.int32), values/n, weight, depth


def explain(model, x):
    x = np.ascontiguousarray(x, dtype=np.float64)
    if x.ndim != 2 or not np.isfinite(x).all() or model[3].max() >= x.shape[1]:
        raise ValueError("解释输入非有限值或缺列")
    phi = np.zeros((len(x), x.shape[1]+1, 1))
    # shap/explainers/_tree.py, v0.50.0: numeric <=, tree_path_dependent=1, identity=0.
    extension().dense_tree_shap(*model, x, np.isnan(x), None, None, None,
                                len(model[0]), np.zeros(1), phi, 1, 0, False)
    return phi[:, :, 0]


def toy():
    # Root f0<=1, left f1<=0, left-right f0<=0.5. Right leaf 3/4.
    # f2 never appears. E[empty]=6/10, E[f0] and E[f1] computed by hand.
    tree = ([1, 2, -1, 4, -1, -1, -1], [6, 3, -1, 5, -1, -1, -1],
            [0, 1, -2, 0, -2, -2, -2], [1, 0, -2, .5, -2, -2, -2],
            [.6, .5, 0, .75, .5, 1, .75], [10, 6, 2, 4, 2, 2, 4])
    x = [[1, 1, 90], [.5, 1, 1], [1, 0, 42], [2, 0, -3]]
    f0, f1, both = np.array([[2/3, 1/3, 2/3, .75], [.75, .75, .3, .3], [1, .5, 0, .75]])
    expected = np.column_stack(((f0-.6+both-f1)/2, (f1-.6+both-f0)/2, np.zeros(4), np.full(4, .6)))
    errors = []
    for forest in ([tree], [tree, tree]):
        actual = explain(dense(forest), x)
        np.testing.assert_allclose(actual, expected, atol=1e-12, rtol=0)
        np.testing.assert_array_equal(actual[:, 2], 0)
        errors.append(float(np.max(np.abs(actual-expected))))
    return dict(max_abs_error=max(errors), rows=4, trees=[1, 2], split_equal=True,
                repeated_feature=True, irrelevant_zero=True, single_average=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true")
    if parser.parse_args().prepare:
        prepare()
    print(toy())
