import sys
import base64
import hashlib
import io
import json
import os
import secrets
import shutil
import tarfile
import zipfile
from collections import Counter
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import engines as eng

try:
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps
    HAS_PIL = True
except Exception:
    HAS_PIL = False

try:
    from pypdf import PdfReader, PdfWriter
    HAS_PYPDF = True
except Exception:
    HAS_PYPDF = False

try:
    from fpdf import FPDF
    HAS_FPDF = True
except Exception:
    HAS_FPDF = False

try:
    import qrcode
    HAS_QR = True
except Exception:
    HAS_QR = False

try:
    import yaml
    HAS_YAML = True
except Exception:
    HAS_YAML = False

try:
    from rembg import remove as rembg_remove
    HAS_REMBG = True
except Exception:
    HAS_REMBG = False


# =========================================================
# 1. PRO PDF TOOLS (WATERMARK, PAGE NUMBERS, DELETE PAGES, EXTRACT IMAGES)
# =========================================================
def _make_overlay_pdf(width_pt: float, height_pt: float, text: str, mode: str = "watermark") -> bytes:
    if not HAS_FPDF:
        raise RuntimeError("fpdf2 is required for PDF overlays.")
    pdf = FPDF(unit="pt", format=(width_pt, height_pt))
    pdf.set_auto_page_break(False)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 36 if mode == "watermark" else 11)
    if mode == "watermark":
        pdf.set_text_color(180, 180, 190)
        with pdf.rotation(40, x=width_pt / 2, y=height_pt / 2):
            tw = pdf.get_string_width(text)
            pdf.text((width_pt - tw) / 2, height_pt / 2, text)
    else:
        pdf.set_text_color(90, 90, 100)
        tw = pdf.get_string_width(text)
        pdf.text((width_pt - tw) / 2, height_pt - 22, text)
    return bytes(pdf.output())


def pdf_watermark(pdf_path: str, watermark_text: str, out_dir: str = "") -> str:
    if not HAS_PYPDF or not HAS_FPDF:
        raise RuntimeError("pypdf and fpdf2 are required.")
    src = eng.validate_input_file(pdf_path, "pdf")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    out = eng.safe_output_path(dest, f"{src.stem}_watermarked", "pdf")
    reader = PdfReader(str(src))
    writer = PdfWriter()
    for page in reader.pages:
        w = float(page.mediabox.width)
        h = float(page.mediabox.height)
        overlay_bytes = _make_overlay_pdf(w, h, watermark_text, "watermark")
        overlay_page = PdfReader(io.BytesIO(overlay_bytes)).pages[0]
        page.merge_page(overlay_page)
        writer.add_page(page)
    with open(out, "wb") as f:
        writer.write(f)
    return str(out)


def pdf_add_page_numbers(pdf_path: str, out_dir: str = "") -> str:
    if not HAS_PYPDF or not HAS_FPDF:
        raise RuntimeError("pypdf and fpdf2 are required.")
    src = eng.validate_input_file(pdf_path, "pdf")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    out = eng.safe_output_path(dest, f"{src.stem}_numbered", "pdf")
    reader = PdfReader(str(src))
    total = len(reader.pages)
    writer = PdfWriter()
    for idx, page in enumerate(reader.pages, 1):
        w = float(page.mediabox.width)
        h = float(page.mediabox.height)
        overlay_bytes = _make_overlay_pdf(w, h, f"Page {idx} of {total}", "number")
        overlay_page = PdfReader(io.BytesIO(overlay_bytes)).pages[0]
        page.merge_page(overlay_page)
        writer.add_page(page)
    with open(out, "wb") as f:
        writer.write(f)
    return str(out)


def pdf_delete_pages(pdf_path: str, range_str: str, out_dir: str = "") -> str:
    if not HAS_PYPDF:
        raise RuntimeError("pypdf is required.")
    src = eng.validate_input_file(pdf_path, "pdf")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    out = eng.safe_output_path(dest, f"{src.stem}_trimmed", "pdf")
    reader = PdfReader(str(src))
    to_remove = set(eng.parse_page_ranges(range_str, len(reader.pages)))
    writer = PdfWriter()
    kept = 0
    for idx, page in enumerate(reader.pages):
        if idx not in to_remove:
            writer.add_page(page)
            kept += 1
    if kept == 0:
        raise RuntimeError("Cannot delete every page in the PDF.")
    with open(out, "wb") as f:
        writer.write(f)
    return str(out)


