import csv
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# ---------- Security Limits ----------
APP_VERSION = "2.0.0"
MAX_MEDIA_SIZE_BYTES = 2 * 1024 * 1024 * 1024   # 2 GB max for video/audio
MAX_DOC_SIZE_BYTES = 150 * 1024 * 1024          # 150 MB max for images/docs/data
MAX_PDF_IMAGE_PAGES = 200
FFMPEG_TIMEOUT_SEC = 600                        # 10 min for 4K/large video encoding
OFFICE_TIMEOUT_SEC = 90

BLOCKED_WATCH_ROOTS = {
    "c:\\windows",
    "c:\\program files",
    "c:\\program files (x86)",
    "c:\\programdata",
}

# Static PowerShell scripts (ZERO string interpolation -> eliminates Command Injection)
PS_WORD_TO_PDF = (
    "$ErrorActionPreference = 'Stop'; "
    "$w = New-Object -ComObject Word.Application; "
    "try { "
    "  $w.Visible = $false; "
    "  $w.DisplayAlerts = 0; "
    "  $w.AutomationSecurity = 3; "
    "  $d = $w.Documents.Open($env:BEE_IN, $false, $true); "
    "  try { $d.SaveAs([ref]$env:BEE_OUT, [ref]17) } finally { $d.Close($false) } "
    "} finally { $w.Quit() }"
)

PS_PPT_TO_PDF = (
    "$ErrorActionPreference = 'Stop'; "
    "$p = New-Object -ComObject PowerPoint.Application; "
    "try { "
    "  $p.AutomationSecurity = 3; "
    "  $pr = $p.Presentations.Open($env:BEE_IN, $true, $false, $false); "
    "  try { $pr.SaveAs($env:BEE_OUT, 32) } finally { $pr.Close() } "
    "} finally { $p.Quit() }"
)

# ---------- Optional / Engine Imports ----------
try:
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps
    Image.MAX_IMAGE_PIXELS = 89_478_485  # Protect against decompression bombs
    HAS_PILLOW = True
except Exception:
    HAS_PILLOW = False

try:
    import imageio_ffmpeg
    FFMPEG_BIN = imageio_ffmpeg.get_ffmpeg_exe()
    HAS_FFMPEG = bool(FFMPEG_BIN and os.path.exists(FFMPEG_BIN))
except Exception:
    FFMPEG_BIN = shutil.which("ffmpeg") or ""
    HAS_FFMPEG = bool(FFMPEG_BIN)

try:
    from pypdf import PdfReader, PdfWriter
    HAS_PYPDF = True
except Exception:
    HAS_PYPDF = False

try:
    import pypdfium2 as pdfium
    HAS_PDFIUM = True
except Exception:
    HAS_PDFIUM = False

try:
    from docx import Document as DocxDocument
    HAS_DOCX = True
except Exception:
    HAS_DOCX = False

try:
    from pdf2docx import Converter as Pdf2DocxConverter
    HAS_PDF2DOCX = True
except Exception:
    HAS_PDF2DOCX = False

try:
    import openpyxl
    HAS_OPENPYXL = True
except Exception:
    HAS_OPENPYXL = False

try:
    from fpdf import FPDF
    HAS_FPDF = True
except Exception:
    HAS_FPDF = False


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".ico", ".tiff", ".tif"}
VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv", ".wmv", ".m4v"}
AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".flac", ".aac", ".m4a", ".wma", ".opus"}
DOC_EXTS = {".pdf", ".docx", ".doc", ".pptx", ".ppt", ".txt", ".md"}
DATA_EXTS = {".xlsx", ".csv", ".json"}

TARGETS_BY_CATEGORY = {
    "image": ["PNG", "JPG", "WEBP", "PDF", "BMP", "ICO", "GIF", "TIFF"],
    "video": ["MP4", "MKV", "MOV", "AVI", "WEBM", "GIF", "MP3", "WAV", "M4A", "OGG", "FLAC"],
    "audio": ["MP3", "WAV", "M4A", "OGG", "FLAC", "AAC"],
    "pdf": ["DOCX", "TXT", "PNG", "JPG"],
    "office_doc": ["PDF", "TXT"],
    "office_ppt": ["PDF"],
    "text": ["PDF", "DOCX"],
    "data": ["XLSX", "CSV", "JSON"],
}


