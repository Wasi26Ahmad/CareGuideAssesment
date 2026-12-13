from pathlib import Path
import zipfile

SUPPORTED_TYPES = {"pdf", "image", "xlsx", "xls", "csv"}


class UnsupportedFileError(ValueError):
    """Raised when a file fails magic-byte or size validation."""


def detect_file_type(data: bytes, filename: str = "", max_size_mb: int = 50) -> str:
    """Detect file type using magic bytes rather than trusting the filename extension."""
    if not data:
        raise UnsupportedFileError("File is empty")

    if len(data) > max_size_mb * 1024 * 1024:
        raise UnsupportedFileError(f"File exceeds maximum size of {max_size_mb} MB")

    # PDF
    if data[:5] == b"%PDF-":
        return "pdf"

    # PNG
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image"

    # JPEG
    if data[:3] == b"\xff\xd8\xff":
        return "image"

    # TIFF (little-endian or big-endian)
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return "image"

    # Legacy XLS (OLE2 Compound File)
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "xls"

    # XLSX (ZIP container with xl/ entries)
    if data[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
        from io import BytesIO

        try:
            with zipfile.ZipFile(BytesIO(data)) as zf:
                names = zf.namelist()
                if any(n.startswith("xl/") for n in names) or "[Content_Types].xml" in names:
                    return "xlsx"
        except zipfile.BadZipFile as exc:
            raise UnsupportedFileError("Corrupted ZIP/XLSX archive") from exc
        raise UnsupportedFileError("ZIP archive is not a valid XLSX workbook")

    # CSV heuristic: printable text with delimiters and .csv/.txt or no binary null bytes
    if b"\x00" not in data[:4096]:
        ext = Path(filename).suffix.lower()
        sample = data[:4096].decode("utf-8", errors="ignore")
        if ext == ".csv" or ("," in sample or "\t" in sample or ";" in sample):
            if "\n" in sample or "\r" in sample or "," in sample:
                return "csv"

    raise UnsupportedFileError("Unsupported or unrecognized file format")