def pdf_extract_images(pdf_path: str, out_dir: str = "") -> str:
    if not HAS_PYPDF:
        raise RuntimeError("pypdf is required.")
    src = eng.validate_input_file(pdf_path, "pdf")
    dest = (Path(out_dir).resolve() if out_dir else src.parent) / f"{eng.sanitize_filename(src.stem)}_images"
    dest.mkdir(parents=True, exist_ok=True)
    reader = PdfReader(str(src))
    count = 0
    first_file = ""
    for p_idx, page in enumerate(reader.pages, 1):
        for img_idx, img_obj in enumerate(page.images, 1):
            count += 1
            safe_name = eng.sanitize_filename(img_obj.name)
            out_f = dest / f"p{p_idx}_{img_idx}_{safe_name}"
            out_f.write_bytes(img_obj.data)
            if not first_file:
                first_file = str(out_f)
    if count == 0:
        raise RuntimeError("No embedded images were found in this PDF.")
    return first_file


# =========================================================
# 2. PRO IMAGE TOOLS (EXIF STRIP, PALETTE, WATERMARK, BG REMOVE)
# =========================================================
def image_strip_exif(img_path: str, out_dir: str = "") -> str:
    if not HAS_PIL:
        raise RuntimeError("Pillow is required.")
    src = eng.validate_input_file(img_path, "image")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    ext = src.suffix.lstrip(".").lower() or "png"
    out = eng.safe_output_path(dest, f"{src.stem}_clean_no_exif", ext, src)
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        clean = Image.new(im.mode, im.size)
        clean.putdata(list(im.getdata()))
        if ext in {"jpg", "jpeg"} and clean.mode != "RGB":
            clean = clean.convert("RGB")
        pil_fmt = "JPEG" if ext in {"jpg", "jpeg"} else ext.upper()
        clean.save(out, pil_fmt)
    return str(out)


def image_extract_palette(img_path: str, num_colors: int = 6) -> list:
    if not HAS_PIL:
        raise RuntimeError("Pillow is required.")
    src = eng.validate_input_file(img_path, "image")
    with Image.open(src) as im:
        small = im.convert("RGB").resize((120, 120)).quantize(colors=num_colors, method=Image.Quantize.MEDIANCUT)
        palette = small.getpalette()[: num_colors * 3]
        counts = Counter(small.getdata())
        ordered = [idx for idx, _ in counts.most_common(num_colors)]
        hexes = []
        for idx in ordered:
            r, g, b = palette[idx * 3 : idx * 3 + 3]
            hexes.append(f"#{r:02X}{g:02X}{b:02X}")
        return hexes


def image_add_watermark(img_path: str, text: str, opacity: int = 160, out_dir: str = "") -> str:
    if not HAS_PIL:
        raise RuntimeError("Pillow is required.")
    src = eng.validate_input_file(img_path, "image")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    out = eng.safe_output_path(dest, f"{src.stem}_wm", "png", src)
    with Image.open(src) as base:
        base = ImageOps.exif_transpose(base).convert("RGBA")
        overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        font_size = max(18, base.width // 22)
        try:
            font = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", font_size)
        except Exception:
            font = ImageFont.load_default()
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        pad = max(16, base.width // 40)
        x = base.width - tw - pad
        y = base.height - th - pad
        draw.text((x + 2, y + 2), text, font=font, fill=(0, 0, 0, min(255, opacity)))
        draw.text((x, y), text, font=font, fill=(255, 255, 255, min(255, opacity)))
        combined = Image.alpha_composite(base, overlay)
        combined.save(out, "PNG")
    return str(out)


def image_remove_background(img_path: str, tolerance: int = 38, out_dir: str = "") -> str:
    """Uses AI rembg if installed; otherwise uses fast border-color flood transparency."""
    if not HAS_PIL:
        raise RuntimeError("Pillow is required.")
    src = eng.validate_input_file(img_path, "image")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    out = eng.safe_output_path(dest, f"{src.stem}_nobg", "png", src)

    if HAS_REMBG:
        data = src.read_bytes()
        out.write_bytes(rembg_remove(data))
        return str(out)

    # Smart fast offline corner-sampled background removal (no heavy AI model needed)
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im).convert("RGBA")
        px = im.load()
        w, h = im.size
        corners = [px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]]
        bg_r = sum(c[0] for c in corners) // 4
        bg_g = sum(c[1] for c in corners) // 4
        bg_b = sum(c[2] for c in corners) // 4
        tol_sq = (tolerance * tolerance) * 3
        for y in range(h):
            for x in range(w):
                r, g, b, a = px[x, y]
                dist_sq = (r - bg_r) ** 2 + (g - bg_g) ** 2 + (b - bg_b) ** 2
                if dist_sq <= tol_sq:
                    px[x, y] = (r, g, b, 0)
        im.save(out, "PNG")
    return str(out)


