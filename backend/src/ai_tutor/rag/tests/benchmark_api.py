"""API-only ingestion/retrieval latency benchmark for the English test PDFs.

Start the API first (ideally against a throwaway DB), e.g. from ``backend``:

    $env:AITUTOR_DB_PATH = "data/benchmark-library.db"
    .venv\\Scripts\\python -m uvicorn ai_tutor.api.main:create_app --factory --port 8765

then run:

    .venv\\Scripts\\python src\\ai_tutor\\rag\\tests\\benchmark_api.py --base-url http://127.0.0.1:8765

Writes one CSV per ``*_eng.pdf`` to ``result/<pdf_name>_result.csv`` next to this script.
Extraction/embedding times are measured by polling the job endpoint and timing the
``extracting`` -> ``embedding`` -> ``done`` status transitions.
"""

import argparse
import csv
import json
import sys
import time
from pathlib import Path

import httpx
import pymupdf

HERE = Path(__file__).resolve().parent
PDF_DIR = HERE / "pdfs"
RESULT_DIR = HERE / "result"

# grade must be 8-12 and subject must match ^[a-z0-9-]+$ for the API.
BOOK_META = {
    "mh_9th_geo_eng": (9, "geography"),
    "ncert_12th_maths2_eng": (12, "maths"),
    "ncert_12th_physics1_eng": (12, "physics"),
}
EMBED_STATUSES = {"embedding", "indexing"}

FIELDS = [
    "pdf_name", "pdf_size_chars", "pdf_pages", "chunk_count",
    "extraction_time_ms", "embedding_time_ms",
    "question_index", "query", "query_char_length", "query_language", "query_time_ms",
    "query_chunk_distance", "all_chunk_distances", "retrieved_pages", "expected_pages",
]


def pdf_char_count(path: Path) -> int:
    with pymupdf.open(path) as pdf:
        return sum(len(page.get_text()) for page in pdf)


def ingest(client: httpx.Client, pdf: Path, grade: int, subject: str, poll: float) -> dict:
    with pdf.open("rb") as fh:
        resp = client.post(
            "/api/v1/library/books",
            files={"file": (pdf.name, fh, "application/pdf")},
            data={"grade": str(grade), "subject": subject, "title": pdf.stem},
            timeout=300,
        )
    if resp.status_code != 202:
        raise RuntimeError(f"Upload of {pdf.name} failed: {resp.status_code} {resp.text}")
    job_id = resp.json()["job"]["job_id"]
    t_upload = time.perf_counter()

    t_extract = t_embed = t_done = None
    last_status = None
    while True:
        job = client.get(f"/api/v1/library/jobs/{job_id}", timeout=60).json()
        now = time.perf_counter()
        status = job["status"]
        if status != last_status:
            print(f"  [{now - t_upload:8.2f}s] {status}: {job['stage_detail']}", flush=True)
            last_status = status
        if status == "extracting" and t_extract is None:
            t_extract = now
        if status in EMBED_STATUSES and t_embed is None:
            t_embed = now
        if status in {"done", "failed", "cancelled"}:
            t_done = now
            break
        time.sleep(poll)

    if job["status"] != "done":
        raise RuntimeError(f"Ingestion of {pdf.name} ended as {job['status']}: {job.get('error')}")
    # If a stage was too short to be observed, attribute it to the previous transition.
    t_extract = t_extract or t_upload
    t_embed = t_embed or t_done
    return {
        "book_id": job["book_id"],
        "pages": job["pages"],
        "chunks": job["chunks_total"],
        "extraction_ms": round((t_embed - t_extract) * 1000, 2),
        "embedding_ms": round((t_done - t_embed) * 1000, 2),
    }


def retrieve(client: httpx.Client, query: str, grade: int, subject: str, k: int) -> tuple[float, list]:
    body = {"query": query, "grade": grade, "subject": subject, "k": k, "max_distance": 2.0}
    start = time.perf_counter()
    resp = client.post("/api/v1/rag/retrieve", json=body, timeout=120)
    elapsed = (time.perf_counter() - start) * 1000
    resp.raise_for_status()
    return round(elapsed, 2), resp.json()["chunks"]


def run_pdf(client: httpx.Client, name: str, args: argparse.Namespace) -> Path:
    pdf = PDF_DIR / f"{name}.pdf"
    questions = json.loads((PDF_DIR / f"{name}_questions.json").read_text(encoding="utf-8"))
    grade, subject = BOOK_META[name]

    print(f"\n== {name} ({len(questions)} questions)")
    chars = pdf_char_count(pdf)
    info = ingest(client, pdf, grade, subject, args.poll)
    print(f"  chars={chars} pages={info['pages']} chunks={info['chunks']} "
          f"extract={info['extraction_ms']}ms embed={info['embedding_ms']}ms")

    rows = []
    for qi, item in enumerate(questions, start=1):
        targets = item.get("Expected text", [])
        targets = [targets] if isinstance(targets, dict) else targets
        expected = "; ".join(str(t.get("page", "")) for t in targets)
        for query, language in zip(item["Question"], item["Language"], strict=True):
            ms, chunks = retrieve(client, query, grade, subject, args.k)
            rows.append({
                "pdf_name": name, "pdf_size_chars": chars, "pdf_pages": info["pages"],
                "chunk_count": info["chunks"],
                "extraction_time_ms": info["extraction_ms"], "embedding_time_ms": info["embedding_ms"],
                "question_index": qi, "query": query, "query_char_length": len(query),
                "query_language": language, "query_time_ms": ms,
                "query_chunk_distance": round(chunks[0]["distance"], 6) if chunks else "",
                "all_chunk_distances": ";".join(f"{c['distance']:.6f}" for c in chunks),
                "retrieved_pages": ";".join(f"{c['page_start']}-{c['page_end']}" for c in chunks),
                "expected_pages": expected,
            })
    RESULT_DIR.mkdir(exist_ok=True)
    out = RESULT_DIR / f"{name}_result.csv"
    with out.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"  wrote {len(rows)} rows -> {out}")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    parser.add_argument("--k", type=int, default=4, help="chunks to retrieve per query")
    parser.add_argument("--poll", type=float, default=0.02, help="job polling interval (s)")
    parser.add_argument("--only", nargs="*", help="subset of pdf names (without .pdf)")
    args = parser.parse_args()

    names = sorted(p.stem for p in PDF_DIR.glob("*_eng.pdf"))
    if args.only:
        names = [n for n in names if n in args.only]
    with httpx.Client(base_url=args.base_url) as client:
        for name in names:
            run_pdf(client, name, args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