def resource_path(relative_path: str) -> str:
    base_path = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(". ")
    return cleaned or "converted_file"


def detect_category(file_path: str) -> str:
    ext = Path(file_path).suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext == ".pdf":
        return "pdf"
    if ext in {".docx", ".doc"}:
        return "office_doc"
    if ext in {".pptx", ".ppt"}:
        return "office_ppt"
    if ext in {".txt", ".md"}:
        return "text"
    if ext in DATA_EXTS:
        return "data"
    return "unknown"


def validate_input_file(src_path: str, category: str = "doc") -> Path:
    src = Path(src_path)
    if src.is_symlink():
        raise RuntimeError("Symbolic links are blocked for security.")
    src = src.resolve()
    if not src.is_file():
        raise RuntimeError("Selected input is not a valid file.")
    size = src.stat().st_size
    limit = MAX_MEDIA_SIZE_BYTES if category in {"video", "audio"} else MAX_DOC_SIZE_BYTES
    if size > limit:
        raise RuntimeError(f"File exceeds safety size limit ({limit // (1024 * 1024)} MB).")
    return src


def run_silent(cmd, timeout=FFMPEG_TIMEOUT_SEC, extra_env=None):
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    kwargs = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "shell": False,
        "timeout": timeout,
        "env": env,
    }
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.run(cmd, **kwargs)


def safe_output_path(dest_folder: Path, stem: str, ext: str, src: Path = None) -> Path:
    dest_folder.mkdir(parents=True, exist_ok=True)
    clean_stem = sanitize_filename(stem)
    out = (dest_folder / f"{clean_stem}.{ext.lower()}").resolve()
    if out.parent != dest_folder.resolve():
        raise RuntimeError("Unsafe output path detected.")
    if src is not None and out == src.resolve():
        out = (dest_folder / f"{clean_stem}_bee.{ext.lower()}").resolve()
    return out


