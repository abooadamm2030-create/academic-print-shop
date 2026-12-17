# -*- coding: utf-8 -*-
"""Document conversion (.docx / images -> PDF) and exact PDF page counting.

Strict Python 3.8.10 & Windows 7 SP1 compatibility:
- Uses PyMuPDF (fitz) for fast, exact PDF page counting.
- Uses pywin32 Word COM (win32com.client) for .docx -> PDF with automatic
  fallback to LibreOffice (soffice --headless --convert-to pdf).
- Uses img2pdf (with Pillow EXIF + alpha flattening and Pillow PDF fallback)
  for .jpg / .jpeg / .png -> PDF.
- Safely handles Arabic filenames, spaces, and cleans up temp/ files.
"""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import threading
import uuid
import xml.etree.ElementTree as ET
import zipfile
from typing import Iterable, List, Optional, Sequence, Tuple

from core.models import (
    IMAGE_EXTENSIONS,
    SUPPORTED_EXTENSIONS,
    expand_page_range,
    normalize_paper_size,
)

# Optional runtime imports (guarded for Windows/Linux cross-environment testing)
try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None  # type: ignore

try:
    import img2pdf
except ImportError:
    img2pdf = None  # type: ignore

try:
    from PIL import Image, ImageOps
except ImportError:
    Image = None  # type: ignore
    ImageOps = None  # type: ignore


_WORD_COM_LOCK = threading.Lock()
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ConversionError(RuntimeError):
    """Raised when a file cannot be counted or converted to PDF."""


def _natural_sort_key(text: str) -> List[object]:
    """Sort filenames naturally (e.g., Lesson 2 before Lesson 10)."""
    parts = re.split(r"(\d+)", text.lower())
    key: List[object] = []
    for part in parts:
        if part.isdigit():
            key.append(int(part))
        else:
            key.append(part)
    return key


def get_file_type_label(file_path: str) -> str:
    """Return a clean Arabic/short file type label for display in the queue table."""
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".pdf":
        return "PDF"
    if ext == ".docx":
        return "Word (DOCX)"
    if ext in IMAGE_EXTENSIONS:
        return "صورة ({0})".format(ext.lstrip(".").upper())
    return ext.lstrip(".").upper() or "ملف"


def is_supported_file(file_path: str) -> bool:
    """Check whether file_path is a supported printable file (ignoring Word lock files)."""
    if not file_path:
        return False
    base = os.path.basename(file_path)
    if base.startswith("~$") or base.startswith("."):
        return False
    ext = os.path.splitext(base)[1].lower()
    return ext in SUPPORTED_EXTENSIONS


def collect_supported_files(paths: Sequence[str]) -> List[str]:
    """Recursively collect supported files from dropped/selected files and folders."""
    collected: List[str] = []
    seen = set()

    for raw_path in paths:
        if not raw_path:
            continue
        norm_path = os.path.normpath(os.path.abspath(raw_path))
        if os.path.isfile(norm_path):
            if is_supported_file(norm_path):
                key = os.path.normcase(norm_path)
                if key not in seen:
                    seen.add(key)
                    collected.append(norm_path)
        elif os.path.isdir(norm_path):
            dir_files: List[str] = []
            for root, dirs, files in os.walk(norm_path):
                dirs.sort(key=_natural_sort_key)
                files.sort(key=_natural_sort_key)
                for fname in files:
                    full_path = os.path.normpath(os.path.join(root, fname))
                    if is_supported_file(full_path):
                        dir_files.append(full_path)
            for fpath in dir_files:
                key = os.path.normcase(fpath)
                if key not in seen:
                    seen.add(key)
                    collected.append(fpath)

    return collected


