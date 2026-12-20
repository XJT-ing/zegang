"""Rebuild the offline reader from a pinned npm install. Never runs during a page build.

npm install --prefix <temp> --registry=https://registry.npmjs.org/ --ignore-scripts --no-fund --no-audit pdfjs-dist@6.5.438 esbuild@0.28.2
python -B -m tools.pack_pdfjs <temp>
"""
import argparse
from base64 import b64encode
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess

VERSION = "6.5.438"
INTEGRITY = "sha512-vg8Pw1x+AFKy4AMDvhuWl5cOYV8d698UoEANoFFhc79hqXDnZQqnOXoxw3HG907WHOg1JYOvLhP756boddFxpA=="
TARGET = Path(__file__).resolve().parents[1]/"vendor"/"pdfjs"
MAPS = ("Adobe-GB1-UCS2", "UniGB-UCS2-H", "UniGB-UTF16-H", "GB-EUC-H", "GBK-EUC-H",
        "GBKp-EUC-H", "GBK2K-H", "GBpc-EUC-H", "Adobe-CNS1-UCS2", "UniCNS-UCS2-H", "ETen-B5-H")


def pack(prefix):
    packages = json.loads((prefix/"package-lock.json").read_text("utf8"))["packages"]
    source = prefix/"node_modules"/"pdfjs-dist"
    package = packages["node_modules/pdfjs-dist"]
    if (package["version"] != VERSION or package["integrity"] != INTEGRITY
            or packages["node_modules/esbuild"]["version"] != "0.28.2"):
        raise ValueError("Unexpected npm release")
    # Everything runs in one dedicated local worker. PDF.js uses its in-process
    # message handler, not a second thread with an externally loaded URL.
    entry = b"""
import { getDocument } from 'pdfjs-dist/legacy/build/pdf.min.mjs';
import { WorkerMessageHandler } from 'pdfjs-dist/legacy/build/pdf.worker.min.mjs';
self.pdfjsWorker = { WorkerMessageHandler };
self.readPdf = getDocument;
"""
    build = """const esbuild=require('esbuild');
const bundle=esbuild.buildSync({stdin:{contents:require('fs').readFileSync(0,'utf8'),resolveDir:process.cwd()},
  format:'iife',bundle:true,platform:'browser',target:'es2022',minify:true,write:false,legalComments:'inline',
  banner:{js:'self.window=self;'},define:{'import.meta.url':'self.location.href'}});
process.stdout.write(bundle.outputFiles[0].contents);"""
    code = subprocess.run(["node", "-e", build], input=entry, cwd=prefix, check=True, stdout=subprocess.PIPE).stdout
    cmaps = {name+".bcmap": b64encode((source/"cmaps"/(name+".bcmap")).read_bytes()).decode("ascii")
             for name in MAPS}
    notice = (f"PDF.js {VERSION} (https://github.com/mozilla/pdf.js) | Copyright 2024 Mozilla Foundation\n"
              "Repackaged the legacy browser and worker modules with esbuild for offline text extraction.\n"
              f"npm pdfjs-dist {INTEGRITY}\n\n" + (source/"LICENSE").read_text("utf8")
              + "\nAdobe CMaps\n" + (source/"cmaps"/"LICENSE").read_text("utf8"))
    payload = (b"/*\n" + notice.encode("utf8") + b"\n*/\n" + code +
               b"\nself.localCMaps=" + json.dumps(cmaps, separators=(",", ":")).encode("ascii") + b";\n")
    blob = gzip.compress(payload, compresslevel=9, mtime=0)
    TARGET.mkdir(exist_ok=True, parents=True)
    (TARGET/"NOTICE.txt").write_bytes(("\n".join(line.rstrip() for line in notice.splitlines()).rstrip()+"\n").encode("utf8"))
    (TARGET/"reader.js.gz").write_bytes(blob)
    print("reader.js.gz", len(blob), sha256(blob).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("prefix", type=Path)
    pack(parser.parse_args().prefix.resolve())
