"""Extracts and analyzes NCERT Class 12 Physics Part 1 topics and chapters."""

import json
import sqlite3
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DB_PATH = REPO_ROOT / "backend" / "data" / "user-library.db"
OUTPUT_REPORT = REPO_ROOT / "reports" / "pdf_source_analysis.md"

def analyze_pdf_content():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT chapter, heading, MIN(page_start) as p_start, MAX(page_end) as p_end, COUNT(*) as chunks
        FROM chunks
        WHERE book_id = 's-f2913d477b15' AND chapter != ''
        GROUP BY chapter, heading
        ORDER BY p_start
    """)
    rows = cursor.fetchall()
    
    chapter_map = {}
    for chapter, heading, p_start, p_end, count in rows:
        if chapter not in chapter_map:
            chapter_map[chapter] = {
                "headings": [],
                "page_start": p_start,
                "page_end": p_end,
                "total_chunks": 0
            }
        chapter_map[chapter]["headings"].append({
            "heading": heading,
            "page_start": p_start,
            "page_end": p_end,
            "chunks": count
        })
        chapter_map[chapter]["page_end"] = max(chapter_map[chapter]["page_end"], p_end)
        chapter_map[chapter]["total_chunks"] += count
        
    lines = [
        "# NCERT Class 12 Physics Part 1: Source Document & Chapter Analysis",
        "",
        "## Source Overview",
        "- **Document:** `NCERT-Class-12-Physics-Part-1.pdf`",
        "- **Book ID in Library:** `s-f2913d477b15`",
        "- **Target Audience:** Class 12 Physics Students (CBSE / State Boards)",
        f"- **Total Chapters Identified:** {len(chapter_map)}",
        "",
        "## Chapters and Sections Breakdown",
        ""
    ]
    
    for idx, (chapter, data) in enumerate(chapter_map.items(), 1):
        lines.append(f"### Chapter {idx}: {chapter.title()} (Pages {data['page_start']}–{data['page_end']})")
        lines.append(f"- **Total Chunks in Vector DB:** {data['total_chunks']}")
        lines.append("- **Key Topics & Headings:**")
        for h in data["headings"]:
            lines.append(f"  - `{h['heading']}` (Pages {h['page_start']}–{h['page_end']})")
        lines.append("")
        
    OUTPUT_REPORT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Generated PDF source analysis at: {OUTPUT_REPORT}")

if __name__ == "__main__":
    analyze_pdf_content()