def count_pdf_pages(pdf_path: str) -> int:
    """Return exact page count of a PDF file using PyMuPDF (fitz)."""
    if fitz is None:
        raise ConversionError(
            "مكتبة PyMuPDF (fitz) غير مثبتة. يرجى تثبيتها لحساب صفحات PDF بدقة."
        )
    if not os.path.isfile(pdf_path):
        raise ConversionError("الملف غير موجود: {0}".format(pdf_path))

    doc = None
    try:
        doc = fitz.open(pdf_path)
        if getattr(doc, "needs_pass", False):
            raise ConversionError("ملف PDF محمي بكلمة مرور ولا يمكن طباعته تلقائياً.")
        count = int(doc.page_count)
        if count <= 0:
            raise ConversionError("ملف PDF فارغ (0 صفحات).")
        return count
    except ConversionError:
        raise
    except Exception as exc:
        raise ConversionError(
            "تعذر قراءة ملف PDF ({0}): {1}".format(os.path.basename(pdf_path), exc)
        )
    finally:
        if doc is not None:
            try:
                doc.close()
            except Exception:
                pass


def estimate_docx_pages(docx_path: str) -> int:
    """Read cached page count from DOCX docProps/app.xml for fast queue preview.

    Returns 0 if unavailable; exact page count is computed with PyMuPDF after conversion.
    """
    if not os.path.isfile(docx_path):
        return 0
    try:
        with zipfile.ZipFile(docx_path, "r") as zf:
            if "docProps/app.xml" not in zf.namelist():
                return 0
            xml_bytes = zf.read("docProps/app.xml")
        root = ET.fromstring(xml_bytes)
        for elem in root.iter():
            tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
            if tag == "Pages" and elem.text and elem.text.strip().isdigit():
                val = int(elem.text.strip())
                return val if val > 0 else 0
    except Exception:
        return 0
    return 0


def inspect_file_pages(file_path: str) -> Tuple[int, bool]:
    """Inspect a file when added to the queue.

    Returns:
        Tuple of (page_count, is_exact).
        - PDF: (exact_pages, True) via PyMuPDF.
        - Image: (1, True).
        - DOCX: (estimated_pages_or_1, False) until converted to PDF.
    """
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".pdf":
        return count_pdf_pages(file_path), True
    if ext in IMAGE_EXTENSIONS:
        if Image is not None:
            try:
                with Image.open(file_path) as img:
                    img.verify()
            except Exception as exc:
                raise ConversionError(
                    "ملف الصورة تالف أو غير صالح ({0}): {1}".format(
                        os.path.basename(file_path), exc
                    )
                )
        return 1, True
    if ext == ".docx":
        if not zipfile.is_zipfile(file_path):
            raise ConversionError(
                "ملف Word غير صالح أو تالف: {0}".format(os.path.basename(file_path))
            )
        est = estimate_docx_pages(file_path)
        return (est if est > 0 else 1), False
    raise ConversionError("نوع الملف غير مدعوم: {0}".format(ext))


def find_soffice_executable(configured_path: str = "") -> Optional[str]:
    """Locate LibreOffice soffice executable for fallback .docx conversion."""
    candidates: List[str] = []
    if configured_path and configured_path.strip():
        candidates.append(configured_path.strip())

    # Standard Windows 32-bit / 64-bit LibreOffice installation locations
    program_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    program_files_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    candidates.extend(
        [
            os.path.join(program_files, "LibreOffice", "program", "soffice.exe"),
            os.path.join(program_files_x86, "LibreOffice", "program", "soffice.exe"),
            r"C:\Program Files\LibreOffice\program\soffice.exe",
            r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        ]
    )

    for path in candidates:
        if path and os.path.isfile(path):
            return os.path.normpath(path)

    for binary in ("soffice.exe", "soffice", "libreoffice"):
        found = shutil.which(binary)
        if found:
            return found

    return None


