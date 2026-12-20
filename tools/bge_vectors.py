"""Opt-in download and local CPU encoding of the frozen, fictional campus study only."""
from hashlib import sha256
import os
from pathlib import Path

import numpy as np

REVISION = "75c43b069aac4d136ba6bc1122f995fedcfd2781"
REPO = "Xenova/bge-small-zh-v1.5"
ASSETS = {
    "tokenizer.json": (439125, "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26"),
    "onnx/model.onnx": (94851877, "69a0b846f4f116b5e6aabf9546ea6754d02264f3211a13a1bd69b31b8040749a"),
}


def get_assets(fetch=False):
    root = Path(os.environ["TEMP"]).absolute()
    if root.resolve() != root or (os.name == "nt" and Path(r"D:\AI\temp") not in root.parents):
        raise ValueError("请先指定 D 盘下独立任务临时目录")
    folder = root / "bge-zh"
    if folder.resolve() != folder:
        raise ValueError("模型文件夹被重定向")
    if fetch:
        folder.mkdir(exist_ok=True, parents=True)
    paths = []
    for name, (size, expected) in ASSETS.items():
        path = folder / Path(name).name
        if path.resolve() != path:
            raise ValueError("模型文件被重定向")
        if not path.exists() and fetch:
            import requests
            # Only fixed artifact URLs. Neither the profile nor any JD is sent.
            response = requests.get(f"https://huggingface.co/{REPO}/resolve/{REVISION}/{name}",
                                    timeout=(15, 100))
            response.raise_for_status()
            if len(response.content) != size or sha256(response.content).hexdigest() != expected:
                raise ValueError("模型下载摘要不一致")
            with path.open("xb") as f:
                f.write(response.content)
        if path.stat().st_size != size or sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("已下载的文件损坏，请另建临时目录")
        paths.append(path)
    return paths


def encode(texts, *, fetch=False):
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tokenizer_file, model = get_assets(fetch)
    tok = Tokenizer.from_file(str(tokenizer_file))
    tok.enable_truncation(max_length=256)
    tok.enable_padding(pad_id=0, pad_token="[PAD]")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
    vectors = []
    for start in range(0, len(texts), 4):
        batch = tok.encode_batch(texts[start:start + 4])
        feeds = {"input_ids": [x.ids for x in batch],
                 "attention_mask": [x.attention_mask for x in batch],
                 "token_type_ids": [x.type_ids for x in batch]}
        inputs = {x.name: np.asarray(feeds[x.name], dtype=np.int64) for x in session.get_inputs()}
        hidden = session.run(["last_hidden_state"], inputs)[0]
        cls = hidden[:, 0, :]
        vectors.append(cls / np.linalg.norm(cls, axis=1, keepdims=True))
    return np.vstack(vectors)
