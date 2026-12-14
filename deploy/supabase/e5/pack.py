"""Reproducibly pack the pinned multilingual E5 checkpoint. No private inputs."""
import hashlib
import gzip
import json
from pathlib import Path
import struct
import sys
import urllib.request

import numpy as np
from safetensors import safe_open

REV = "fd1525a9fd15316a2d503bf26ab031a61d056e98"
EXPECTED = {"model.safetensors": "1a55775f53449dac10a2bcbc312469fac40b96d53198c407081a831f81c98477",
            "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"}


def source(path):
    if not path.exists():
        urllib.request.urlretrieve(f"https://huggingface.co/intfloat/multilingual-e5-small/resolve/{REV}/{path.name}", path)
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != EXPECTED[path.name]:
            raise ValueError(f"Incorrect pinned {path.name}")
    return path


def vocabulary(path):
    items = json.loads(path.read_bytes())["model"]["vocab"]
    tokens = b"".join(bytes([len(w.encode())]) + w.encode() for w, _ in items)
    scores = b"".join(struct.pack("<f", score) for _, score in items)
    return gzip.compress(scores + tokens, compresslevel=6, mtime=0)


def quantize(a, limit=127):
    scales = np.maximum(np.abs(a).max(axis=1)/np.float32(limit), np.float32(1e-12))
    return scales.astype("<f4"), np.rint(a / scales[:, None]).clip(-limit,limit).astype(np.int8)


def pack(root):
    root.mkdir(exist_ok=True, parents=True)
    vocab = vocabulary(source(root / "tokenizer.json"))
    (root / "vocab.bin").write_bytes(vocab)
    m = safe_open(source(root / "model.safetensors"), framework="np")
    core = bytearray()
    def floats(arr):
        core.extend(arr.astype("<f4").tobytes())
    def norm(key):
        for suffix in ("weight", "bias"):
            floats(m.get_tensor(key+"."+suffix))
    def linear(key):
        scales, matrix = quantize(m.get_tensor(key+".weight"), 31)
        floats(scales)
        # Signed six-bit values in groups of four, three bytes per group.
        v = (matrix.astype(np.uint8).reshape(-1,4) & 63)
        core.extend(np.column_stack([v[:,0] | v[:,1]<<6, v[:,1]>>2 | v[:,2]<<4,
                                    v[:,2]>>4 | v[:,3]<<2]).tobytes())
        floats(m.get_tensor(key+".bias"))
    floats(m.get_tensor("embeddings.position_embeddings.weight")[:64] +
           m.get_tensor("embeddings.token_type_embeddings.weight")[0])
    norm("embeddings.LayerNorm")
    for i in range(12):
        block = f"encoder.layer.{i}."
        for op in ("query", "key", "value"):
            linear(block + "attention.self." + op)
        linear(block+"attention.output.dense")
        norm(block+"attention.output.LayerNorm")
        linear(block+"intermediate.dense")
        linear(block+"output.dense")
        norm(block+"output.LayerNorm")
    (root / "core.bin").write_bytes(core)
    table = m.get_tensor("embeddings.word_embeddings.weight")
    with (root / "words.bin").open("wb") as stream:
        for i in range(0, len(table), 2048):
            scale, vals = quantize(table[i:i+2048])
            stream.write(np.column_stack([scale.view(np.int8).reshape(-1,4), vals]).tobytes())
    for name in ("core", "vocab", "words"):
        path = root / (name+".bin")
        with path.open("rb") as stream:
            print(name, path.stat().st_size, hashlib.file_digest(stream, "sha256").hexdigest())


if __name__ == "__main__":
    pack(Path(sys.argv[1]))
