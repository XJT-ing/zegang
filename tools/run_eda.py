"""Build features, run the comparisons, then render the stand-alone dashboard."""
import argparse
from pathlib import Path
import os
import subprocess
import sys
import time
import json

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description="复现岗位推荐 EDA、特征工程与验证集分析")
    parser.add_argument("--report-only", action="store_true", help="从已有汇总文件重新渲染 HTML")
    parser.add_argument("--reuse-features", action="store_true", help="使用已有特征重新训练并评估")
    args = parser.parse_args()
    steps = ["eda_features", "eda_profile", "eda_evaluate", "eda_stress", "eda_dashboard"]
    if args.report_only:
        steps = steps[-1:]
    elif args.reuse_features:
        steps = steps[1:]
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", OPENBLAS_NUM_THREADS="2",
               OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", NUMEXPR_NUM_THREADS="2")
    timings = {}
    for i, name in enumerate(steps, 1):
        print(f"[{i}/{len(steps)}] {name}", flush=True)
        start = time.perf_counter()
        subprocess.run([sys.executable, "-B", str(HERE/(name+".py"))], check=True, env=env)
        timings[name] = round(time.perf_counter() - start, 2)
        print(name, timings[name], "s", flush=True)
    if len(steps) == 5:
        (HERE.parent/"results"/"eda"/"timing_seconds.json").write_text(
            json.dumps(timings, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