def _convert_docx_via_word_com(docx_path: str, output_pdf_path: str) -> None:
    """Convert .docx to PDF via Microsoft Word COM automation (Windows only)."""
    try:
        import pythoncom  # type: ignore
        import win32com.client  # type: ignore
    except ImportError as exc:
        raise ConversionError("win32com غير متاح: {0}".format(exc))

    abs_in = os.path.abspath(docx_path)
    abs_out = os.path.abspath(output_pdf_path)

    # Serialize COM calls across worker threads for stability on Windows 7/10/11
    with _WORD_COM_LOCK:
        pythoncom.CoInitialize()
        word_app = None
        doc = None
        try:
            word_app = win32com.client.DispatchEx("Word.Application")
            word_app.Visible = False
            word_app.DisplayAlerts = 0  # wdAlertsNone
            try:
                word_app.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
            except Exception:
                pass

            doc = word_app.Documents.Open(
                FileName=abs_in,
                ConfirmConversions=False,
                ReadOnly=True,
                AddToRecentFiles=False,
                Visible=False,
                NoEncodingDialog=True,
            )
            # ExportFormat=17 -> wdExportFormatPDF
            try:
                doc.ExportAsFixedFormat(
                    OutputFileName=abs_out,
                    ExportFormat=17,
                    OpenAfterExport=False,
                    OptimizeFor=0,  # wdExportOptimizeForPrint
                    CreateBookmarks=0,
                )
            except Exception:
                # Fallback to SaveAs2 / SaveAs (FileFormat=17 = wdFormatPDF)
                doc.SaveAs(abs_out, FileFormat=17)

            if not os.path.isfile(abs_out) or os.path.getsize(abs_out) == 0:
                raise ConversionError("لم ينتج Microsoft Word ملف PDF صالح.")
        finally:
            if doc is not None:
                try:
                    doc.Close(SaveChanges=False)
                except Exception:
                    pass
            if word_app is not None:
                try:
                    word_app.Quit(SaveChanges=False)
                except Exception:
                    pass
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass


def _path_to_file_uri(path: str) -> str:
    """Convert a local filesystem path to a LibreOffice-compatible file:/// URI."""
    abs_path = os.path.abspath(path).replace("\\", "/")
    if not abs_path.startswith("/"):
        abs_path = "/" + abs_path
    # Percent-encode spaces for LibreOffice UserInstallation URI
    abs_path = abs_path.replace(" ", "%20")
    return "file://" + abs_path


def _convert_docx_via_soffice(
    docx_path: str,
    output_pdf_path: str,
    temp_dir: str,
    soffice_path: str = "",
    timeout_seconds: int = 180,
) -> None:
    """Convert .docx to PDF via headless LibreOffice (soffice)."""
    exe = find_soffice_executable(soffice_path)
    if not exe:
        raise ConversionError(
            "تعذر العثور على Microsoft Word أو LibreOffice (soffice) لتحويل ملفات Word."
        )

    work_dir = os.path.join(temp_dir, "lo_" + uuid.uuid4().hex[:10])
    profile_dir = os.path.join(work_dir, "profile")
    out_dir = os.path.join(work_dir, "out")
    os.makedirs(profile_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)

    abs_in = os.path.abspath(docx_path)
    cmd = [
        exe,
        "--headless",
        "--nologo",
        "--nodefault",
        "--nofirststartwizard",
        "-env:UserInstallation={0}".format(_path_to_file_uri(profile_dir)),
        "--convert-to",
        "pdf",
        "--outdir",
        out_dir,
        abs_in,
    ]

    try:
        proc = subprocess.run(
            cmd,
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_seconds,
            creationflags=_CREATE_NO_WINDOW,
        )
        if proc.returncode != 0:
            err_text = (proc.stderr or proc.stdout or b"").decode("utf-8", errors="replace").strip()
            raise ConversionError(
                "فشل تحويل LibreOffice (رمز {0}): {1}".format(proc.returncode, err_text)
            )

        # Find generated PDF in out_dir
        generated_pdfs = [
            os.path.join(out_dir, f)
            for f in os.listdir(out_dir)
            if f.lower().endswith(".pdf")
        ]
        if not generated_pdfs:
            raise ConversionError("لم يقم LibreOffice بإنشاء ملف PDF.")

        shutil.move(generated_pdfs[0], output_pdf_path)
        if not os.path.isfile(output_pdf_path) or os.path.getsize(output_pdf_path) == 0:
            raise ConversionError("ملف PDF الناتج من LibreOffice فارغ.")
    except subprocess.TimeoutExpired:
        raise ConversionError("انتهت مهلة تحويل ملف Word عبر LibreOffice.")
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def convert_docx_to_pdf(
    docx_path: str,
    temp_dir: str,
    soffice_path: str = "",
    timeout_seconds: int = 180,
) -> str:
    """Convert a .docx file to a temporary PDF inside temp_dir.

    Tries Microsoft Word COM first, then automatically falls back to headless LibreOffice.
    """
    if not os.path.isfile(docx_path):
        raise ConversionError("ملف Word غير موجود: {0}".format(docx_path))

    os.makedirs(temp_dir, exist_ok=True)
    # Use ASCII-safe unique output filename in temp/ to avoid path length / encoding issues
    output_pdf = os.path.join(temp_dir, "docx_{0}.pdf".format(uuid.uuid4().hex[:12]))

    word_error: Optional[str] = None
    try:
        _convert_docx_via_word_com(docx_path, output_pdf)
        return output_pdf
    except Exception as exc:
        word_error = str(exc)
        cleanup_file(output_pdf)

    try:
        _convert_docx_via_soffice(
            docx_path=docx_path,
            output_pdf_path=output_pdf,
            temp_dir=temp_dir,
            soffice_path=soffice_path,
            timeout_seconds=timeout_seconds,
        )
        return output_pdf
    except Exception as soffice_exc:
        cleanup_file(output_pdf)
        raise ConversionError(
            "فشل تحويل ملف Word ({0}).\n"
            "- محاولة Microsoft Word: {1}\n"
            "- محاولة LibreOffice: {2}".format(
                os.path.basename(docx_path), word_error, soffice_exc
            )
        )