# =========================================================
# 1. UNIVERSAL SINGLE-FILE CONVERTER (HOME)
# =========================================================
def convert_single_file(src_path: str, target_fmt: str, quality_mode: str = "Balanced", out_dir: str = "") -> str:
    category = detect_category(src_path)
    if category == "unknown":
        raise RuntimeError("Unsupported file type.")
    fmt = target_fmt.lower()
    allowed = [t.lower() for t in TARGETS_BY_CATEGORY.get(category, [])]
    if fmt not in allowed:
        raise RuntimeError(f"Target format '{target_fmt}' is not allowed for this file.")

    src = validate_input_file(src_path, category)
    dest_folder = Path(out_dir).resolve() if out_dir else src.parent
    out_path = safe_output_path(dest_folder, src.stem, fmt, src)

    if category == "image":
        q = {"High Quality": 95, "Balanced": 85, "Small Size": 65}.get(quality_mode, 85)
        return process_image_studio(str(src), fmt, quality=q, out_dir=str(dest_folder))

    if category in {"video", "audio"}:
        crf = {"High Quality": 18, "Balanced": 23, "Small Size": 28}.get(quality_mode, 23)
        ab = {"High Quality": "320k", "Balanced": "192k", "Small Size": "128k"}.get(quality_mode, "192k")
        return process_video_studio(str(src), fmt, crf=crf, audio_bitrate=ab, out_dir=str(dest_folder))

    if category == "pdf":
        if fmt == "docx":
            if not HAS_PDF2DOCX:
                raise RuntimeError("pdf2docx is not installed.")
            cv = Pdf2DocxConverter(str(src))
            try:
                cv.convert(str(out_path))
            finally:
                cv.close()
            return str(out_path)
        if fmt == "txt":
            if not HAS_PYPDF:
                raise RuntimeError("pypdf is not installed.")
            reader = PdfReader(str(src))
            text = "\n\n".join((p.extract_text() or "") for p in reader.pages)
            out_path.write_text(text, encoding="utf-8")
            return str(out_path)
        if fmt in {"png", "jpg"}:
            if not HAS_PDFIUM:
                raise RuntimeError("pypdfium2 is not installed.")
            pdf = pdfium.PdfDocument(str(src))
            if len(pdf) > MAX_PDF_IMAGE_PAGES:
                raise RuntimeError(f"PDF has too many pages ({len(pdf)} > {MAX_PDF_IMAGE_PAGES}).")
            scale = 2.0 if quality_mode == "High Quality" else 1.5
            if len(pdf) == 1:
                pil_img = pdf[0].render(scale=scale).to_pil()
                if fmt == "jpg":
                    pil_img = pil_img.convert("RGB")
                pil_img.save(out_path)
                return str(out_path)
            img_dir = (dest_folder / f"{sanitize_filename(src.stem)}_pages").resolve()
            img_dir.mkdir(exist_ok=True)
            first_out = ""
            for idx, page in enumerate(pdf, 1):
                pil_img = page.render(scale=scale).to_pil()
                if fmt == "jpg":
                    pil_img = pil_img.convert("RGB")
                p_out = img_dir / f"page_{idx}.{fmt}"
                pil_img.save(p_out)
                if idx == 1:
                    first_out = str(p_out)
            return first_out

    if category == "office_doc":
        if fmt == "txt":
            if not HAS_DOCX:
                raise RuntimeError("python-docx is not installed.")
            doc = DocxDocument(str(src))
            out_path.write_text("\n".join(p.text for p in doc.paragraphs), encoding="utf-8")
            return str(out_path)
        if fmt == "pdf":
            if os.name == "nt":
                res = run_silent(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_WORD_TO_PDF],
                    timeout=OFFICE_TIMEOUT_SEC,
                    extra_env={"BEE_IN": str(src), "BEE_OUT": str(out_path)},
                )
                if res.returncode == 0 and out_path.exists():
                    return str(out_path)
            lo = shutil.which("soffice") or shutil.which("libreoffice")
            if lo:
                res = run_silent([lo, "--headless", "--convert-to", "pdf", "--outdir", str(dest_folder), str(src)], timeout=OFFICE_TIMEOUT_SEC)
                if res.returncode == 0 and out_path.exists():
                    return str(out_path)
            raise RuntimeError("Microsoft Word or LibreOffice is required to convert DOCX to PDF.")

    if category == "office_ppt" and fmt == "pdf":
        if os.name == "nt":
            res = run_silent(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_PPT_TO_PDF],
                timeout=OFFICE_TIMEOUT_SEC,
                extra_env={"BEE_IN": str(src), "BEE_OUT": str(out_path)},
            )
            if res.returncode == 0 and out_path.exists():
                return str(out_path)
        lo = shutil.which("soffice") or shutil.which("libreoffice")
        if lo:
            res = run_silent([lo, "--headless", "--convert-to", "pdf", "--outdir", str(dest_folder), str(src)], timeout=OFFICE_TIMEOUT_SEC)
            if res.returncode == 0 and out_path.exists():
                return str(out_path)
        raise RuntimeError("Microsoft PowerPoint or LibreOffice is required to convert PPTX to PDF.")

    if category == "text":
        content = src.read_text(encoding="utf-8", errors="replace")
        if fmt == "docx":
            if not HAS_DOCX:
                raise RuntimeError("python-docx is not installed.")
            doc = DocxDocument()
            for line in content.splitlines():
                doc.add_paragraph(line)
            doc.save(str(out_path))
            return str(out_path)
        if fmt == "pdf":
            if not HAS_FPDF:
                raise RuntimeError("fpdf2 is not installed.")
            pdf = FPDF()
            pdf.add_page()
            font_path = r"C:\Windows\Fonts\tahoma.ttf"
            if os.path.exists(font_path):
                pdf.add_font("UniFont", "", font_path)
                pdf.set_font("UniFont", size=12)
            else:
                pdf.set_font("Helvetica", size=12)
            for line in content.splitlines():
                pdf.multi_cell(0, 7, line)
            pdf.output(str(out_path))
            return str(out_path)

    if category == "data":
        src_ext = src.suffix.lower()
        rows = []
        if src_ext == ".csv":
            with open(src, "r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))
        elif src_ext == ".xlsx":
            if not HAS_OPENPYXL:
                raise RuntimeError("openpyxl is not installed.")
            wb = openpyxl.load_workbook(src, data_only=True, read_only=True)
            try:
                ws = wb.active
                rows = [[("" if c is None else str(c)) for c in r] for r in ws.iter_rows(values_only=True)]
            finally:
                wb.close()
        elif src_ext == ".json":
            data = json.loads(src.read_text(encoding="utf-8"))
            if isinstance(data, list) and data and isinstance(data[0], dict):
                headers = list(data[0].keys())
                rows = [headers] + [[str(item.get(h, "")) for h in headers] for item in data]
            else:
                rows = [["Value"], [json.dumps(data, ensure_ascii=False)]]

        if fmt == "csv":
            with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
                csv.writer(f).writerows(rows)
            return str(out_path)
        if fmt == "xlsx":
            if not HAS_OPENPYXL:
                raise RuntimeError("openpyxl is not installed.")
            wb = openpyxl.Workbook()
            ws = wb.active
            for r in rows:
                ws.append(r)
            wb.save(out_path)
            return str(out_path)
        if fmt == "json":
            if len(rows) >= 2:
                headers = rows[0]
                objs = [dict(zip(headers, r)) for r in rows[1:]]
                out_path.write_text(json.dumps(objs, indent=2, ensure_ascii=False), encoding="utf-8")
            else:
                out_path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
            return str(out_path)

    raise RuntimeError(f"Unsupported conversion: {src.suffix} -> {target_fmt}")


# =========================================================
# 2. IMAGE STUDIO (UPSCALE, DOWNSCALE, COMPRESS, ENHANCE)
# =========================================================
def process_image_studio(
    src_path: str,
    target_fmt: str = "png",
    quality: int = 85,
    scale_factor: float = 1.0,
    sharpness: float = 1.0,
    contrast: float = 1.0,
    brightness: float = 1.0,
    grayscale: bool = False,
    rotate_deg: int = 0,
    out_dir: str = "",
) -> str:
    if not HAS_PILLOW:
        raise RuntimeError("Pillow is not installed.")
    src = validate_input_file(src_path, "image")
    dest_folder = Path(out_dir).resolve() if out_dir else src.parent
    fmt = target_fmt.lower()
    suffix_tag = ""
    if scale_factor > 1.0:
        suffix_tag = f"_{int(scale_factor)}x"
    elif scale_factor < 1.0:
        suffix_tag = f"_{int(scale_factor * 100)}pct"
    out_path = safe_output_path(dest_folder, f"{src.stem}{suffix_tag}", fmt, src)

    with Image.open(src) as img:
        img = ImageOps.exif_transpose(img)
        img.load()

        # Upscale or Downscale
        if scale_factor != 1.0:
            new_w = max(1, int(img.width * scale_factor))
            new_h = max(1, int(img.height * scale_factor))
            if new_w * new_h > Image.MAX_IMAGE_PIXELS:
                raise RuntimeError("Upscaled image exceeds safe pixel limit.")
            img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
            # Subtle clarity boost when upscaling
            if scale_factor > 1.0 and img.mode in ("RGB", "RGBA"):
                img = img.filter(ImageFilter.UnsharpMask(radius=1.2, percent=120, threshold=3))

        if rotate_deg in {90, 180, 270}:
            img = img.rotate(-rotate_deg, expand=True)

        if grayscale:
            img = ImageOps.grayscale(img)

        if img.mode in ("RGB", "RGBA", "L"):
            if abs(brightness - 1.0) > 0.02:
                img = ImageEnhance.Brightness(img).enhance(brightness)
            if abs(contrast - 1.0) > 0.02:
                img = ImageEnhance.Contrast(img).enhance(contrast)
            if abs(sharpness - 1.0) > 0.02:
                img = ImageEnhance.Sharpness(img).enhance(sharpness)

        if fmt in {"jpg", "jpeg", "pdf", "bmp"} and img.mode in ("RGBA", "P", "LA"):
            bg = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode == "P":
                img = img.convert("RGBA")
            bg.paste(img, mask=img.split()[-1] if "A" in img.mode else None)
            img = bg
        elif fmt in {"jpg", "jpeg", "pdf"} and img.mode != "RGB":
            img = img.convert("RGB")

        pil_fmt = "JPEG" if fmt in {"jpg", "jpeg"} else fmt.upper()
        save_kwargs = {}
        if pil_fmt in {"JPEG", "WEBP"}:
            save_kwargs["quality"] = max(10, min(100, int(quality)))
            save_kwargs["optimize"] = True
        elif pil_fmt == "PNG":
            save_kwargs["optimize"] = True
        img.save(out_path, pil_fmt, **save_kwargs)
    return str(out_path)


# =========================================================
# 3. VIDEO & AUDIO STUDIO (UPSCALE, COMPRESS, TRIM, MUTE)
# =========================================================
def process_video_studio(
    src_path: str,
    target_fmt: str = "mp4",
    resolution: str = "Original",
    crf: int = 23,
    fps: str = "Original",
    audio_bitrate: str = "192k",
    mute_audio: bool = False,
    sharpen_upscale: bool = False,
    start_time: str = "",
    end_time: str = "",
    out_dir: str = "",
) -> str:
    if not HAS_FFMPEG:
        raise RuntimeError("FFmpeg engine was not found.")
    cat = detect_category(src_path)
    src = validate_input_file(src_path, cat if cat in {"video", "audio"} else "video")
    dest_folder = Path(out_dir).resolve() if out_dir else src.parent
    fmt = target_fmt.lower()
    tag = f"_{resolution.split()[0]}" if resolution != "Original" else ""
    out_path = safe_output_path(dest_folder, f"{src.stem}{tag}", fmt, src)

    cmd = [FFMPEG_BIN, "-y", "-nostdin"]
    if start_time.strip():
        cmd.extend(["-ss", start_time.strip()])
    cmd.extend(["-i", str(src)])
    if end_time.strip():
        cmd.extend(["-to", end_time.strip()])

    is_audio_only = fmt in {"mp3", "wav", "m4a", "ogg", "flac", "aac"}
    if is_audio_only:
        cmd.extend(["-vn"])
        if fmt in {"mp3", "aac", "m4a", "ogg"}:
            cmd.extend(["-b:a", audio_bitrate])
    elif fmt == "gif":
        g_fps = fps if fps != "Original" else "12"
        cmd.extend(["-vf", f"fps={g_fps},scale=540:-1:flags=lanczos"])
    else:
        vf_filters = []
        res_map = {
            "4K (2160p)": "scale=-2:2160:flags=lanczos",
            "1080p (Full HD)": "scale=-2:1080:flags=lanczos",
            "720p (HD)": "scale=-2:720:flags=lanczos",
            "480p (SD)": "scale=-2:480:flags=lanczos",
        }
        if resolution in res_map:
            vf_filters.append(res_map[resolution])
        if sharpen_upscale:
            vf_filters.append("unsharp=5:5:0.8:5:5:0.0")
        if vf_filters:
            cmd.extend(["-vf", ",".join(vf_filters)])
        if fps != "Original":
            cmd.extend(["-r", fps])

        if fmt in {"mp4", "mkv", "mov"}:
            cmd.extend(["-c:v", "libx264", "-crf", str(max(14, min(36, int(crf)))), "-preset", "fast"])
        if mute_audio:
            cmd.append("-an")
        else:
            if fmt in {"mp4", "mkv", "mov"}:
                cmd.extend(["-c:a", "aac", "-b:a", audio_bitrate])

    cmd.append(str(out_path))
    res = run_silent(cmd, timeout=FFMPEG_TIMEOUT_SEC)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg error: {res.stderr[-300:]}")
    return str(out_path)


# =========================================================
# 4. PDF STUDIO (MERGE, SPLIT, COMPRESS, ROTATE, PROTECT, IMG->PDF)
# =========================================================
def pdf_merge(pdf_paths: list, out_dir: str = "") -> str:
    if not HAS_PYPDF:
        raise RuntimeError("pypdf is not installed.")
    if len(pdf_paths) < 2:
        raise RuntimeError("Select at least 2 PDF files to merge.")
    first = validate_input_file(pdf_paths[0], "pdf")
    dest = Path(out_dir).resolve() if out_dir else first.parent
    out_path = safe_output_path(dest, f"{first.stem}_merged", "pdf")
    writer = PdfWriter()
    for p in pdf_paths:
        src = validate_input_file(p, "pdf")
        reader = PdfReader(str(src))
        for page in reader.pages:
            writer.add_page(page)
    with open(out_path, "wb") as f:
        writer.write(f)
    return str(out_path)


def parse_page_ranges(range_str: str, total_pages: int) -> list:
    pages = []
    for part in range_str.replace(" ", "").split(","):
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            start, end = int(a), int(b)
            for p in range(max(1, start), min(total_pages, end) + 1):
                pages.append(p - 1)
        else:
            p = int(part)
            if 1 <= p <= total_pages:
                pages.append(p - 1)
    if not pages:
        raise RuntimeError("Invalid page range (example: 1-3, 5).")
    return pages


def pdf_split(pdf_path: str, range_str: str, out_dir: str = "") -> str:
    if not HAS_PYPDF:
        raise RuntimeError("pypdf is not installed.")
    src = validate_input_file(pdf_path, "pdf")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    out_path = safe_output_path(dest, f"{src.stem}_extracted", "pdf")
    reader = PdfReader(str(src))
    indices = parse_page_ranges(range_str, len(reader.pages))
    writer = PdfWriter()
    for idx in indices:
        writer.add_page(reader.pages[idx])
    with open(out_path, "wb") as f:
        writer.write(f)
    return str(out_path)


def pdf_compress(pdf_path: str, out_dir: str = "") -> str:
    if not HAS_PYPDF:
        raise RuntimeError("pypdf is not installed.")
    src = validate_input_file(pdf_path, "pdf")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    out_path = safe_output_path(dest, f"{src.stem}_compressed", "pdf")
    reader = PdfReader(str(src))
    writer = PdfWriter()
    for page in reader.pages:
        added = writer.add_page(page)
        added.compress_content_streams()
    with open(out_path, "wb") as f:
        writer.write(f)
    return str(out_path)


def pdf_rotate(pdf_path: str, angle: int = 90, out_dir: str = "") -> str:
    if not HAS_PYPDF:
        raise RuntimeError("pypdf is not installed.")
    src = validate_input_file(pdf_path, "pdf")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    out_path = safe_output_path(dest, f"{src.stem}_rot{angle}", "pdf")
    reader = PdfReader(str(src))
    writer = PdfWriter()
    for page in reader.pages:
        page.rotate(int(angle))
        writer.add_page(page)
    with open(out_path, "wb") as f:
        writer.write(f)
    return str(out_path)


def pdf_protect(pdf_path: str, password: str, out_dir: str = "") -> str:
    if not HAS_PYPDF:
        raise RuntimeError("pypdf is not installed.")
    if not password:
        raise RuntimeError("Please enter a password.")
    src = validate_input_file(pdf_path, "pdf")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    out_path = safe_output_path(dest, f"{src.stem}_locked", "pdf")
    reader = PdfReader(str(src))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt(password)
    with open(out_path, "wb") as f:
        writer.write(f)
    return str(out_path)


def pdf_unlock(pdf_path: str, password: str, out_dir: str = "") -> str:
    if not HAS_PYPDF:
        raise RuntimeError("pypdf is not installed.")
    src = validate_input_file(pdf_path, "pdf")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    out_path = safe_output_path(dest, f"{src.stem}_unlocked", "pdf")
    reader = PdfReader(str(src))
    if reader.is_encrypted:
        if not reader.decrypt(password):
            raise RuntimeError("Incorrect PDF password.")
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    with open(out_path, "wb") as f:
        writer.write(f)
    return str(out_path)


def images_to_single_pdf(img_paths: list, out_dir: str = "") -> str:
    if not HAS_PILLOW:
        raise RuntimeError("Pillow is not installed.")
    if not img_paths:
        raise RuntimeError("Select at least 1 image.")
    first = validate_input_file(img_paths[0], "image")
    dest = Path(out_dir).resolve() if out_dir else first.parent
    out_path = safe_output_path(dest, f"{first.stem}_album", "pdf")
    pil_pages = []
    for p in img_paths:
        src = validate_input_file(p, "image")
        im = Image.open(src)
        im = ImageOps.exif_transpose(im)
        if im.mode != "RGB":
            im = im.convert("RGB")
        pil_pages.append(im)
    pil_pages[0].save(out_path, "PDF", save_all=True, append_images=pil_pages[1:])
    return str(out_path)
