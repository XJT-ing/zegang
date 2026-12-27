"""Start the independent local laboratory from the project root."""
import argparse
import webbrowser

from .engine import Lab, DEFAULT_DEGREE, DEFAULT_PAY
from .server import make_server, HOST, STATIC, ASSETS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="核验本机输入，不启动服务")
    parser.add_argument("--port", type=int, default=0, help="默认随机分配可用端口")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("端口超出范围")
    print("正在核对冻结模型、六例验证回放和实验汇总…", flush=True)
    try:
        lab = Lab()
        for filename, _ in ASSETS.values():
            if not (STATIC / filename).is_file():
                raise FileNotFoundError(filename)
        if args.check:
            lab.compare(DEFAULT_DEGREE, DEFAULT_PAY)
            print("六例四模型回放、同人排名、双岗特征、归档贡献与发布区间检查通过。")
            return
        with make_server(lab, args.port) as server:
            url = f"http://{HOST}:{server.server_port}/"
            print(f"择岗 · 机器学习预测实验室  {url}\n请保留本窗口，按 Ctrl+C 停止。", flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            server.serve_forever()
    except KeyboardInterrupt:
        print("已关闭预测实验室。")
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"启动失败，请检查 jobmatch 环境、本机实验存档或端口。\n{exc}\n")


if __name__ == "__main__":
    main()
