"""知识库支持的文件格式与双重校验（扩展名 + 文件头魔数）。"""

from pathlib import Path
import re
import zipfile

SUPPORTED_FORMATS = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

_RAW_PATH_RE = re.compile(r"^[0-9a-f]{64}\.(pdf|png|jpe?g|webp|docx)$")
_PDF_HEADER_RE = re.compile(rb"^%PDF-\d\.\d[\r\n]")
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"


def extract_extension(filename):
    """安全提取小写扩展名，忽略客户端传入的任何路径前缀。"""
    if not filename:
        return ""
    return Path(filename).suffix.lower()


def _validate_pdf(file_path, size):
    with open(file_path, "rb") as fp:
        header = fp.read(16)
        fp.seek(max(0, size - 1024))
        tail = fp.read().rstrip()
    if not _PDF_HEADER_RE.match(header) or not tail.endswith(b"%%EOF"):
        raise ValueError("文件格式不是完整的 PDF")


def _validate_png(file_path, size):
    if size < len(_PNG_MAGIC):
        raise ValueError("文件格式不是有效的 PNG 图片")
    with open(file_path, "rb") as fp:
        header = fp.read(len(_PNG_MAGIC))
    if header != _PNG_MAGIC:
        raise ValueError("文件格式不是有效的 PNG 图片")


def _validate_jpeg(file_path, size):
    if size < 5:
        raise ValueError("文件格式不是有效的 JPEG 图片")
    with open(file_path, "rb") as fp:
        header = fp.read(3)
        fp.seek(max(0, size - 64))
        tail = fp.read().rstrip(b"\x00 \t\r\n")
    if header != _JPEG_MAGIC or not tail.endswith(b"\xff\xd9"):
        raise ValueError("文件格式不是完整的 JPEG 图片")


def _validate_webp(file_path, size):
    if size < 12:
        raise ValueError("文件格式不是有效的 WEBP 图片")
    with open(file_path, "rb") as fp:
        header = fp.read(12)
    if header[:4] != b"RIFF" or header[8:12] != b"WEBP":
        raise ValueError("文件格式不是有效的 WEBP 图片")


def _validate_docx(file_path, size):
    if size < 22:
        raise ValueError("文件格式不是有效的 DOCX 文档")
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            names = set(zf.namelist())
    except zipfile.BadZipFile as exc:
        raise ValueError("文件格式不是有效的 DOCX 文档") from exc
    if "[Content_Types].xml" not in names or "word/document.xml" not in names:
        raise ValueError("文件格式不是有效的 DOCX 文档")


_VALIDATORS = {
    ".pdf": _validate_pdf,
    ".png": _validate_png,
    ".jpg": _validate_jpeg,
    ".jpeg": _validate_jpeg,
    ".webp": _validate_webp,
    ".docx": _validate_docx,
}


def validate_uploaded_file(filename, file_path, size=None):
    """按扩展名 + 魔数双校验上传文件，返回 (ext, mime)。"""
    ext = extract_extension(filename)
    if ext not in SUPPORTED_FORMATS:
        raise ValueError("仅支持上传 PDF、PNG、JPG/JPEG、WEBP 或 DOCX 文件")
    file_size = Path(file_path).stat().st_size if size is None else size
    _VALIDATORS[ext](file_path, file_size)
    return ext, SUPPORTED_FORMATS[ext]


def is_valid_raw_path(raw_path, sha256):
    """确认数据库中的 raw_path 是受控的 <sha256>.<ext> 文件名。"""
    if not raw_path or not sha256:
        return False
    return bool(_RAW_PATH_RE.fullmatch(raw_path)) and raw_path.startswith(f"{sha256}.")


def mime_for_raw_path(raw_path, fallback_mime=None):
    """根据存储路径推导 MIME 类型。"""
    if fallback_mime:
        return fallback_mime
    return SUPPORTED_FORMATS.get(extract_extension(raw_path), "application/octet-stream")