def convert_image_to_pdf(image_path: str, temp_dir: str) -> str:
    """Convert a .jpg / .jpeg / .png image into a single-page A4 PDF in temp_dir.

    Uses img2pdf (after safely fixing EXIF orientation and flattening alpha channels
    via Pillow), with automatic fallback to Pillow's built-in PDF writer.
    """
    if not os.path.isfile(image_path):
        raise ConversionError("ملف الصورة غير موجود: {0}".format(image_path))

    os.makedirs(temp_dir, exist_ok=True)
    output_pdf = os.path.join(temp_dir, "img_{0}.pdf".format(uuid.uuid4().hex[:12]))

    prepared_bytes: Optional[bytes] = None

    if Image is not None:
        try:
            with Image.open(image_path) as img:
                # Apply EXIF rotation so portrait phone photos print upright
                if ImageOps is not None:
                    img = ImageOps.exif_transpose(img)

                has_alpha = (
                    img.mode in ("RGBA", "LA", "PA")
                    or (img.mode == "P" and "transparency" in img.info)
                )

                if has_alpha:
                    rgba = img.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.split()[-1])
                    rgb_img = bg
                elif img.mode != "RGB":
                    rgb_img = img.convert("RGB")
                else:
                    rgb_img = img

                # Save clean JPEG/PNG in memory for img2pdf (lossless PNG for non-JPEG)
                ext = os.path.splitext(image_path)[1].lower()
                buf = io.BytesIO()
                if ext in (".jpg", ".jpeg") and not has_alpha:
                    rgb_img.save(buf, format="JPEG", quality=95)
                else:
                    rgb_img.save(buf, format="PNG")
                prepared_bytes = buf.getvalue()
        except Exception as exc:
            raise ConversionError(
                "تعذر فتح الصورة ({0}): {1}".format(os.path.basename(image_path), exc)
            )

    # Primary: img2pdf fitted neatly to A4 page (210mm x 297mm)
    if img2pdf is not None:
        try:
            a4_layout = img2pdf.get_layout_fun(
                (img2pdf.mm_to_pt(210), img2pdf.mm_to_pt(297))
            )
            source_data = prepared_bytes if prepared_bytes is not None else image_path
            pdf_bytes = img2pdf.convert(source_data, layout_fun=a4_layout)
            with open(output_pdf, "wb") as fh:
                fh.write(pdf_bytes)
            if os.path.isfile(output_pdf) and os.path.getsize(output_pdf) > 0:
                return output_pdf
        except Exception:
            cleanup_file(output_pdf)

    # Fallback: Pillow native PDF export
    if Image is not None:
        try:
            with Image.open(image_path) as img:
                if ImageOps is not None:
                    img = ImageOps.exif_transpose(img)
                if img.mode in ("RGBA", "LA", "PA"):
                    rgba = img.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.split()[-1])
                    rgb_img = bg
                else:
                    rgb_img = img.convert("RGB")
                rgb_img.save(output_pdf, "PDF", resolution=150.0)
            if os.path.isfile(output_pdf) and os.path.getsize(output_pdf) > 0:
                return output_pdf
        except Exception as exc:
            cleanup_file(output_pdf)
            raise ConversionError(
                "فشل تحويل الصورة إلى PDF ({0}): {1}".format(
                    os.path.basename(image_path), exc
                )
            )

    raise ConversionError(
        "مكتبات تحويل الصور (img2pdf / Pillow) غير متوفرة."
    )