# =========================================================
# 3. PRO VIDEO & AUDIO TOOLS (MERGE, SPEED, ROTATE, THUMBNAIL, AUDIO BOOST)
# =========================================================
def video_merge(video_paths: list, out_dir: str = "") -> str:
    if not eng.HAS_FFMPEG:
        raise RuntimeError("FFmpeg is required.")
    if len(video_paths) < 2:
        raise RuntimeError("Select at least 2 videos to merge.")
    first = eng.validate_input_file(video_paths[0], "video")
    dest = Path(out_dir).resolve() if out_dir else first.parent
    out = eng.safe_output_path(dest, f"{first.stem}_merged", "mp4")
    list_file = dest / f".bee_concat_{secrets.token_hex(4)}.txt"
    try:
        lines = []
        for vp in video_paths:
            v = eng.validate_input_file(vp, "video")
            escaped = str(v).replace("'", "'\\''")
            lines.append(f"file '{escaped}'")
        list_file.write_text("\n".join(lines), encoding="utf-8")
        cmd = [eng.FFMPEG_BIN, "-y", "-nostdin", "-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy", str(out)]
        res = eng.run_silent(cmd, timeout=eng.FFMPEG_TIMEOUT_SEC)
        if res.returncode != 0:
            # Fallback to re-encode if codecs differ
            cmd2 = [eng.FFMPEG_BIN, "-y", "-nostdin", "-f", "concat", "-safe", "0", "-i", str(list_file), "-c:v", "libx264", "-crf", "22", "-c:a", "aac", str(out)]
            res2 = eng.run_silent(cmd2, timeout=eng.FFMPEG_TIMEOUT_SEC)
            if res2.returncode != 0:
                raise RuntimeError(f"FFmpeg merge error: {res2.stderr[-250:]}")
    finally:
        if list_file.exists():
            list_file.unlink()
    return str(out)


def video_change_speed(vid_path: str, speed: float = 1.5, out_dir: str = "") -> str:
    if not eng.HAS_FFMPEG:
        raise RuntimeError("FFmpeg is required.")
    src = eng.validate_input_file(vid_path, "video")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    out = eng.safe_output_path(dest, f"{src.stem}_{speed}x", "mp4", src)
    pts = round(1.0 / speed, 4)
    cmd = [
        eng.FFMPEG_BIN, "-y", "-nostdin", "-i", str(src),
        "-filter:v", f"setpts={pts}*PTS",
        "-filter:a", f"atempo={speed}",
        "-c:v", "libx264", "-crf", "22", "-preset", "fast",
        str(out),
    ]
    res = eng.run_silent(cmd, timeout=eng.FFMPEG_TIMEOUT_SEC)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg speed error: {res.stderr[-250:]}")
    return str(out)


def video_extract_thumbnail(vid_path: str, timestamp: str = "00:00:02", out_dir: str = "") -> str:
    if not eng.HAS_FFMPEG:
        raise RuntimeError("FFmpeg is required.")
    src = eng.validate_input_file(vid_path, "video")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    out = eng.safe_output_path(dest, f"{src.stem}_thumb", "png", src)
    cmd = [eng.FFMPEG_BIN, "-y", "-nostdin", "-ss", timestamp.strip() or "00:00:01", "-i", str(src), "-frames:v", "1", str(out)]
    res = eng.run_silent(cmd, timeout=60)
    if res.returncode != 0 or not out.exists():
        raise RuntimeError(f"FFmpeg thumbnail error: {res.stderr[-250:]}")
    return str(out)


