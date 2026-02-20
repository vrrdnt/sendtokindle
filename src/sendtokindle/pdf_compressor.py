"""Compress PDF files by recompressing embedded images."""

from __future__ import annotations

import logging
from pathlib import Path

from pypdf import PdfReader, PdfWriter

# Silence noisy pypdf warnings about unsupported image filters.
logging.getLogger("pypdf").setLevel(logging.ERROR)

# Gmail's attachment size limit (25 MB). Base64 encoding inflates by ~37%,
# so the raw file must be under ~18 MB to stay within the 25 MB MIME limit.
# We use 24 MB as the raw-file threshold to leave margin.
MAX_EMAIL_SIZE = 24 * 1024 * 1024  # 24 MB

# Compression quality steps to try (JPEG quality 0-100).
QUALITY_STEPS = [80, 60, 40, 25]


def file_over_limit(path: Path) -> bool:
    """Check if a file exceeds the email size limit."""
    return path.stat().st_size > MAX_EMAIL_SIZE


def compress_pdf(input_path: Path, output_path: Path) -> tuple[bool, int, int]:
    """Compress a PDF by recompressing its images at lower quality.

    Tries progressively lower JPEG quality until the file fits under
    the email size limit, or all quality steps are exhausted. Images
    using unsupported encodings (JBIG2, JPEG2000, etc.) are skipped.

    Returns:
        (success, original_size, final_size)
        success is True if the output is under the limit.
    """
    original_size = input_path.stat().st_size

    for quality in QUALITY_STEPS:
        reader = PdfReader(input_path)
        writer = PdfWriter()

        for page in reader.pages:
            writer.add_page(page)

        try:
            writer.compress_identical_objects(
                remove_identicals=True, remove_orphans=True
            )
        except Exception:
            # Some PDFs have objects that can't be hashed (JBIG2, etc.).
            # Fall back to writing without dedup.
            reader = PdfReader(input_path)
            writer = PdfWriter()
            for page in reader.pages:
                writer.add_page(page)

        for page in writer.pages:
            try:
                images = list(page.images)
            except Exception:
                # Can't extract images from this page — skip it.
                continue
            for img in images:
                try:
                    img.replace(img.image, quality=quality)
                except Exception:
                    # Image uses an unsupported codec (JBIG2, JPEG2000, etc.)
                    # — leave it as-is.
                    continue

        writer.write(output_path)

        final_size = output_path.stat().st_size
        if final_size <= MAX_EMAIL_SIZE:
            return True, original_size, final_size

    # Even the lowest quality didn't bring it under the limit.
    # Keep the last attempt (smallest we could get).
    final_size = output_path.stat().st_size
    return False, original_size, final_size


def format_size(size_bytes: int) -> str:
    """Format bytes as a human-readable string."""
    if size_bytes >= 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    if size_bytes >= 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes} B"