def ensure_pdf_and_count(
    file_path: str,
    temp_dir: str,
    soffice_path: str = "",
) -> Tuple[str, int, bool]:
    """Ensure a file is ready as PDF and return (pdf_path, exact_page_count, is_temp).

    - PDF files are NOT copied; returns (file_path, page_count, False).
    - DOCX files are converted to temp_dir and counted via PyMuPDF; returns (temp_pdf, page_count, True).
    - Image files are converted to temp_dir; returns (temp_pdf, 1, True).
    """
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".pdf":
        pages = count_pdf_pages(file_path)
        return file_path, pages, False

    if ext == ".docx":
        temp_pdf = convert_docx_to_pdf(
            docx_path=file_path,
            temp_dir=temp_dir,
            soffice_path=soffice_path,
        )
        pages = count_pdf_pages(temp_pdf)
        return temp_pdf, pages, True

    if ext in IMAGE_EXTENSIONS:
        temp_pdf = convert_image_to_pdf(image_path=file_path, temp_dir=temp_dir)
        # Images are always 1 page, verify with PyMuPDF if available
        pages = count_pdf_pages(temp_pdf) if fitz is not None else 1
        return temp_pdf, pages, True

    raise ConversionError("نوع الملف غير مدعوم للطباعة: {0}".format(ext))


