"""Step 8 offline integrity review. No Git write, web request, or full SHAP recalculation."""
import argparse
from importlib.metadata import version
from pathlib import Path
import re

import numpy as np
import pandas as pd

from . import rf02_results as R
from .rf02_nodes import D, OUT, V, digest, read, require, save

REPORT = V.ROOT/"文档/研究/RF02_步骤3-8_实验结果与图表解读.md"
FINAL = OUT/"final_checks.json"


def verify_protected():
    start = read(OUT/"protected_start.json")
    for group in ("changes", "protected"):
        for name, h in start[group].items():
            V.F.verify_hash(V.ROOT/name, h)
    # Verify the existing Step 1 snapshot without copying any legacy page.
    expected = read(V.PARENT/"inputs.json")
    live = D.snapshot()
    require(len(live) == len(expected) == 79 and set(live) == set(expected)
            and sorted(k for k in live if live[k] != expected[k]) == [V.PAGE], "旧版摘要差异超出课堂页")
    V.F.verify_hash(V.BACKUP, expected[V.PAGE])
    require(live[V.PAGE] == read(OUT/"checks.json")["legacy"]["live_sha256"], "当前课堂页变化")
    publication = V.publication_check()
    market = read(V.ROOT/"Dataset/market/current.json")
    classroom = read(V.ROOT/"results/classroom/当前岗位实验.json")
    require(market["version"] == classroom["version"] == "43841848c568"
            and market["as_of"] == classroom["as_of"] == "2026-12-21"
            and len(market["jobs"]) == classroom["ranking"]["pool"] == 420, "网页或岗位快照变化")
    git = read(OUT/"git_sync.json")
    require(publication["remote_at_start"] == git["remote_main"] == git["local_after"]
            and publication["base"] == git["local_before"] == start["head"]
            and git["ahead_behind_after"] == [0, 0] and not git["staged_after"]
            and git["verified_blobs"] == publication["matched"] == 44, "Git 同步记录不符")
    return dict(original_changes=len(start["changes"]), protected_files=len(start["protected"]),
                market_version=market["version"], jobs=len(market["jobs"]), page_archive_matches=True,
                legacy_unchanged=78, published_matches=publication["matched"], local_after=git["local_after"])


def verify_links():
    n = 0
    for doc in [REPORT, OUT/"复核说明.md", OUT/"README.md"]:
        for link in re.findall(r"\]\(([^)]+)\)", doc.read_text(encoding="utf8")):
            if link.startswith(("http://", "https://", "#")):
                continue
            target = (doc.parent/link.split("#")[0]).resolve()
            require(target.is_relative_to(V.ROOT) and target.exists(), f"失效的本地索引 {doc.name} {link}")
            n += 1
    return n


def verify_totals():
    seen = pd.read_csv(OUT/"job_seen.csv").set_index("layer")
    np.testing.assert_array_equal(seen.loc[["seen", "unseen", "all"], ["pairs", "positives"]],
                                  [[41166, 6039], [31728, 3763], [72894, 9802]])
    expected = {"importance": 35, "groups": 7, "directions": 22, "comparison": 42,
                "case_paths": 420, "case_groups": 54}
    for name, n in expected.items():
        require(len(pd.read_csv(OUT/(name+".csv"))) == n, f"{name} 行数不符")
    fig_count = len(list((OUT/"figures").glob("*.png")))
    require(fig_count == 10 and len(list((OUT/"batches").glob("*.npz"))) == 143, "批次或图数不符")
    return dict(step2_covered=True, tables=expected, figures=fig_count, batches=143)


def run(verify):
    prior = verify_protected()
    R.run("all", True)
    inventory = verify_totals()
    paths = [REPORT, *sorted((V.ROOT/"tools").glob("rf02_*.py")), V.ROOT/"tests/test_rf02_shap.py",
             V.ROOT/"tools/report_shap.py", V.ROOT/"tools/verify_rf02_inputs.py", V.ROOT/"tools/job_seen.py",
             V.ROOT/"tests/test_job_seen.py", OUT/"batches/config.json",
             *[p for p in sorted(OUT.iterdir()) if p.is_file() and p != FINAL]]
    # path_checks.json and step*_checks.json contain the per-batch and figure digests.
    manifest = dict(run=V.RUN, plan_sha256=digest(V.PLAN), inputs=digest(OUT/"manifest.json"),
                    environment={**read(OUT/"manifest.json")["frozen_versions"],
                                 **{k: version(k) for k in ("matplotlib", "pillow", "threadpoolctl")}},
                    shap=read(OUT/"pilot_checks.json")["identity"]["shap"], steps_passed=list(range(1, 9)),
                    links=verify_links(), protected=prior, inventory=inventory,
                    local_sha256={p.relative_to(V.ROOT).as_posix(): digest(p) for p in paths},
                    experimental_failures=[], unfinished=[], independent_test_details_accessed=False,
                    refit=False, thresholds_changed=False, pushed=False)
    save(FINAL, manifest, verify)
    print("复核通过，前两步原件、节点、全部批次、统计表、十幅图、文档链接和 Git 同步存档一致。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--verify", action="store_true")
    run(parser.parse_args().verify)