def audio_boost_or_normalize(media_path: str, mode: str = "normalize", out_dir: str = "") -> str:
    if not eng.HAS_FFMPEG:
        raise RuntimeError("FFmpeg is required.")
    cat = eng.detect_category(media_path)
    src = eng.validate_input_file(media_path, cat if cat in {"video", "audio"} else "audio")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    ext = src.suffix.lstrip(".").lower() or "mp3"
    out = eng.safe_output_path(dest, f"{src.stem}_{mode}", ext, src)
    af_map = {
        "normalize": "loudnorm",
        "boost6db": "volume=6dB",
        "boost12db": "volume=12dB",
        "reduce6db": "volume=-6dB",
    }
    af = af_map.get(mode, "loudnorm")
    cmd = [eng.FFMPEG_BIN, "-y", "-nostdin", "-i", str(src), "-af", af]
    if cat == "video":
        cmd.extend(["-c:v", "copy"])
    cmd.append(str(out))
    res = eng.run_silent(cmd, timeout=eng.FFMPEG_TIMEOUT_SEC)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg audio error: {res.stderr[-250:]}")
    return str(out)


# =========================================================
# 4. PRO IT / SECURITY / DEV UTILITIES
# =========================================================
def compute_file_hashes(file_path: str) -> dict:
    src = eng.validate_input_file(file_path, "video")
    algos = {
        "MD5": hashlib.md5(),
        "SHA-1": hashlib.sha1(),
        "SHA-256": hashlib.sha256(),
        "SHA-512": hashlib.sha512(),
    }
    with open(src, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            for h in algos.values():
                h.update(chunk)
    return {k: v.hexdigest() for k, v in algos.items()}


def encrypt_file_aes256(file_path: str, password: str, out_dir: str = "") -> str:
    if not password or len(password) < 4:
        raise RuntimeError("Password must be at least 4 characters.")
    src = eng.validate_input_file(file_path, "doc")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    out = eng.safe_output_path(dest, src.name, "beeenc")
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(12)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000, dklen=32)
    ct = AESGCM(key).encrypt(nonce, src.read_bytes(), b"BEE_VAULT_V1")
    out.write_bytes(b"BEE1" + salt + nonce + ct)
    return str(out)


def decrypt_file_aes256(enc_path: str, password: str, out_dir: str = "") -> str:
    src = eng.validate_input_file(enc_path, "doc")
    raw = src.read_bytes()
    if len(raw) < 32 or raw[:4] != b"BEE1":
        raise RuntimeError("Not a valid Bee Vault (.beeenc) file.")
    salt = raw[4:20]
    nonce = raw[20:32]
    ct = raw[32:]
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000, dklen=32)
    try:
        plain = AESGCM(key).decrypt(nonce, ct, b"BEE_VAULT_V1")
    except Exception:
        raise RuntimeError("Wrong password or corrupted encrypted file.")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    orig_name = src.name[:-7] if src.name.endswith(".beeenc") else f"{src.stem}_decrypted"
    out = (dest / eng.sanitize_filename(orig_name)).resolve()
    if out.exists():
        out = (dest / f"decrypted_{eng.sanitize_filename(orig_name)}").resolve()
    out.write_bytes(plain)
    return str(out)