def optimize_pdf_for_fast_print(
    pdf_path: str,
    temp_dir: str,
    target_dpi: int = 175,
    monochrome: bool = False,
    jpeg_quality: int = 80,
) -> Tuple[str, int, int]:
    """Pre-process a heavy PDF into temp/ for fast printing without printer stalls.

    Performs:
    - Downsampling oversized embedded images to target_dpi (clamped to 150-200 DPI).
    - Optional grayscale conversion when monochrome printing is selected.
    - Full PDF stream compression & deduplication (deflate=True, garbage=4, clean=True).

    Returns:
        Tuple of (optimized_pdf_path, original_size_bytes, optimized_size_bytes).
    """
    if fitz is None:
        raise ConversionError(
            "مكتبة PyMuPDF (fitz) غير مثبتة. يتعذر تبسيط ملفات PDF التقيلة."
        )
    if not pdf_path or not os.path.isfile(pdf_path):
        raise ConversionError("ملف PDF غير موجود للتبسيط: {0}".format(pdf_path))

    os.makedirs(temp_dir, exist_ok=True)
    safe_dpi = max(150, min(200, int(target_dpi)))
    original_size = os.path.getsize(pdf_path)
    output_pdf = os.path.join(temp_dir, "opt_{0}.pdf".format(uuid.uuid4().hex[:12]))

    # Conservative fallback pixel ceiling for an A4 page at target_dpi (~11.69 inches)
    max_a4_px = int(11.7 * safe_dpi)
    resample_filter = getattr(Image, "LANCZOS", 1) if Image is not None else 1

    doc = None
    try:
        doc = fitz.open(pdf_path)
        if getattr(doc, "needs_pass", False):
            raise ConversionError("ملف PDF محمي بكلمة مرور ولا يمكن تبسيطه.")

        # Process embedded images when Pillow + PyMuPDF replace_image are available
        if Image is not None:
            processed_xrefs = set()
            for page_index in range(doc.page_count):
                page = doc.load_page(page_index)
                can_replace = hasattr(page, "replace_image")
                if not can_replace:
                    break
                try:
                    images = page.get_images(full=True)
                except Exception:
                    continue

                for img_info in images:
                    xref = int(img_info[0])
                    if xref <= 0 or xref in processed_xrefs:
                        continue
                    processed_xrefs.add(xref)

                    try:
                        base_img = doc.extract_image(xref)
                    except Exception:
                        continue
                    if not base_img or not base_img.get("image"):
                        continue

                    # Preserve images with alpha soft-masks (e.g., transparent logos) untouched
                    if int(base_img.get("smask") or 0) > 0:
                        continue

                    raw_bytes = base_img["image"]
                    img_w = int(base_img.get("width") or 0)
                    img_h = int(base_img.get("height") or 0)
                    if img_w <= 0 or img_h <= 0:
                        continue

                    # Compute actual rendered DPI on page when rect is available
                    actual_dpi = 0.0
                    try:
                        rects = page.get_image_rects(xref) if hasattr(page, "get_image_rects") else []
                        for rect in rects:
                            w_in = max(rect.width / 72.0, 0.1)
                            h_in = max(rect.height / 72.0, 0.1)
                            actual_dpi = max(actual_dpi, img_w / w_in, img_h / h_in)
                    except Exception:
                        actual_dpi = 0.0

                    if actual_dpi <= 0.0:
                        longest = max(img_w, img_h)
                        if longest > max_a4_px:
                            actual_dpi = safe_dpi * (float(longest) / float(max_a4_px))
                        else:
                            actual_dpi = float(safe_dpi)

                    needs_downsample = actual_dpi > (safe_dpi * 1.15)
                    colorspace_id = int(base_img.get("colorspace") or 0)
                    is_already_gray = colorspace_id == 1
                    needs_grayscale = monochrome and not is_already_gray
                    is_bloated = len(raw_bytes) > 250 * 1024

                    if not (needs_downsample or needs_grayscale or is_bloated):
                        continue

                    try:
                        with Image.open(io.BytesIO(raw_bytes)) as pil_img:
                            if needs_downsample:
                                scale = float(safe_dpi) / float(actual_dpi)
                                new_w = max(1, int(round(pil_img.width * scale)))
                                new_h = max(1, int(round(pil_img.height * scale)))
                                if new_w < pil_img.width or new_h < pil_img.height:
                                    pil_img = pil_img.resize((new_w, new_h), resample_filter)

                            if monochrome:
                                if pil_img.mode != "L":
                                    pil_img = pil_img.convert("L")
                            else:
                                if pil_img.mode in ("RGBA", "LA", "PA"):
                                    rgba = pil_img.convert("RGBA")
                                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                                    bg.paste(rgba, mask=rgba.split()[-1])
                                    pil_img = bg
                                elif pil_img.mode != "RGB":
                                    pil_img = pil_img.convert("RGB")

                            out_buf = io.BytesIO()
                            pil_img.save(
                                out_buf,
                                format="JPEG",
                                quality=max(50, min(95, int(jpeg_quality))),
                                optimize=True,
                            )
                            new_bytes = out_buf.getvalue()

                        # Only replace if smaller or grayscale conversion was explicitly needed
                        if new_bytes and (len(new_bytes) < len(raw_bytes) or needs_grayscale):
                            page.replace_image(xref, stream=new_bytes)
                    except Exception:
                        continue

        # Save with full stream deflation and object garbage collection
        try:
            doc.save(output_pdf, garbage=4, deflate=True, clean=True)
        except TypeError:
            doc.save(output_pdf, garbage=4, deflate=True)

        if not os.path.isfile(output_pdf) or os.path.getsize(output_pdf) == 0:
            raise ConversionError("فشل حفظ ملف PDF بعد التبسيط.")

        optimized_size = os.path.getsize(output_pdf)
        return output_pdf, original_size, optimized_size
    except ConversionError:
        cleanup_file(output_pdf)
        raise
    except Exception as exc:
        cleanup_file(output_pdf)
        raise ConversionError(
            "تعذر تبسيط ملف PDF ({0}): {1}".format(os.path.basename(pdf_path), exc)
        )
    finally:
        if doc is not None:
            try:
                doc.close()
            except Exception:
                pass


