"""Bounded local OCR. Only an explicitly selected image store may supply bytes."""
from __future__ import annotations

import hashlib
import io
from functools import lru_cache
from http.client import HTTPException
from importlib.metadata import version
from typing import TypedDict
from urllib import parse, request

from tools.fact_graph.review import hash_of
from tools.metric_graph.sources import require

from .image_questions import matches

LIMIT = 3

MAX_BYTES = 16 * 1024 * 1024


class Region(TypedDict):
    text: str
    box: list[int]
    confidence: float


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("Image store redirect")


def download(url, hosts):
    require(isinstance(url, str), "Invalid URL")
    parts = parse.urlsplit(url)
    require(parts.scheme == "https" and parts.netloc in hosts and parts.hostname == parts.netloc
            and not parts.query and not parts.fragment and not parts.username, "Unexpected image origin")
    url = parse.urlunsplit(parts._replace(path=parse.quote(parts.path, safe="/%")))
    with request.build_opener(NoRedirect()).open(url, timeout=15) as resp:
        data = resp.read(MAX_BYTES + 1)
    require(0 < len(data) <= MAX_BYTES, "Image outside size limit")
    return data


def engine_id():
    return hash_of(["original-regions/v1", {p: version(p) for p in (
        "rapidocr-onnxruntime", "onnxruntime", "Pillow", "opencv-python-headless", "numpy")}])


@lru_cache(maxsize=1)
def _engine():
    import cv2
    from rapidocr_onnxruntime import RapidOCR

    cv2.setNumThreads(1)
    return RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)


def recognize(data):
    import numpy as np
    from PIL import Image

    try:
        source = Image.open(io.BytesIO(data))
    except Image.DecompressionBombError as exc:
        raise ValueError("Too many pixels") from exc
    with source as img:
        width, height = img.size
        require(width * height <= 18000000, "Too many pixels")
        preview = getattr(img, "is_animated", False)
        # Never pass user-controlled paths or scripts to the recognition engine.
        pixels = np.ascontiguousarray(np.asarray(img.convert("RGB"))[:, :, ::-1])
        engine = _engine()
        try:
            items, _ = engine(pixels, use_cls=False)
        except Exception as exc:
            # The optional native runtime uses backend-specific inference errors.
            raise RuntimeError("OCR failed") from exc
    regions = []
    for corners, text, score in items or []:
        x, y = zip(*corners)
        regions.append(Region(text=text, confidence=round(float(score), 4),
                              box=[round(float(a)) for a in (min(x), min(y), max(x), max(y))]))
    return dict(size=[width, height], preview=preview, regions=regions)


def scan(snapshot, hosts, engine, fetch=download, ocr=recognize, previous=None, previous_input=None):
    require(snapshot["schema"] == "image-input/v1" and engine and hosts, "Missing scan configuration")
    prior = previous["pages"] if previous and previous["engine"] == engine else {}
    index = {}
    if previous_input:
        require(previous and previous["input"] == hash_of(previous_input), "Wrong cache input")
        if prior and previous_input["batch"] == snapshot["batch"]:
            for p in previous_input["products"]:
                for picture in p["pictures"]:
                    index[hash_of(picture)] = previous["files"][str(picture["id"])]["sha256"]
    pages, files, order = {}, {}, []
    for p in snapshot["products"]:
        pending = p["questions"].copy()

        # Prefer cached pages answering remaining questions. Never spend a slot
        # on another copy of text already found while a different answer is known.
        pool = p["pictures"].copy()
        known = {}
        for pic in pool:
            page = prior.get(index.get(hash_of(pic)))
            known[pic["id"]] = {q["field"] for q in pending if page and any(matches(q, page["regions"]))}
        for pos in range(len(pool)):
            remaining = {q["field"] for q in pending}
            picture = (max(pool, key=lambda x: len(known[x["id"]] & remaining))
                       if remaining and pos < LIMIT else pool[0])
            pool.remove(picture)
            key = str(picture["id"])
            order.append(key)
            require(key not in files, "Duplicate image id")
            if not pending or pos >= LIMIT:
                files[key] = dict(sha256=None, status="skipped")
                continue
            try:
                digest = index.get(hash_of(picture))
                if not digest:
                    data = fetch(picture["image_url"], hosts)
                    digest = hashlib.sha256(data).hexdigest()
                    if digest not in pages and digest not in prior:
                        pages[digest] = ocr(data)
                if digest not in pages:
                    pages[digest] = prior[digest]
                files[key] = dict(sha256=digest, status="read")
                pending = [q for q in pending if not any(matches(q, pages[digest]["regions"]))]
            except (OSError, ValueError, RuntimeError, SyntaxError, OverflowError, HTTPException) as exc:
                files[key] = dict(sha256=None, status=type(exc).__name__)
    return dict(schema="image-ocr/v1", input=hash_of(snapshot), engine=engine,
                order=order, files=files, pages=pages)
