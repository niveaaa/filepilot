"""Session-scoped image, PDF, and tabular file operations for GraftCode."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader, PdfWriter

try:  # Supports both GraftCode's modules-directory loader and package imports.
    from .storage import _STORE
except ImportError:
    from storage import _STORE


def _result(success: bool, output_file_id: str = "", filename: str = "",
            mime_type: str = "", size_bytes: int = 0, message: str = "",
            error_code: str = "", details: dict | None = None) -> str:
    """Serialize a structured operation result to GraftCode's supported string type."""
    return json.dumps({
        "success": success,
        "output_file_id": output_file_id,
        "filename": filename,
        "mime_type": mime_type,
        "size_bytes": size_bytes,
        "message": message,
        "error_code": error_code,
        "details": details or {},
    }, separators=(",", ":"))


def _failure(code: str, message: str) -> str:
    return _result(False, message=message, error_code=code)


def _input(session_id: str, file_id: str) -> tuple[dict, bytes]:
    return _STORE._read_input(session_id, file_id)


def _image_bytes(image: Image.Image, image_format: str, quality: int = 90) -> bytes:
    buffer = io.BytesIO()
    options = {"quality": quality} if image_format in {"JPEG", "WEBP"} else {}
    if image_format == "JPEG" and image.mode not in {"RGB", "L"}:
        image = image.convert("RGB")
    image.save(buffer, format=image_format, **options)
    return buffer.getvalue()


def _format_for_suffix(suffix: str) -> str:
    return {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}[suffix]


def _save_result(session_id: str, filename: str, content: bytes, details: dict | None = None) -> str:
    file_id = _STORE._write_output(session_id, filename, content)
    metadata = _STORE._get_metadata(session_id, file_id)
    return _result(
        True, file_id, metadata["filename"], metadata["mime_type"],
        metadata["size_bytes"], "File processed successfully.", details=details,
    )


