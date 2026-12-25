"""Check the operator's public HTTPS static files against a local release before making a QR code."""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit, urljoin
import re
import urllib.request
from zipfile import ZipFile

RELEASE=Path(__file__).resolve().parents[1]/"results"/"release"
SINGLE = RELEASE.parents[1]/"择岗.html"
PAGES = SINGLE.parent/"docs"
SITE = "https://xjt-ing.github.io/zegang/"


def checked_html():
    """Match both public/offline entries and the last local build, when available."""
    data = SINGLE.read_bytes()
    if data != (PAGES/"index.html").read_bytes():
        raise ValueError("择岗.html 与 Pages 的入口不一致，请先重建。")
    report = RELEASE/"verification.json"
    if report.is_file() and hashlib.sha256(data).hexdigest() != json.loads(report.read_text("utf8"))["sha256"].get(SINGLE.name):
        raise ValueError("择岗.html 与本机记录不同，请确认构建版本。")
    return data


def address(value):
    url=urlsplit(value.strip())
    host=url.hostname or ""
    if (url.scheme!="https" or url.username is not None or url.password is not None or
            not re.fullmatch(r"[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",host) or url.port not in (None,443)
            or host=="chatgpt.site" or host.endswith((".chatgpt.site",".local",".localhost"))
            or url.query or url.fragment or not re.fullmatch(r"/[a-zA-Z0-9_/-]*",url.path or "/")):
        raise ValueError("请使用网站目录的完整公开 HTTPS 地址，不含账号、参数或文件名。")
    return value.strip().rstrip("/")+"/"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k):
        raise ValueError("网址存在跳转，请先确认最终公开目录。")


def online(url, max_size):
    with urllib.request.build_opener(NoRedirect()).open(url,timeout=14) as response:
        if response.status!=200:
            raise ValueError("访问失败")
        return response.read(max_size+1)


def verify(url, package, fetch=online):
    url=address(url)
    with ZipFile(package) as z:
        if "index.html" not in z.namelist() or z.testzip():
            raise ValueError("请先构建完整发布包。")
        for name in z.namelist():
            if not re.fullmatch(r"[a-zA-Z.0-9_-]+\.(js|css|svg|html)",name):
                raise ValueError("发现非静态文件")
            expected=z.read(name)
            link=url if name=="index.html" else urljoin(url,name)
            if fetch(link,len(expected))!=expected:
                raise ValueError(f"{name} 与本地发布版本不一致。请检查目录、缓存、拦截页和自动压缩设置。")
    return url


def verify_pages(url=SITE, fetch=online):
    """Compare the public directory and the scoped worker, without uploading data."""
    url=address(url)
    if url.lower() != SITE:
        raise ValueError("网址与 XJT-ing/zegang 不符。")
    for name,expected in (("",checked_html()),("sw.js",(PAGES/"sw.js").read_bytes()),
                          ("study.html",(PAGES/"study.html").read_bytes())):
        if fetch(url+name,len(expected))!=expected:
            raise ValueError(f"{name or '首页'} 与本地构建不一致，请检查部署进度和缓存。")
    return url


def qr_png(url):
    import cv2
    cv2.ocl.setUseOpenCL(False)
    for level in (cv2.QRCODE_ENCODER_CORRECT_LEVEL_H, cv2.QRCODE_ENCODER_CORRECT_LEVEL_Q):
        params=cv2.QRCodeEncoder_Params()
        params.correction_level=level
        code=cv2.QRCodeEncoder_create(params).encode(url)
        code=cv2.copyMakeBorder(code,4,4,4,4,cv2.BORDER_CONSTANT,value=255)
        for scale in (4,8,14):
            image=cv2.resize(code,None,fx=scale,fy=scale,interpolation=cv2.INTER_NEAREST)
            if cv2.QRCodeDetector().detectAndDecode(image)[0]!=url:
                break
        else:
            return cv2.imencode(".png",image)[1].tobytes()
    raise ValueError("二维码回读失败，未保存")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--site",help="已上传的 HTTPS 目录")
    parser.add_argument("--market",action="store_true",help="核对近期岗位版，默认核对自编课堂版")
    parser.add_argument("--pages",action="store_true",help="核验择岗 GitHub Pages 固定入口")
    args=parser.parse_args()
    if args.pages:
        url=verify_pages()
        target=PAGES/"qr.png"
        target.write_bytes(qr_png(url))
        print("Pages 首页、课堂页和离线缓存脚本一致，二维码回读通过。",target)
        raise SystemExit(0)
    name="国内静态" if args.market else "课堂演示"
    if not args.site:
        parser.error("请在取得发布网址后提供 --site")
    url=verify(args.site,RELEASE/f"择岗_{name}部署包.zip")
    target=RELEASE/f"择岗_{name}入口.png"
    target.write_bytes(qr_png(url))
    print("版本一致，二维码回读通过。请用手机微信和系统浏览器在不同网络实测。",target)
