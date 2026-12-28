"""Turn dropped, picked or pasted files into what VisionPsy2 reads.

Images go straight through (downscaled if huge). A PDF with a text layer is sent as its text, which is much
faster to read; a scanned PDF is rendered page by page. Either way the label says which pages are included.
.docx is converted with LibreOffice when it is installed.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, UnidentifiedImageError

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
MAX_PAGES_PER_QUESTION = 3
MAX_IMAGES = 4
MAX_SIDE = 2400
PDF_RENDER_SCALE = 2.0
THUMBNAIL_SCALE = 0.5
MAX_TEXT_PAGES = 30
MAX_TEXT_CHARS = 12000       # about 3,000 tokens
MIN_TEXT_CHARS_PER_PAGE = 200  # fewer than this on average: a scan or mostly pictures, so send page images


class FileError(Exception):
    pass


@dataclass
class Loaded:
    images: list[Image.Image]
    label: str
    note: str
    text: str = ""
    thumbnail: Image.Image | None = None


def _open_image(path: Path) -> Image.Image:
    try:
        with Image.open(path) as handle:
            image = handle.convert("RGB")
    except (UnidentifiedImageError, OSError) as error:
        raise FileError(f"{path.name} could not be opened as an image (it may be corrupt).") from error
    if image.width < 2 or image.height < 2:
        raise FileError(f"{path.name} is empty.")
    if max(image.size) > MAX_SIDE:
        image.thumbnail((MAX_SIDE, MAX_SIDE))
    return image


def _open_pdf(path: Path):
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as error:
        if "password" in str(error).lower():
            raise FileError(f"{path.name} is password-protected. Remove the password and try again.") from error
        raise FileError(f"{path.name} could not be read as a PDF (it may be corrupt).") from error
    if len(document) == 0:
        document.close()
        raise FileError(f"{path.name} has no pages.")
    return document


def _page_text(document, index: int) -> str:
    textpage = document[index].get_textpage()
    try:
        return " ".join(textpage.get_text_range().split())
    finally:
        textpage.close()


def _pdf_text(document) -> list[str]:
    """Page texts from the start, until the character budget is used. Empty if the PDF has no real text layer."""
    total = len(document)
    sample = [_page_text(document, i) for i in range(min(total, MAX_PAGES_PER_QUESTION))]
    if sum(len(t) for t in sample) / len(sample) < MIN_TEXT_CHARS_PER_PAGE:
        return []
    pages, used = [], 0
    for index in range(min(total, MAX_TEXT_PAGES)):
        text = sample[index] if index < len(sample) else _page_text(document, index)
        if pages and used + len(text) > MAX_TEXT_CHARS:
            break
        pages.append(text[:MAX_TEXT_CHARS])
        used += len(pages[-1])
    return pages


def _pages_label(name: str, shown: int, total: int) -> str:
    return f"Using: {name} (page 1 of {total})" if shown == 1 else f"Using: {name} (pages 1 to {shown} of {total})"


def _load_pdf(path: Path, name: str) -> Loaded:
    document = _open_pdf(path)
    try:
        total = len(document)
        texts = _pdf_text(document)
        if texts:
            shown = len(texts)
            thumbnail = document[0].render(scale=THUMBNAIL_SCALE).to_pil().convert("RGB")
            text = "\n\n".join(f"[Page {i + 1}]\n{t}" for i, t in enumerate(texts))
            note = f"This is the text of pages 1 to {shown} of a {total}-page document."
            if shown < total:
                note += f" Only the first {shown} pages are included."
            return Loaded(images=[], label=_pages_label(name, shown, total), note=note, text=text, thumbnail=thumbnail)
        pages = [document[i].render(scale=PDF_RENDER_SCALE).to_pil().convert("RGB")
                 for i in range(min(total, MAX_PAGES_PER_QUESTION))]
    finally:
        document.close()
    shown = len(pages)
    note = f"The images are pages 1 to {shown} of a {total}-page document, in order."
    if shown < total:
        note += f" Only the first {shown} pages are included."
    return Loaded(images=pages, label=_pages_label(name, shown, total), note=note, thumbnail=pages[0])


def _docx_to_pdf(path: Path) -> Path:
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if office is None:
        raise FileError(".docx needs LibreOffice installed. Save the document as PDF and add that instead.")
    out_dir = Path(tempfile.mkdtemp(prefix="capri-docx-"))
    result = subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(path)],
                            capture_output=True, timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    pdf = out_dir / (path.stem + ".pdf")
    if result.returncode != 0 or not pdf.exists():
        raise FileError(f"LibreOffice could not convert {path.name} to PDF.")
    return pdf


def load_for_question(paths: list[Path]) -> Loaded:
    files = [p for p in paths if p.exists()]
    if not files:
        raise FileError("The file could not be found.")
    first = files[0]
    suffix = first.suffix.lower()
    if suffix == ".docx":
        first, suffix = _docx_to_pdf(first), ".pdf"
    if suffix == ".pdf":
        return _load_pdf(first, files[0].name)
    images = []
    for path in files:
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            raise FileError(f"{path.name}: unsupported file type. Use an image (PNG, JPG, WebP) or a PDF.")
        images.append(_open_image(path))
        if len(images) == MAX_IMAGES:
            break
    label = f"Using: {files[0].name}" if len(images) == 1 else f"Using: {len(images)} images"
    return Loaded(images=images, label=label, note="", thumbnail=images[0])
