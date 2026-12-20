"""用内存样例检查 Conda 环境和本项目依赖，不读取求职数据。"""
import os
import sys
from importlib import import_module
from importlib.metadata import version
from io import BytesIO
from pathlib import Path


def configure_cache():
    sys.dont_write_bytecode = True
    if os.name != "nt":
        return
    root = Path(r"D:\AI\temp")
    if root.resolve() != root:
        raise RuntimeError("D 盘临时目录存在重定向，请先检查路径")
    current = Path(os.environ.get("TEMP") or root).resolve()
    fallback = (current if root in current.parents else
                root / "jobmatch_runtime" / f"check_env_{os.getpid()}")
    for key in ("TEMP", "TMP", "TMPDIR", "XDG_CACHE_HOME", "MPLCONFIGDIR",
                "JOBLIB_TEMP_FOLDER", "IPYTHONDIR", "JUPYTER_CONFIG_DIR",
                "JUPYTER_DATA_DIR", "JUPYTER_RUNTIME_DIR", "SQLITE_TMPDIR"):
        dest = Path(os.environ.get(key) or fallback).resolve()
        if not dest.is_relative_to(root) or dest == root:
            dest = fallback.resolve()
        if not dest.is_relative_to(root) or dest == root:
            raise RuntimeError(f"{key} 未指向 D 盘专用临时目录")
        dest.mkdir(parents=True, exist_ok=True)
        os.environ[key] = str(dest)
    os.environ["STREAMLIT_BROWSER_GATHER_USAGE_STATS"] = "false"


def main():
    configure_cache()
    prefix = Path(sys.prefix)
    print(f"解释器 {sys.executable}，Python {sys.version.split()[0]}")
    if sys.version_info < (3, 11):
        raise SystemExit("需要 Python 3.11 或更高版本")
    if not (prefix / "conda-meta" / "history").is_file():
        raise SystemExit("当前解释器不在 Conda 环境中，请先运行 conda activate jobmatch")
    if prefix.name.lower() != "jobmatch":
        print(f"提示：正在检查 {prefix.name}，请确认这是你想使用的环境。")

    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE sample AS SELECT 42 AS value")
        db.commit()
        data = db.serialize()
        db.execute("DROP TABLE sample")
        db.deserialize(data)
        if db.execute("SELECT value FROM sample").fetchone() != (42,):
            raise RuntimeError("SQLite 内存反序列化失败")
    print(f"SQLite {sqlite3.sqlite_version}，反序列化通过")

    for package in ("numpy", "pandas", "scipy", "scikit-learn", "pyarrow", "lightgbm",
                    "matplotlib", "seaborn", "plotly", "streamlit", "python-docx", "pypdf", "ipykernel"):
        module = {"scikit-learn": "sklearn", "python-docx": "docx"}.get(package, package)
        import_module(module)
        print(f"{package} {version(package)}")

    import lightgbm as lgb
    import numpy as np
    import pandas as pd
    from docx import Document
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import average_precision_score, ndcg_score

    jobs = pd.DataFrame({"岗位": ["视觉算法", "相机视觉", "财务审计", "财务核算"],
                         "编码": ["001", "002", "003", "004"]})
    raw = jobs.to_parquet(engine="pyarrow", index=False)
    pd.testing.assert_frame_equal(jobs, pd.read_parquet(BytesIO(raw), engine="pyarrow"))
    print("Parquet 中文与前导零读写通过")

    x = TfidfVectorizer(analyzer="char", ngram_range=(2, 3)).fit_transform(jobs["岗位"])
    y = np.array([1, 1, 0, 0])
    prob = LogisticRegression().fit(x, y).predict_proba(x)[:, 1]
    metrics = [average_precision_score(y, prob), ndcg_score(y[None, :], prob[None, :], k=2)]
    if not np.allclose(metrics, 1):
        raise RuntimeError("合成样例未得到预期排序")
    print("中文 TF-IDF、逻辑回归、AP 和 NDCG 计算通过")

    features = x.toarray()
    model = lgb.train({"objective": "binary", "min_data_in_leaf": 1, "min_data_in_bin": 1,
                       "num_threads": 1, "verbosity": -1}, lgb.Dataset(features, label=y),
                      num_boost_round=2)
    pred = model.predict(features, num_threads=1)
    if not np.isfinite(pred).all() or np.ptp(pred) == 0:
        raise RuntimeError("LightGBM 预测异常")
    print("LightGBM 本机动态库、训练与预测通过")

    doc = Document()
    doc.add_paragraph("项目经历")
    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    if Document(buf).paragraphs[0].text != "项目经历":
        raise RuntimeError("Word 文档回读失败")
    print("Word 中文内存读写通过。环境检查完成，以上均为合成样例。")


if __name__ == "__main__":
    main()
