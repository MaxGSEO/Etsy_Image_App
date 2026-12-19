"""Read local research artwork without writing to Studio's image store."""

import io
import os
import subprocess
import tempfile
from pathlib import Path

from fastapi import HTTPException
from PIL import Image, ImageOps

import db


def read(data):
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(413, "Choose an image under 8 MiB.")
    with tempfile.TemporaryDirectory(dir=db.DATA_DIR) as folder:
        path = Path(folder) / "research.png"
        try:
            with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as image:
                if image.width * image.height > 16000000:
                    raise HTTPException(413, "Choose an image with at most 16 million pixels.")
                image.thumbnail((2400, 2400))
                ImageOps.exif_transpose(image).convert("RGB").save(path)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise HTTPException(422, "Choose a valid PNG, JPEG or WebP.") from exc
        if os.name == "nt":
            command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
                       str(Path(__file__).with_suffix(".ps1")), str(path)]
        else:
            command = ["tesseract", str(path), "stdout", "--psm", "11"]
        try:
            result = subprocess.run(command, check=True, timeout=20, capture_output=True, encoding="utf-8")
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            raise HTTPException(503, "Local OCR unavailable. Enter a transcript or mark text-free artwork.") from exc
        return " ".join(result.stdout.split())[:200]
