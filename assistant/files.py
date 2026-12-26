"""Turn dropped, picked or pasted files into images for VisionPsy2.

Images go straight through (downscaled if huge). PDFs are rendered page by page
with pypdfium2, capped per question with a visible "pages 1 to N of M" note.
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


class FileError(Exception):
    pass


@dataclass
class Loaded:
    images: list[Image.Image]
    label: str
    note: str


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


def _render_pdf(path: Path) -> tuple[list[Image.Image], int]:
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as error:
        if "password" in str(error).lower():
            raise FileError(f"{path.name} is password-protected. Remove the password and try again.") from error
        raise FileError(f"{path.name} could not be read as a PDF (it may be corrupt).") from error
    total = len(document)
    if total == 0:
        raise FileError(f"{path.name} has no pages.")
    pages = [document[i].render(scale=PDF_RENDER_SCALE).to_pil().convert("RGB") for i in range(min(total, MAX_PAGES_PER_QUESTION))]
    document.close()
    return pages, total


def _docx_to_pdf(path: Path) -> Path:
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if office is None:
        raise FileError(".docx needs LibreOffice installed. Save the document as PDF and add that instead.")
    out_dir = Path(tempfile.mkdtemp(prefix="capri-docx-"))
    result = subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(path)],
                            capture_output=True, timeout=120)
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
        pages, total = _render_pdf(first)
        shown = len(pages)
        label = f"Using: {files[0].name} (page 1 of {total})" if shown == 1 else f"Using: {files[0].name} (pages 1 to {shown} of {total})"
        note = f"The images are pages 1 to {shown} of a {total}-page document, in order."
        if shown < total:
            note += f" Only the first {shown} pages are included."
        return Loaded(images=pages, label=label, note=note)
    images = []
    for path in files:
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            raise FileError(f"{path.name}: unsupported file type. Use an image (PNG, JPG, WebP) or a PDF.")
        images.append(_open_image(path))
        if len(images) == MAX_IMAGES:
            break
    label = f"Using: {files[0].name}" if len(images) == 1 else f"Using: {len(images)} images"
    return Loaded(images=images, label=label, note="")
