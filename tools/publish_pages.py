"""Publish just the tested day-to-day market refresh. Never add an entire working tree."""
import argparse
import json
import subprocess
import time
from pathlib import Path

from .build_portable import ROOT, OFFLINE, embedded_feed, render
from .check_deployment import SITE, checked_html, verify_pages
from .update_market import classroom

ORIGIN = "https://github.com/XJT-ing/zegang.git"
FILES = (OFFLINE.name, "docs/index.html", "docs/study.html", "results/classroom/当前岗位实验.json")


def git(*args):
    return subprocess.run(["git","-c","core.quotepath=false","-c","credential.helper=",
                           "-c","credential.helper=!gh auth git-credential",*args],
                          check=True,cwd=ROOT,stdout=subprocess.PIPE,encoding="utf8").stdout.strip()


def check():
    if Path(git("rev-parse","--show-toplevel")).resolve() != ROOT or git("branch","--show-current") != "main":
        raise ValueError("请在择岗主仓库的 main 分支运行。")
    if git("remote","get-url","--push","--all","origin") != ORIGIN:
        raise ValueError("远端与维护者的发布仓库不一致。")
    if git("diff","--cached","--name-only"):
        raise ValueError("有文件已经暂存，先处理它们再发布。")
    if git("diff","--name-only","--","docs/sw.js","docs/.nojekyll"):
        raise ValueError("离线缓存代码已改变，需单独检查并提交。")
    data = checked_html()
    feed = embedded_feed()
    if render(feed)[1] != data:
        raise ValueError("当前源码和页面不一致，请重新构建。")
    snapshot = ROOT/"Dataset"/"market"/"current.json"
    if snapshot.exists():
        doc=json.loads(snapshot.read_text("utf8"))
        if doc["version"]!=feed["version"] or doc["jobs"]!=feed["jobs"]:
            raise ValueError("岗位快照与网页不一致，请重新构建。")
    classroom(check=True)
    print("待发布版本",feed["version"],feed["as_of"],len(feed["jobs"]),"个岗位。")
    return feed


def publish():
    feed=check()
    head=git("rev-parse","HEAD")
    remote=git("ls-remote","--heads","origin","refs/heads/main").split()
    if not remote or remote[0]!=head:
        raise ValueError("本地和远端提交不同，请先核对同步状态。不会覆盖远端。")
    changes=git("diff","--name-only","HEAD","--",*FILES)
    if not changes:
        print("已提交的岗位页面没有变化，固定二维码继续有效。")
        return
    if set(changes.splitlines())!=set(FILES):
        raise ValueError("日常换批需要同步两个工作台入口、课堂页和实验记录。其他改动请单独核对。")
    print("将向 XJT-ing/zegang 公开工作台、课堂页与实验记录，含岗位摘要和相关投影参数。")
    if input("确认本次内容可以公开后，输入 Y 并回车发布。其他输入退出  ").strip().lower()!="y":
        return
    if check()!=feed or git("rev-parse","HEAD")!=head:
        raise ValueError("文件或分支在确认时发生变化，已停止。")
    git("commit","--only","-m",f"更新岗位快照 {feed['as_of']} · {feed['version']}","--",*FILES)
    git("push","origin","HEAD:refs/heads/main")
    print("已推送，正在等待 Pages 更新。")
    for _ in range(15):
        time.sleep(8)
        try:
            verify_pages()
        except (OSError,ValueError):
            continue
        print("网站已核验，二维码无需更换。",SITE)
        return
    print("已推送，暂未确认线上版本。请检查 GitHub Pages 构建和网络状态。")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    from .update_market import scratch
    try:
        with scratch():
            check() if args.check else publish()
    except (OSError,ValueError,subprocess.CalledProcessError) as exc:
        print("未能确认发布成功。请检查 Git 状态和网络。",exc)
        raise SystemExit(1)
