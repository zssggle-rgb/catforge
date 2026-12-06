"""Local CPU text embeddings for symmetric, cross-SKU claim comparison."""

import hashlib
import json
import sqlite3
from pathlib import Path

import numpy as np


class Encoder:
    def __init__(self, directory, cfg):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.cfg = cfg
        for role in ("model", "tokenizer"):
            file = directory / cfg[role]["file"]
            if hashlib.sha256(file.read_bytes()).hexdigest() != cfg[role]["sha256"]:
                raise ValueError(f"{role} 文件摘要不符")
        self.tokenizer = Tokenizer.from_file(str(directory / cfg["tokenizer"]["file"]))
        self.tokenizer.enable_padding()
        self.tokenizer.enable_truncation(max_length=cfg["max_tokens"])
        options = ort.SessionOptions()
        options.intra_op_num_threads = cfg["threads"]
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(directory / cfg["model"]["file"]), sess_options=options,
                                            providers=["CPUExecutionProvider"])
        identity = [cfg["model"]["sha256"], cfg["tokenizer"]["sha256"], cfg["max_tokens"],
                    "cls-l2-v1", ort.__version__]
        self.namespace = hashlib.sha256(json.dumps(identity).encode()).hexdigest()

    def encode(self, texts):
        tokens = self.tokenizer.encode_batch(texts)
        if any(t.overflowing for t in tokens):
            raise ValueError("卖点超过模型上下文")
        inputs = {"input_ids": [t.ids for t in tokens], "attention_mask": [t.attention_mask for t in tokens],
                  "token_type_ids": [t.type_ids for t in tokens]}
        feed = {v.name: np.asarray(inputs[v.name], dtype=np.int64) for v in self.session.get_inputs()}
        hidden, = self.session.run(["last_hidden_state"], feed)
        vectors = hidden[:, 0, :]
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def cached_vectors(texts, encoder, cache_path, batch_size):
    if batch_size < 1 or not texts:
        raise ValueError("编码批量和条目数必须为正")
    Path(cache_path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(cache_path, timeout=60)
    try:
        db.execute("CREATE TABLE IF NOT EXISTS embeddings (model TEXT, text TEXT, vector BLOB NOT NULL, "
                   "PRIMARY KEY(model,text)) WITHOUT ROWID")
        known, pending = {}, []
        for text in dict.fromkeys(texts):
            row = db.execute("SELECT vector FROM embeddings WHERE model=? AND text=?",
                             (encoder.namespace, text)).fetchone()
            if row:
                known[text] = np.frombuffer(row[0], dtype="<f4")
            else:
                pending.append(text)
        for pos in range(0, len(pending), batch_size):
            batch = pending[pos:pos + batch_size]
            vectors = np.asarray(encoder.encode(batch), dtype="<f4")
            if (vectors.ndim != 2 or len(vectors) != len(batch) or not np.isfinite(vectors).all()
                    or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-4)):
                raise ValueError("模型未返回每条文本的归一化向量")
            with db:
                for text, v in zip(batch, vectors):
                    db.execute("INSERT OR IGNORE INTO embeddings VALUES (?,?,?)",
                               (encoder.namespace, text, v.tobytes()))
                    stored, = db.execute("SELECT vector FROM embeddings WHERE model=? AND text=?",
                                         (encoder.namespace, text)).fetchone()
                    known[text] = np.frombuffer(stored, dtype="<f4")
        matrix = np.stack([known[t] for t in texts])
        if not np.isfinite(matrix).all() or not np.allclose(np.linalg.norm(matrix, axis=1), 1, atol=1e-4):
            raise ValueError("向量缓存不完整")
        return matrix, len(pending)
    finally:
        db.close()