class FileTools:
    """File operations. Every file ID is checked against its owning session."""

    @staticmethod
    def count_words(text: str) -> int:
        """Return the number of whitespace-separated words in text."""
        return len(text.split())

    @staticmethod
    def inspect_image(session_id: str, file_id: str) -> str:
        """Return image format, dimensions, and mode for a session-owned image."""
        try:
            metadata, content = _input(session_id, file_id)
            with Image.open(io.BytesIO(content)) as image:
                image.verify()
            with Image.open(io.BytesIO(content)) as image:
                details = {"format": image.format or "", "width": image.width,
                           "height": image.height, "mode": image.mode}
            return _result(True, file_id, metadata["filename"], metadata["mime_type"],
                           metadata["size_bytes"], "Image inspected.", details=details)
        except PermissionError as error:
            return _failure("access_denied", str(error))
        except FileNotFoundError:
            return _failure("file_not_found", "File not found in this session.")
        except (UnidentifiedImageError, OSError, ValueError) as error:
            return _failure("invalid_image", str(error))

    @staticmethod
    def convert_image(session_id: str, file_id: str, output_format: str) -> str:
        """Convert an image to PNG, JPEG, or WebP and store a new output ID."""
        formats = {"png": ("PNG", ".png"), "jpg": ("JPEG", ".jpg"),
                   "jpeg": ("JPEG", ".jpg"), "webp": ("WEBP", ".webp")}
        selected = formats.get(output_format.lower().strip())
        if selected is None:
            return _failure("unsupported_format", "Output format must be PNG, JPG, or WebP.")
        try:
            metadata, content = _input(session_id, file_id)
            with Image.open(io.BytesIO(content)) as image:
                output = _image_bytes(image.copy(), selected[0])
            return _save_result(session_id, f"{Path(metadata['filename']).stem}{selected[1]}", output)
        except PermissionError as error:
            return _failure("access_denied", str(error))
        except FileNotFoundError:
            return _failure("file_not_found", "File not found in this session.")
        except (UnidentifiedImageError, OSError, ValueError) as error:
            return _failure("invalid_image", str(error))

    @staticmethod
    def compress_image(session_id: str, file_id: str, quality: int) -> str:
        """Re-encode JPEG/WebP at quality 1–95; PNG is losslessly optimized."""
        if quality < 1 or quality > 95:
            return _failure("invalid_quality", "Quality must be from 1 to 95.")
        try:
            metadata, content = _input(session_id, file_id)
            suffix = metadata["extension"]
            image_format = _format_for_suffix(suffix)
            with Image.open(io.BytesIO(content)) as image:
                buffer = io.BytesIO()
                options = {"optimize": True}
                if image_format in {"JPEG", "WEBP"}:
                    options["quality"] = quality
                if image_format == "JPEG" and image.mode not in {"RGB", "L"}:
                    image = image.convert("RGB")
                image.save(buffer, format=image_format, **options)
            return _save_result(session_id, metadata["filename"], buffer.getvalue())
        except PermissionError as error:
            return _failure("access_denied", str(error))
        except FileNotFoundError:
            return _failure("file_not_found", "File not found in this session.")
        except (UnidentifiedImageError, OSError, ValueError) as error:
            return _failure("invalid_image", str(error))

    @staticmethod
    def resize_image(session_id: str, file_id: str, width: int, height: int,
                     preserve_aspect_ratio: bool) -> str:
        """Resize to bounded positive dimensions, optionally fitting inside them."""
        if width < 1 or height < 1 or width > 12000 or height > 12000:
            return _failure("invalid_dimensions", "Dimensions must be from 1 to 12000 pixels.")
        try:
            metadata, content = _input(session_id, file_id)
            with Image.open(io.BytesIO(content)) as image:
                resampling = getattr(Image, "Resampling", Image).LANCZOS
                if preserve_aspect_ratio:
                    image.thumbnail((width, height), resampling)
                else:
                    image = image.resize((width, height), resampling)
                output = _image_bytes(image, _format_for_suffix(metadata["extension"]))
                dimensions = {"width": image.width, "height": image.height}
            stem, suffix = Path(metadata["filename"]).stem, metadata["extension"]
            return _save_result(session_id, f"{stem}_resized{suffix}", output, dimensions)
        except PermissionError as error:
            return _failure("access_denied", str(error))
        except FileNotFoundError:
            return _failure("file_not_found", "File not found in this session.")
        except (UnidentifiedImageError, OSError, ValueError) as error:
            return _failure("invalid_image", str(error))

    @staticmethod
    def merge_pdfs(session_id: str, file_ids: list[str], output_filename: str) -> str:
        """Merge session-owned PDFs in the provided order."""
        if not file_ids:
            return _failure("invalid_input", "At least one PDF file ID is required.")
        try:
            writer = PdfWriter()
            for file_id in file_ids:
                _, content = _input(session_id, file_id)
                reader = PdfReader(io.BytesIO(content), strict=True)
                for page in reader.pages:
                    writer.add_page(page)
            buffer = io.BytesIO()
            writer.write(buffer)
            return _save_result(session_id, output_filename, buffer.getvalue())
        except PermissionError as error:
            return _failure("access_denied", str(error))
        except FileNotFoundError:
            return _failure("file_not_found", "A PDF was not found in this session.")
        except Exception as error:
            return _failure("invalid_pdf", str(error))

    @staticmethod
    def split_pdf(session_id: str, file_id: str, start_page: int, end_page: int,
                  output_filename: str) -> str:
        """Extract an inclusive, one-based page range into a new PDF."""
        try:
            _, content = _input(session_id, file_id)
            reader = PdfReader(io.BytesIO(content), strict=True)
            if start_page < 1 or end_page < start_page or end_page > len(reader.pages):
                return _failure("invalid_page_range", f"PDF contains {len(reader.pages)} pages.")
            writer = PdfWriter()
            for index in range(start_page - 1, end_page):
                writer.add_page(reader.pages[index])
            buffer = io.BytesIO()
            writer.write(buffer)
            return _save_result(session_id, output_filename, buffer.getvalue(),
                                {"start_page": start_page, "end_page": end_page})
        except PermissionError as error:
            return _failure("access_denied", str(error))
        except FileNotFoundError:
            return _failure("file_not_found", "File not found in this session.")
        except Exception as error:
            return _failure("invalid_pdf", str(error))

    @staticmethod
    def extract_pdf_text(session_id: str, file_id: str) -> str:
        """Extract text from a session-owned PDF into a generated .txt file."""
        try:
            metadata, content = _input(session_id, file_id)
            reader = PdfReader(io.BytesIO(content), strict=True)
            extracted = "\n\n".join(page.extract_text() or "" for page in reader.pages)
            # Keep a valid, non-empty text artifact when a PDF has no text layer.
            if not extracted:
                extracted = "\n"
            name = f"{Path(metadata['filename']).stem}.txt"
            return _save_result(session_id, name, extracted.encode("utf-8"),
                                {"page_count": len(reader.pages)})
        except PermissionError as error:
            return _failure("access_denied", str(error))
        except FileNotFoundError:
            return _failure("file_not_found", "File not found in this session.")
        except Exception as error:
            return _failure("invalid_pdf", str(error))

    @staticmethod
    def csv_to_json(session_id: str, file_id: str, output_filename: str) -> str:
        """Convert a UTF-8 CSV file into a JSON array of row objects."""
        try:
            _, content = _input(session_id, file_id)
            rows = list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))
            output = json.dumps(rows, ensure_ascii=False, indent=2).encode("utf-8")
            return _save_result(session_id, output_filename, output)
        except PermissionError as error:
            return _failure("access_denied", str(error))
        except FileNotFoundError:
            return _failure("file_not_found", "File not found in this session.")
        except (UnicodeDecodeError, csv.Error, ValueError) as error:
            return _failure("invalid_csv", str(error))

    @staticmethod
    def json_to_csv(session_id: str, file_id: str, output_filename: str) -> str:
        """Convert a JSON array of objects into CSV with stable first-row headers."""
        try:
            _, content = _input(session_id, file_id)
            rows = json.loads(content.decode("utf-8-sig"))
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                return _failure("invalid_json_shape", "JSON must be an array of objects.")
            fieldnames = list(dict.fromkeys(key for row in rows for key in row))
            buffer = io.StringIO(newline="")
            if fieldnames:
                writer = csv.DictWriter(buffer, fieldnames=fieldnames, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(rows)
            return _save_result(session_id, output_filename, buffer.getvalue().encode("utf-8"))
        except PermissionError as error:
            return _failure("access_denied", str(error))
        except FileNotFoundError:
            return _failure("file_not_found", "File not found in this session.")
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            return _failure("invalid_json", str(error))

    @staticmethod
    def format_json(session_id: str, file_id: str, output_filename: str) -> str:
        """Pretty-print valid JSON into a new JSON file."""
        try:
            _, content = _input(session_id, file_id)
            value = json.loads(content.decode("utf-8-sig"))
            output = json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")
            return _save_result(session_id, output_filename, output)
        except PermissionError as error:
            return _failure("access_denied", str(error))
        except FileNotFoundError:
            return _failure("file_not_found", "File not found in this session.")
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            return _failure("invalid_json", str(error))

    @staticmethod
    def _cleanup_expired_files() -> int:
        """Internal maintenance hook; cleanup is not exposed as an agent tool."""
        return _STORE._cleanup_expired()
