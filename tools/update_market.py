"""Manual refresh using jobmatch, without PowerShell profiles or policy changes."""
import argparse
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import stat
from uuid import uuid4


@contextmanager
def scratch():
    """Only remove regular files created in this invocation's own, new directory."""
    base = Path(r"D:\AI\temp")
    if os.name != "nt":
        raise OSError("请在配置了 jobmatch 的 Windows 电脑运行")
    for parent in (base.parent, base):
        if parent.is_symlink() or parent.is_junction() or parent.resolve() != parent:
            raise ValueError("请确认临时目录没有重定向")
        parent.mkdir(exist_ok=True)
    root = base / ("zegang_refresh_" + uuid4().hex)
    root.mkdir(exist_ok=False)
    keys = ("TEMP", "TMP", "TMPDIR", "XDG_CACHE_HOME", "JOBLIB_TEMP_FOLDER", "SQLITE_TMPDIR",
            "MPLCONFIGDIR", "NUMBA_CACHE_DIR", "PIP_CACHE_DIR", "PYTHONPYCACHEPREFIX", "HF_HOME")
    before = {k: os.environ.get(k) for k in keys}
    for k in keys:
        os.environ[k] = str(root)

    def clean(path):
        try:
            info = path.lstat()
            if (info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or path.resolve(strict=True) != path or base not in path.parents
                    or (path != root and root not in path.parents)):
                return
            if stat.S_ISDIR(info.st_mode):
                for child in list(path.iterdir()):
                    clean(child)
                if not any(path.iterdir()):
                    path.rmdir()
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                path.unlink()
        except OSError:
            # A locked browser file may still be in use.
            return

    try:
        yield root
    finally:
        for k, old in before.items():
            if old is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = old
        clean(root)
        if root.exists():
            print("临时目录有链接或占用项，已保留", root)


def refresh(check=False):
    from tools.market_collect import CHINA, SOURCES, collect, private_folder
    from tools.market_details import enhance
    from tools.market_boards import collect_boards
    from tools.market_snapshot import compose, read_snapshot, save, CURRENT
    from tools.build_portable import package

    folder = private_folder()
    if check:
        from tools.diagnosis_model import public_feed, evaluate
        from tools.build_portable import bundle, single
        from tools.check_deployment import checked_html
        feed = public_feed()
        report = evaluate(feed)
        if checked_html() != single(bundle(feed)[0]).encode("utf8"):
            raise ValueError("择岗.html 与当前岗位库或界面版本不同，请运行 python -B -m tools.build_portable。")
        print("离线自检通过，择岗.html 与当前岗位库一致", report["version"], report["jobs"], "个岗位。未访问招聘网站或修改快照。")
        return
    listings, verified = folder/"listings", folder/"verified"
    before = read_snapshot() if CURRENT.exists() else {}
    collect(listings, SOURCES.keys())
    enhance([listings], verified, maximum=370)
    boards = folder / "boards"
    collect_boards(boards)
    packets = [json.loads(file.read_text("utf8")) for d in (verified, boards) for file in sorted(d.glob("*.json"))]
    after = compose(packets, before, datetime.now(CHINA).date())
    if sum(bool(p["rows"]) for p in packets)<3 or after["stats"]["received"] < 30:
        raise RuntimeError("未获得足够的来源，上一版本保留。请检查官网布局或连接。")
    save(after)
    print(after["stats"])
    package()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="只检查运行环境、当前快照和模型")
    options = parser.parse_args()
    with scratch():
        refresh(check=options.check)
