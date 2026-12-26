"""Step 4. One resumable exact TreeSHAP calculation. Workers hold NumPy arrays only."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import sha256
import os
from time import perf_counter

import numpy as np
import psutil

from . import rf02_kernel as K

BATCH = 512


def init(model):
    global _model
    _model = model


def batch(x):
    t = perf_counter()
    terms = K.explain(_model, x)
    mem = psutil.Process().memory_info()
    return terms, perf_counter()-t, os.getpid(), getattr(mem, "peak_wset", mem.rss)/2**20


def run(verify, workers=8):
    from . import rf02_pilot as P
    from .rf02_nodes import D, H, OUT, archive, digest, payload, read, require, save

    start_time = perf_counter()
    identity, frozen, forest, counts, train, scores, x = P.context()
    P.verify_pilot(identity, forest, scores, x)
    y = scores.RF02.to_numpy()
    direct_error = P.direct(forest, x, y)
    config = dict(identity=identity, pilot_sha256=digest(P.LOG), batch_size=BATCH, rows=len(x))
    stamp = sha256(payload(config)).hexdigest()
    directory = OUT/"batches"
    if not verify:
        directory.mkdir(exist_ok=True)
    save(directory/"config.json", config, verify)
    matrix = np.empty((len(x), 35))
    covered = np.zeros(len(x), dtype=bool)
    logs, queue = {}, {}
    schedule = {i: slice(a, min(a+BATCH, len(x))) for i, a in enumerate(range(0, len(x), BATCH), 1)}

    def inspect(i, new=None):
        sl = schedule[i]
        path = directory/f"{i:03d}.npz"
        fingerprint = D.fingerprint(scores.iloc[sl][D.KEYS])
        if new is not None:
            terms, elapsed, pid, peak = new
            P.score_errors(terms, y[sl], identity["base"])
            checksum = sha256(terms.tobytes()).hexdigest()
            save(path, archive(config=stamp, batch=i, first=sl.start, stop=sl.stop, keys=fingerprint,
                               terms=terms, checksum=checksum, seconds=elapsed, pid=pid, peak_mib=peak))
        with np.load(path, allow_pickle=False) as z:
            terms = z["terms"]
            require(z["config"].item() == stamp and z["keys"].item() == fingerprint
                    and (int(z["batch"]), int(z["first"]), int(z["stop"])) == (i, sl.start, sl.stop)
                    and sha256(terms.tobytes()).hexdigest() == z["checksum"].item()
                    and not covered[sl].any(), "批次重复、行序或参数变化")
            check = P.score_errors(terms, y[sl], identity["base"])
            logs[i] = dict(batch=i, start=sl.start, stop=sl.stop, keys=fingerprint, sha256=digest(path),
                           seconds=float(z["seconds"]), pid=int(z["pid"]), peak_mib=float(z["peak_mib"]), **check)
            matrix[sl] = terms[:, :-1]
            covered[sl] = True
        if new is not None and (len(logs) == 1 or len(logs) % 8 == 0 or len(logs) == len(schedule)):
            print(f"已核验 {len(logs)}/{len(schedule)} 批，{covered.sum()} 行，"
                  f"本次 {perf_counter()-start_time:.1f} 秒", flush=True)

    for i, sl in schedule.items():
        if verify or (directory/f"{i:03d}.npz").exists():
            inspect(i)
        else:
            queue[i] = sl
    reused = len(logs)
    if queue:
        require(1 <= workers <= 12, "工作进程数超出本机预算")
        model = P.assemble(forest, counts)
        print("试算归档、全部冻结分数已核对，待计算批次", len(queue), "并发", workers, flush=True)
        with ProcessPoolExecutor(max_workers=workers, initializer=init, initargs=(model,)) as pool:
            futures = {pool.submit(batch, x.iloc[sl].to_numpy()): i for i, sl in queue.items()}
            for future in as_completed(futures):
                inspect(futures[future], future.result())
    require(covered.all() and len(logs) == len(schedule), "贡献矩阵有缺失")
    with np.load(P.PILOT, allow_pickle=False) as pilot:
        for key, ix in P.samples(identity, len(x)).items():
            np.testing.assert_array_equal(matrix[ix], pilot[key][:, :-1])
    reconstructed = matrix.sum(axis=1)+identity["base"]
    cut = identity["thresholds"]["RF02"]["cut"]
    gap = float(np.max(np.abs(reconstructed-y)))
    require(gap <= 1e-6, "合并后重构失败")
    file = OUT/"contributions.npz"
    if not verify:
        save(file, archive(contributions=matrix, columns=D.FULL, base=identity["base"],
                           validation_keys=identity["validation_keys"], labels=identity["labels"],
                           batches=list(schedule), config=stamp))
    with np.load(file, allow_pickle=False) as z:
        np.testing.assert_array_equal(z["contributions"], matrix)
        require(z["columns"].tolist() == D.FULL and z["base"].item() == identity["base"]
                and z["validation_keys"].item() == identity["validation_keys"] and z["config"].item() == stamp
                and z["labels"].item() == identity["labels"] and z["batches"].tolist() == list(schedule),
                "合并贡献存档错误")
    checks = dict(shape=list(matrix.shape), base=identity["base"], batch_count=len(schedule), config=stamp,
                  direct_error=direct_error, sum_error=gap, pilot_values_identical=True, sha256=digest(file),
                  threshold_flips_if_reconstructed=int(((reconstructed >= cut) != (y >= cut)).sum()),
                  batches=[logs[i] for i in schedule])
    log = OUT/"path_checks.json"
    if not verify and not log.exists():
        save(log, dict(checks=checks, seconds=perf_counter()-start_time, workers=workers,
                       reused_batches=reused, main_peak_mib=H.rss(),
                       largest_worker_peak_mib=max(r["peak_mib"] for r in logs.values())))
    require(read(log)["checks"] == checks, "全量批次复核不符")
    print("已核对 72894 × 35，最大还原误差", gap, "直接回放", direct_error, "秒", perf_counter()-start_time)
    return identity, frozen, forest, train, scores, x, matrix


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--verify", action="store_true")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    run(args.verify, args.workers)