def split_pdf_cover_and_body(
    pdf_path: str,
    temp_dir: str,
) -> Tuple[str, str, int]:
    """Split a multi-page PDF into page 1 (cover) and pages 2..end (body) in temp/.

    Returns:
        Tuple of (cover_pdf_path, body_pdf_path, body_page_count).
    Raises:
        ConversionError if PyMuPDF is missing or the PDF has fewer than 2 pages.
    """
    if fitz is None:
        raise ConversionError(
            "مكتبة PyMuPDF (fitz) غير مثبتة. يتعذر فصل صفحة الغلاف عن باقي الملف."
        )
    if not pdf_path or not os.path.isfile(pdf_path):
        raise ConversionError("ملف PDF غير موجود لفصل الغلاف: {0}".format(pdf_path))

    os.makedirs(temp_dir, exist_ok=True)
    token = uuid.uuid4().hex[:10]
    cover_pdf = os.path.join(temp_dir, "cover_{0}.pdf".format(token))
    body_pdf = os.path.join(temp_dir, "body_{0}.pdf".format(token))

    src = None
    cover_doc = None
    body_doc = None
    try:
        src = fitz.open(pdf_path)
        if getattr(src, "needs_pass", False):
            raise ConversionError("ملف PDF محمي بكلمة مرور ولا يمكن فصل الغلاف.")
        total_pages = int(src.page_count)
        if total_pages < 2:
            raise ConversionError(
                "الملف يتكون من صفحة واحدة فقط ولا يمكن فصله إلى غلاف وداخلي."
            )

        cover_doc = fitz.open()
        cover_doc.insert_pdf(src, from_page=0, to_page=0)
        cover_doc.save(cover_pdf, garbage=4, deflate=True)

        body_doc = fitz.open()
        body_doc.insert_pdf(src, from_page=1, to_page=total_pages - 1)
        body_doc.save(body_pdf, garbage=4, deflate=True)

        if not (os.path.isfile(cover_pdf) and os.path.isfile(body_pdf)):
            raise ConversionError("فشل حفظ ملفات الغلاف والداخلي المؤقتة.")

        return cover_pdf, body_pdf, total_pages - 1
    except ConversionError:
        cleanup_file(cover_pdf)
        cleanup_file(body_pdf)
        raise
    except Exception as exc:
        cleanup_file(cover_pdf)
        cleanup_file(body_pdf)
        raise ConversionError(
            "تعذر فصل الغلاف عن الملف ({0}): {1}".format(os.path.basename(pdf_path), exc)
        )
    finally:
        for d in (cover_doc, body_doc, src):
            if d is not None:
                try:
                    d.close()
                except Exception:
                    pass


# Landscape sheet dimensions in PDF points (width x height, 72 pt = 1 inch)
_LANDSCAPE_PAPER_PT = {
    "A4": (842.0, 595.0),
    "B5": (728.5, 516.0),
    "A5": (595.0, 420.0),
    "A3": (1191.0, 842.0),
}


def get_landscape_paper_size_pt(target_paper: str = "A4") -> Tuple[float, float]:
    """Return landscape (width_pt, height_pt) for the requested paper size (defaults to A4)."""
    norm = normalize_paper_size(target_paper)
    return _LANDSCAPE_PAPER_PT.get(norm, _LANDSCAPE_PAPER_PT["A4"])


