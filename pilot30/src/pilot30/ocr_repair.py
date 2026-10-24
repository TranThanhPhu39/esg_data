"""Try orientation correction on completed low-confidence OCR pages; retain both passes."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED

import pymupdf as fitz
from PIL import Image

from .common import atomic_json, file_hash, utc_now
from .ocr_batch import _atomic_text, classify_ocr, load_page, parse_tsv, settings_id


def osd_rotation(output):
    angle = re.search(r"^Rotate:\s*(\d+)", output, re.M)
    confidence = re.search(r"^Orientation confidence:\s*([\d.]+)", output, re.M)
    return (int(angle.group(1)), float(confidence.group(1))) if angle and confidence else (0, 0.)


def prefer_retry(original, recognized, quality):
    before = original.get("mean_confidence") or 0
    after = quality.get("mean_confidence") or 0
    return (len(recognized.strip()) >= 40 and after >= before+5
            and quality["word_count"] >= max(5, .5*original.get("word_count",0)))


def repair_page(job):
    root, path, settings, repair_settings = job
    root, path = Path(root), Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("orientation_checked") and data["orientation_checked"]["result"] not in {"repair_error","quality_refresh_retry_pending"}:
        return dict(file_hash=data["file_hash"], page=data["page"], result="already_checked")
    signature = settings_id(repair_settings)
    result = dict(checked_at=utc_now(), repair_settings_id=signature, result="no_rotation_selected", angle=0, error="")
    try:
        env = dict(os.environ, OMP_THREAD_LIMIT="1")
        fitz.TOOLS.mupdf_display_errors(False)
        temp_root=path.parent.parent/"tmp"
        temp_root.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=temp_root, prefix="orient_") as directory:
            directory = Path(directory)
            image_path = directory/"input.png"
            with fitz.open(root/data["local_path"]) as pdf:
                pix = pdf[data["page"]-1].get_pixmap(dpi=150, colorspace=fitz.csGRAY, alpha=False)
                pix.save(image_path)
                del pix
            osd = subprocess.run([settings["executable"],str(image_path),"stdout","-l","osd","--psm","0"],
                                 env=env, capture_output=True, timeout=30)
            osd_text = osd.stdout.decode("utf-8","replace")
            angle, confidence = osd_rotation(osd_text)
            result.update(angle=angle, orientation_confidence=confidence, osd_stdout=osd_text,
                          osd_stderr=osd.stderr.decode("utf-8","replace")[-1500:])
            if angle in {90,180,270} and confidence >= 3:
                with fitz.open(root/data["local_path"]) as pdf:
                    pix = pdf[data["page"]-1].get_pixmap(dpi=settings["dpi"],colorspace=fitz.csGRAY,alpha=False)
                    image = Image.frombytes("L",[pix.width,pix.height],pix.samples)
                    del pix
                rotated = image.rotate(-angle,expand=True,fillcolor=255)
                rotated.save(image_path,dpi=(settings["dpi"],settings["dpi"]))
                output = directory/"recognized"
                run = subprocess.run([settings["executable"],str(image_path),str(output),"-l",settings["languages"],
                                      "--dpi",str(settings["dpi"]),"--psm",str(settings["psm"]),"txt","tsv"],
                                     env=env,capture_output=True,timeout=settings["timeout_seconds"])
                if run.returncode:
                    raise RuntimeError(f"orientation_retry_exit_{run.returncode}")
                recognized = output.with_suffix(".txt").read_text(encoding="utf-8")
                tsv_bytes = output.with_suffix(".tsv").read_bytes()
                quality = parse_tsv(tsv_bytes.decode("utf-8"))
                result.update(retry_mean_confidence=quality["mean_confidence"], retry_word_count=quality["word_count"],
                              retry_text=recognized, rotation_render_width=rotated.width, rotation_render_height=rotated.height)
                if prefer_retry(data,recognized,quality):
                    original_fields = ["ocr_text","text","text_sha256","status","mean_confidence","word_count",
                                       "low_confidence_word_fraction","tsv_file","tsv_sha256","render_width","render_height"]
                    data["first_pass"] = {k:data.get(k) for k in original_fields}
                    tsv_path = path.with_suffix(f".rot{angle}.tsv.gz")
                    temp_tsv = tsv_path.with_suffix(".gz.tmp")
                    temp_tsv.write_bytes(gzip.compress(tsv_bytes,mtime=0))
                    os.replace(temp_tsv,tsv_path)
                    data.update(quality)
                    data.update(ocr_text=recognized, tsv_file=tsv_path.name,
                                tsv_sha256=hashlib.sha256(tsv_bytes).hexdigest(),rotation_correction_clockwise=angle,
                                render_width=rotated.width,render_height=rotated.height)
                    if len(recognized.strip()) >= len(data["native_text"].strip()):
                        data.update(text=recognized,selected_text_source="ocr_orientation_retry")
                    else:
                        data.update(text=data["native_text"],selected_text_source="native_fallback")
                    data["text_sha256"] = hashlib.sha256(data["text"].encode("utf-8")).hexdigest()
                    data["status"] = classify_ocr(recognized,quality)
                    result["result"] = "rotation_selected"
    except Exception as exc:
        result.update(result="repair_error",error=f"{type(exc).__name__}: {exc}")
    if data.get("orientation_checked",{}).get("result") == "repair_error":
        data.setdefault("repair_error_history",[]).append(data["orientation_checked"])
    data["orientation_checked"] = result
    data["review_status"] = "not_reviewed"
    _atomic_text(path,json.dumps(data,ensure_ascii=False,allow_nan=False))
    return dict(file_hash=data["file_hash"],page=data["page"],result=result["result"],angle=result["angle"],error=result["error"])


def run_repairs(root,workers=2,follow=False):
    root = Path(root).resolve()
    out = root/"outputs/ocr"
    manifest = json.loads((out/"run_manifest.json").read_text(encoding="utf-8"))
    settings = manifest["settings"]
    cache = root/manifest["cache_path"]
    model_path = Path(settings["executable"]).parent/"tessdata/osd.traineddata"
    repair_settings = dict(version="orientation-retry-v1",base_settings_id=manifest["settings_id"],
                           osd_model_sha256=file_hash(model_path),osd_dpi=150,orientation_confidence_minimum=3,
                           required_confidence_improvement=5,minimum_word_retention=.5,minimum_words=5)
    repair_manifest = dict(started_at=utc_now(),status="running",settings=repair_settings,
                           repair_settings_id=settings_id(repair_settings),counts={},results=[])
    seen, queue, futures = set(), [], {}
    start = time.monotonic()
    last_scan = last_report = 0.
    results=[]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        while True:
            now=time.monotonic()
            if now-last_scan >= 15:
                for path in cache.glob("*/page_*.json"):
                    if path in seen:
                        continue
                    data=load_page(path,manifest["settings_id"],path.parent.name,int(path.stem.split("_")[-1]))
                    if data is None:
                        continue
                    seen.add(path)
                    if data["status"] in {"ocr_low_confidence_review","ocr_sparse_or_blank_review"}:
                        if data.get("orientation_checked") and data["orientation_checked"]["result"] not in {"repair_error","quality_refresh_retry_pending"}:
                            check=data["orientation_checked"]
                            results.append(dict(file_hash=data["file_hash"],page=data["page"],result=check["result"],angle=check["angle"],error=check["error"]))
                        else:
                            queue.append(path)
                last_scan=now
            while queue and len(futures)<workers*2:
                path=queue.pop(0)
                future=pool.submit(repair_page,(str(root),str(path),settings,repair_settings))
                futures[future]=path
            if futures:
                done,_=wait(futures,timeout=5,return_when=FIRST_COMPLETED)
                for future in done:
                    futures.pop(future)
                    results.append(future.result())
            if now-last_report>=25:
                counts={key:sum(r["result"]==key for r in results) for key in {r["result"] for r in results}}
                repair_manifest.update(counts=counts,results=results,pending=len(queue)+len(futures),updated_at=utc_now())
                atomic_json(repair_manifest,out/"orientation_repairs.json")
                print(json.dumps(dict(status="orientation_repair",counts=counts,pending=len(queue)+len(futures))),flush=True)
                last_report=now
            current=json.loads((out/"run_manifest.json").read_text(encoding="utf-8"))
            if not futures and not queue:
                if not follow or current["status"] in {"completed","partial"}:
                    # A last scan after the producer stops catches its final pages.
                    if last_scan < now-1:
                        last_scan=0
                        if not follow:
                            break
                        follow=False
                        continue
                    break
                time.sleep(2)
    counts={key:sum(r["result"]==key for r in results) for key in {r["result"] for r in results}}
    repair_manifest.update(status="completed",counts=counts,results=results,pending=0,finished_at=utc_now(),elapsed_seconds=time.monotonic()-start)
    atomic_json(repair_manifest,out/"orientation_repairs.json")
    return repair_manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project",default=".")
    parser.add_argument("--workers",type=int,default=2)
    parser.add_argument("--follow",action="store_true")
    args=parser.parse_args()
    if args.workers<1:
        parser.error("workers >= 1 required")
    run_repairs(args.project,args.workers,args.follow)


if __name__ == "__main__":
    main()