def create_zip_archive(file_paths: list, out_dir: str = "") -> str:
    if not file_paths:
        raise RuntimeError("Select at least 1 file to zip.")
    first = eng.validate_input_file(file_paths[0], "video")
    dest = Path(out_dir).resolve() if out_dir else first.parent
    out = eng.safe_output_path(dest, f"{first.stem}_archive", "zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for fp in file_paths:
            p = eng.validate_input_file(fp, "video")
            zf.write(p, arcname=p.name)
    return str(out)


def extract_archive_safe(archive_path: str, out_dir: str = "") -> str:
    """Extract ZIP or TAR.GZ with strict Zip-Slip path traversal protection."""
    src = eng.validate_input_file(archive_path, "video")
    dest = (Path(out_dir).resolve() if out_dir else src.parent) / f"{eng.sanitize_filename(src.stem)}_extracted"
    dest.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest.resolve()

    if src.suffix.lower() == ".zip":
        with zipfile.ZipFile(src, "r") as zf:
            for member in zf.infolist():
                target = (dest_resolved / member.filename).resolve()
                if not str(target).startswith(str(dest_resolved)):
                    raise RuntimeError("Blocked unsafe Zip-Slip archive path!")
                zf.extract(member, dest_resolved)
    elif src.suffix.lower() in {".gz", ".tgz", ".tar"}:
        with tarfile.open(src, "r:*") as tf:
            for member in tf.getmembers():
                target = (dest_resolved / member.name).resolve()
                if not str(target).startswith(str(dest_resolved)):
                    raise RuntimeError("Blocked unsafe Tar path traversal!")
            tf.extractall(dest_resolved)
    else:
        raise RuntimeError("Supported archives: .zip, .tar, .tar.gz, .tgz")
    return str(dest_resolved)


def generate_qr_code(data: str, out_dir: str = "") -> str:
    if not HAS_QR:
        raise RuntimeError("qrcode library is not installed.")
    if not data.strip():
        raise RuntimeError("Enter text or URL for the QR code.")
    dest = Path(out_dir).resolve() if out_dir else (Path.home() / "Downloads")
    out = eng.safe_output_path(dest, f"bee_qr_{secrets.token_hex(3)}", "png")
    qr = qrcode.QRCode(version=1, box_size=12, border=3)
    qr.add_data(data.strip())
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    img.save(out)
    return str(out)


def find_duplicate_files(folder_path: str) -> list:
    """Find exact duplicate files in a folder by size + SHA-256."""
    root = Path(folder_path).resolve()
    by_size = {}
    for p in root.rglob("*"):
        if p.is_file() and not p.is_symlink():
            sz = p.stat().st_size
            if sz > 0:
                by_size.setdefault(sz, []).append(p)
    dupes = []
    for sz, paths in by_size.items():
        if len(paths) < 2:
            continue
        by_hash = {}
        for p in paths:
            h = hashlib.sha256()
            with open(p, "rb") as f:
                while chunk := f.read(512 * 1024):
                    h.update(chunk)
            digest = h.hexdigest()
            by_hash.setdefault(digest, []).append(str(p))
        for group in by_hash.values():
            if len(group) >= 2:
                dupes.append((sz, group))
    return dupes


def bulk_rename_files(file_paths: list, prefix: str = "", suffix: str = "", find_str: str = "", replace_str: str = "") -> int:
    renamed = 0
    for idx, fp in enumerate(file_paths, 1):
        p = eng.validate_input_file(fp, "video")
        stem = p.stem
        if find_str:
            stem = stem.replace(find_str, replace_str)
        new_stem = eng.sanitize_filename(f"{prefix}{stem}{suffix}")
        new_path = p.parent / f"{new_stem}{p.suffix}"
        if new_path != p and not new_path.exists():
            p.rename(new_path)
            renamed += 1
    return renamed


def convert_json_yaml(src_path: str, out_dir: str = "") -> str:
    if not HAS_YAML:
        raise RuntimeError("PyYAML is not installed.")
    src = eng.validate_input_file(src_path, "doc")
    dest = Path(out_dir).resolve() if out_dir else src.parent
    if src.suffix.lower() == ".json":
        data = json.loads(src.read_text(encoding="utf-8"))
        out = eng.safe_output_path(dest, src.stem, "yaml", src)
        out.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    else:
        data = yaml.safe_load(src.read_text(encoding="utf-8"))
        out = eng.safe_output_path(dest, src.stem, "json", src)
        out.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(out)


# =========================================================
# 5. WINDOWS RIGHT-CLICK CONTEXT MENU (HKCU — NO ADMIN NEEDED)
# =========================================================
def _get_launch_command() -> tuple:
    """Return (command_str, icon_str) for Windows Explorer context menu."""
    if getattr(sys, "frozen", False):
        exe = sys.executable
        return f'"{exe}" --donut "%1"', f'"{exe}",0'
    py = sys.executable
    script = os.path.abspath(os.path.join(os.path.dirname(__file__), "bee_convert.py"))
    ico = os.path.abspath(os.path.join(os.path.dirname(__file__), "bee_logo.ico"))
    return f'"{py}" "{script}" --donut "%1"', ico


def is_context_menu_installed() -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\*\shell\BeeConvert"):
            return True
    except Exception:
        return False


def install_context_menu() -> str:
    if os.name != "nt":
        raise RuntimeError("Windows Right-Click menu is only available on Windows.")
    import winreg
    cmd_str, icon_str = _get_launch_command()
    key_path = r"Software\Classes\*\shell\BeeConvert"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "Convert with Bee Convert")
        winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, icon_str)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path + r"\command") as ck:
        winreg.SetValueEx(ck, "", 0, winreg.REG_SZ, cmd_str)
    return "Added 'Convert with Bee Convert' to Windows Right-Click menu!"


def uninstall_context_menu() -> str:
    if os.name != "nt":
        raise RuntimeError("Windows Right-Click menu is only available on Windows.")
    import winreg
    for sub in (r"Software\Classes\*\shell\BeeConvert\command", r"Software\Classes\*\shell\BeeConvert"):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
        except FileNotFoundError:
            pass
    return "Removed 'Convert with Bee Convert' from Windows Right-Click menu."
