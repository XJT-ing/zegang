"""离线检验两个开源组件。只使用自拟简历，不向外部服务发送内容。"""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "third_party/resume_builder_cn/scripts"
VALIDATOR = ROOT / "third_party/resumeforge/scripts/validate_resume.py"


def run(script, *args, expected=0):
    p = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", script, *args],
                       check=False, capture_output=True, encoding="utf-8", timeout=30)
    if p.returncode != expected:
        raise RuntimeError(p.stderr or p.stdout)
    return p.stdout


def test(folder):
    def write(name, obj):
        (folder / name).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")

    def step(script, dest, **inputs):
        args = []
        for name, filename in inputs.items():
            args.extend(["--" + name, folder / filename])
        out = folder / dest
        run(BUILDER / (script + ".py"), *args, "--out", out)
        return json.loads(out.read_text("utf-8"))

    def read_rows(name):
        with (ROOT / "Dataset/supplement" / name).open(encoding="utf-8") as f:
            return [json.loads(line) for line in f]

    ids = {j["job_id"] for j in read_rows("demo_12.jsonl")}
    jobs = [j for j in read_rows("internships.jsonl") if j["job_id"] in ids]
    if len(jobs) != 12:
        raise RuntimeError("演示岗位缺失")
    write("jobs.json", {"sources": [
        {"source_id": j["job_id"], "raw_text": j["requirements"], "credibility": "D",
         "url_or_description": j["url"]} for j in jobs]})
    extracted = step("extract_job_requirements", "preview.json", sources="jobs.json")["requirements"]
    matched = {r["source_id"] for r in extracted}
    if not matched or not matched <= ids:
        raise RuntimeError("实际岗位提取结果异常")
    print(f"实际快照中 {len(matched)}/12 个演示岗位提取到候选要求，共 {len(extracted)} 条，尚需人工校正。")

    source = "使用 Python 处理相机图像并完成图像分析。"
    write("source.json", {"sources": [{
        "source_id": "job-demo", "credibility": "D",
        "url_or_description": "自拟案例", "raw_text": "熟悉 Python 图像分析。熟悉 TensorRT 推理加速。"}]})
    write("facts.json", {"evidence": [{
        "evidence_id": "F1", "title": "图像分析", "description": source,
        "verification_status": "confirmed", "proof_source": "user_provided", "proof_reference": "自拟经历 1"
    }, {
        "evidence_id": "F2", "description": "没有使用过 TensorRT。", "resume_usable": False
    }]})
    reqs = step("extract_job_requirements", "reqs.json", sources="source.json")["requirements"]
    target = next(r["requirement_id"] for r in reqs if "Python" in r["requirement_text"])
    matrix = step("score_candidate_match", "matrix.json", requirements="reqs.json", evidence="facts.json")
    if {m["evidence_id"] for m in matrix["matches"]} != {"F1"}:
        raise RuntimeError("否定经历未被排除")
    ranked = step("rank_resume_experiences", "ranked.json", evidence="facts.json", matrix="matrix.json")
    if ranked["ranking"][0]["evidence_id"] != "F1":
        raise RuntimeError("经历排序异常")
    write("bullets.json", {"bullets": [{"bullet_id": "B1", "resume_content": source,
                                         "requirement_ids": [target], "evidence_ids": ["F1"]}]})
    trace = step("generate_traceability_table", "trace.json", sources="source.json",
                 evidence="facts.json", matrix="matrix.json", requirements="reqs.json",
                 bullets="bullets.json")["traceability"]
    if len(trace) != 1 or trace[0]["trace_path"] != f"B1 -> F1 -> {target} -> job-demo":
        raise RuntimeError("来源链错误")
    print("自拟案例的句子、经历、岗位要求与来源已关联。否定经历由输入显式排除。")
    draft, original = folder / "draft.md", folder / "original.md"
    original.write_text(source, encoding="utf-8")
    draft.write_text("## 项目经历\n- " + source + "处理速度提升 37%。", encoding="utf-8")
    report = json.loads(run(VALIDATOR, "--resume", draft, "--source", original, "--json", expected=1))
    if not any(i["rule_id"] == "R04_NUMBER_FABRICATION" for i in report["findings"]):
        raise RuntimeError("未检出无来源的业绩数字")
    print("已识别故意新增、无依据的“提升 37%”。")


def main():
    base = Path(r"D:\AI\temp") if os.name == "nt" else Path(tempfile.gettempdir())
    base.mkdir(parents=True, exist_ok=True)
    if base.is_symlink() or (os.name == "nt" and base.resolve() != base):
        raise RuntimeError("临时目录含重定向，请检查")
    folder = Path(tempfile.mkdtemp(prefix="job_demo_", dir=base)).resolve()
    for name in ("TEMP", "TMP", "TMPDIR", "XDG_CACHE_HOME", "PYTHONPYCACHEPREFIX"):
        os.environ[name] = str(folder)
    try:
        test(folder)
    finally:
        known = {"jobs.json", "preview.json", "source.json", "facts.json", "reqs.json",
                 "matrix.json", "ranked.json", "trace.json", "bullets.json", "draft.md", "original.md"}
        if folder.parent == base.resolve() and folder.resolve() == folder:
            for entry in folder.iterdir():
                if (entry.name in known and entry.is_file() and not entry.is_symlink()
                        and entry.resolve().parent == folder and entry.stat().st_nlink == 1):
                    entry.unlink()
            if not any(folder.iterdir()):
                folder.rmdir()


if __name__ == "__main__":
    main()
