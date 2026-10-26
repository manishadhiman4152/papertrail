"""
pdf_to_images.py - task #36: turn each PDF attachment into page images for Person 2's document reader.

Why: the AI that reads receipts and invoices (Person 2, OpenAI vision) reads IMAGES, not PDF files.
So intake converts every PDF page into a PNG picture. Photos (jpg, png) are already images: they
are copied as they are. Other files (e.g. a calendar .ics) are skipped.

Usage (after the agent has run):
    python pdf_to_images.py                   # attachments the agent sent to the pipeline (sample inbox)
    python pdf_to_images.py --source unseen   # same, for the 10 unseen test emails
    python pdf_to_images.py --source gmail    # same, for the attachments downloaded from Gmail

Safety: it converts ONLY the files listed in outputs/pipeline_<mode><suffix>.jsonl - the ones the agent
handed to the pipeline. Attachments of suspicious emails are never there, so they are never converted.

Output:
    outputs/page_images/<email id>/<file name>_page1.png  (one PNG per page)
    outputs/page_images/manifest<suffix>.jsonl            (which images belong to which email - Person 2 reads this)

Person 2 can also call the function directly:
    from pdf_to_images import pdf_to_images
    images = pdf_to_images(Path("invoice.pdf"), Path("some_folder"))
"""

import argparse
import json
import re
import shutil
from pathlib import Path

import pymupdf  # the PyMuPDF library (pip install pymupdf)

ROOT = Path(__file__).parent
OUT = ROOT / "outputs"
IMAGES = OUT / "page_images"
MAX_PAGES = 10            # a receipt or invoice is short; a 500-page file is a mistake or an attack
DPI = 150                 # sharp enough for the AI to read small print, small enough to send
SOURCES = {  # source -> (results suffix, folder with the attachments, are they in a sub-folder per email?)
    "sample": ("", ROOT / "sample_inbox" / "attachments", False),
    "unseen": ("_unseen", ROOT / "sample_inbox" / "attachments", False),
    "gmail": ("_gmail", ROOT / "inbox_attachments", True),
}


# ---------------------------------------------------------------------------
# The core: one PDF in, a list of PNG images out
# ---------------------------------------------------------------------------

def pdf_to_images(pdf_path: Path, out_dir: Path, dpi: int = DPI) -> list[Path]:
    """Convert every page of a PDF into a PNG image. Returns the image paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    images = []
    with pymupdf.open(pdf_path) as doc:
        if doc.needs_pass:
            raise ValueError("the PDF is password-protected")
        if doc.page_count > MAX_PAGES:
            raise ValueError(f"the PDF has {doc.page_count} pages (limit {MAX_PAGES})")
        for number, page in enumerate(doc, start=1):
            picture = page.get_pixmap(dpi=dpi)                    # render the page as pixels
            target = out_dir / f"{pdf_path.stem}_page{number}.png"
            picture.save(target)
            images.append(target)
    return images


def to_images(path: Path, out_dir: Path) -> list[Path]:
    """Any attachment -> images: PDFs are converted, photos copied, anything else skipped."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return pdf_to_images(path, out_dir)
    if suffix in (".jpg", ".jpeg", ".png", ".webp"):
        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / path.name
        shutil.copy2(path, target)
        return [target]
    return []


# ---------------------------------------------------------------------------
# Command line: convert everything the agent handed to the pipeline
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", choices=list(SOURCES), default="sample")
    parser.add_argument("--mode", default="agent")
    args = parser.parse_args()

    suffix, folder, per_email = SOURCES[args.source]
    handoff = OUT / f"pipeline_{args.mode}{suffix}.jsonl"
    if not handoff.exists():
        raise SystemExit(f"No {handoff.relative_to(ROOT)} yet. Run the agent first.")
    items = [json.loads(line) for line in handoff.read_text().splitlines() if line.strip()]

    manifest = []
    print(f"Converting {len(items)} attachment(s) handed to the pipeline:\n")
    for item in items:
        eid, name = item["email_id"], item["filename"]
        src = folder / eid / re.sub(r"[^A-Za-z0-9._-]", "_", name) if per_email else folder / name
        entry = {"email_id": eid, "filename": name, "images": [], "status": "ok"}
        try:
            if not src.exists():
                raise FileNotFoundError("file not found on disk")
            pages = to_images(src, IMAGES / eid)
            entry["images"] = [str(p.relative_to(ROOT)) for p in pages]
            if not pages:
                entry["status"] = "skipped (not a PDF or image)"
        except Exception as e:                       # one bad file must not stop the others
            entry["status"] = f"error: {e}"
        manifest.append(entry)
        print(f"  {eid:<9}{name:<42}{entry['status'] if entry['status'] != 'ok' else str(len(entry['images'])) + ' image(s)'}")

    IMAGES.mkdir(parents=True, exist_ok=True)
    with open(IMAGES / f"manifest{suffix}.jsonl", "w") as f:
        for entry in manifest:
            f.write(json.dumps(entry) + "\n")
    print(f"\nImages saved in outputs/page_images/  -  list for Person 2: "
          f"outputs/page_images/manifest{suffix}.jsonl")


if __name__ == "__main__":
    main()