def create_2up_pdf(
    input_pdf: str,
    output_pdf: str,
    target_paper: str = "A4",
    rtl: bool = True,
    page_range: str = "",
    margin_pt: float = 12.0,
    gap_pt: float = 10.0,
) -> int:
    """Impose 2 source PDF pages side-by-side onto landscape sheets using PyMuPDF.

    Preserves crisp vector text/graphics and aspect ratio via ``show_pdf_page()``.
    - ``rtl=True`` (Arabic default): places first/odd page on the RIGHT half and
      second/even page on the LEFT half.
    - ``rtl=False`` (LTR): places first/odd page on the LEFT half and second/even
      page on the RIGHT half.
    - ``page_range`` (optional): if provided, filters source pages BEFORE imposing
      so the resulting 2-up PDF contains only the requested pages.

    Returns:
        Number of output 2-up landscape pages written (``ceil(selected_pages / 2)``).
    """
    if fitz is None:
        raise ConversionError(
            "مكتبة PyMuPDF (fitz) غير مثبتة. يتعذر تجهيز طباعة ورقتين في الورقة (2 في 1)."
        )
    if not input_pdf or not os.path.isfile(input_pdf):
        raise ConversionError("ملف PDF غير موجود لتجهيز 2 في 1: {0}".format(input_pdf))

    parent = os.path.dirname(os.path.abspath(output_pdf))
    if parent:
        os.makedirs(parent, exist_ok=True)

    sheet_w, sheet_h = get_landscape_paper_size_pt(target_paper)
    margin = max(0.0, float(margin_pt))
    gap = max(0.0, float(gap_pt))
    half_w = (sheet_w - (2.0 * margin) - gap) / 2.0
    slot_h = sheet_h - (2.0 * margin)

    left_rect = fitz.Rect(margin, margin, margin + half_w, margin + slot_h)
    right_rect = fitz.Rect(margin + half_w + gap, margin, sheet_w - margin, margin + slot_h)

    src_doc = None
    out_doc = None
    try:
        src_doc = fitz.open(input_pdf)
        if getattr(src_doc, "needs_pass", False):
            raise ConversionError("ملف PDF محمي بكلمة مرور ولا يمكن تجهيزه 2 في 1.")

        total_src = int(src_doc.page_count)
        if total_src <= 0:
            raise ConversionError("ملف PDF فارغ (0 صفحات).")

        # Determine 0-based source page indices (applying page_range before 2-up imposition)
        if page_range and page_range.strip():
            selected_1based = expand_page_range(page_range, total_src)
            src_indices = [p - 1 for p in selected_1based if 1 <= p <= total_src]
        else:
            src_indices = list(range(total_src))

        if not src_indices:
            raise ConversionError("نطاق الصفحات المحدد لا يطابق أي صفحة داخل الملف.")

        out_doc = fitz.open()
        for idx in range(0, len(src_indices), 2):
            first_pno = src_indices[idx]
            second_pno = src_indices[idx + 1] if (idx + 1) < len(src_indices) else None

            out_page = out_doc.new_page(width=sheet_w, height=sheet_h)

            if rtl:
                first_rect = right_rect
                second_rect = left_rect
            else:
                first_rect = left_rect
                second_rect = right_rect

            try:
                out_page.show_pdf_page(first_rect, src_doc, first_pno, keep_proportion=True)
            except TypeError:
                out_page.show_pdf_page(first_rect, src_doc, first_pno)

            if second_pno is not None:
                try:
                    out_page.show_pdf_page(second_rect, src_doc, second_pno, keep_proportion=True)
                except TypeError:
                    out_page.show_pdf_page(second_rect, src_doc, second_pno)

        out_pages = int(out_doc.page_count)
        out_doc.save(output_pdf, garbage=4, deflate=True)

        if not os.path.isfile(output_pdf) or os.path.getsize(output_pdf) == 0:
            raise ConversionError("فشل حفظ ملف PDF بعد دمج ورقتين في الورقة.")

        return out_pages
    except ConversionError:
        cleanup_file(output_pdf)
        raise
    except Exception as exc:
        cleanup_file(output_pdf)
        raise ConversionError(
            "تعذر تجهيز 2 في 1 للملف ({0}): {1}".format(os.path.basename(input_pdf), exc)
        )
    finally:
        for d in (out_doc, src_doc):
            if d is not None:
                try:
                    d.close()
                except Exception:
                    pass


def cleanup_file(path: Optional[str]) -> None:
    """Safely remove a temporary file if it exists."""
    if not path:
        return
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError:
        pass


def cleanup_files(paths: Iterable[Optional[str]]) -> None:
    """Safely remove multiple temporary files."""
    for p in paths:
        cleanup_file(p)


def cleanup_temp_dir(temp_dir: str) -> int:
    """Remove all generated files and subdirectories inside temp_dir (preserving .gitkeep).

    Returns count of removed items.
    """
    if not temp_dir or not os.path.isdir(temp_dir):
        return 0
    removed = 0
    for entry in os.listdir(temp_dir):
        if entry == ".gitkeep":
            continue
        full = os.path.join(temp_dir, entry)
        try:
            if os.path.isdir(full):
                shutil.rmtree(full, ignore_errors=True)
                removed += 1
            elif os.path.isfile(full):
                os.remove(full)
                removed += 1
        except OSError:
            pass
    return removed
