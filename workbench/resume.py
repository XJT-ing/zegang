"""Read local résumé uploads and build one editable Word copy per target job.

Input and output stay in memory. No path from the uploaded filename is opened.
"""

from io import BytesIO
import re
from zipfile import BadZipFile, ZipFile

from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from docx.text.paragraph import Paragraph
from pypdf import PdfReader


MAX_UPLOAD = 8 * 1024 * 1024
MAX_TEXT = 40_000
_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_BULLET = re.compile(r"^(?:[•●▪◦◆➢]|[-*]\s+)\s*")
_SECTION = re.compile(
    r"(?:基本信息|个人(?:简介|信息|总结|评价|优势)|自我(?:评价|介绍)|教育(?:背景|经历)|"
    r"(?:工作|实习|实践|科研|项目|校园|竞赛|志愿|社团|科研与项目|实习与项目)(?:经历|经验|成果)|"
    r"(?:专业|技术|个人)?技能(?:特长|清单)?|.{0,5}(?:荣誉|奖项|获奖|证书).{0,5}|"
    r"education|(?:work|project|professional)?experience|projects|skills|summary|awards)"
    r"[：:]?", re.I
)


class _UploadError(ValueError):
    """A safe message controlled by this module, without parser details."""


def _heading(line: str) -> bool:
    return bool(_SECTION.fullmatch("".join(line.split())))


def _clean(text: str) -> str:
    return _INVALID_XML.sub("", text.replace("\r\n", "\n").replace("\r", "\n")).strip()


def _pdf_lines(page_text: str) -> list[str]:
    """Join probable soft wraps without treating every PDF line as a paragraph."""
    lines = []
    for raw in page_text.splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        prev = lines[-1] if lines else ""
        if (len(prev) >= 38 and (len(prev) >= 60 or _BULLET.match(prev) or prev[-1] in "、，,")
                and prev[-1] not in "。！？；：.!?;:"
                and line[-1] in "。！？；.!?;" and "://" not in prev
                and not _BULLET.match(line) and not _heading(line)
                and not re.match(r"(?:\d{1,4}[.、)]|https?://)", line)):
            separator = " " if prev[-1].isascii() and line[0].isascii() else ""
            lines[-1] += separator + line
        else:
            lines.append(line)
    return lines


def _pdf_text(data: bytes) -> str:
    if b"%PDF-" not in data[:1024]:
        raise _UploadError("文件内容与 PDF 格式不符，请重新选择。")
    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted:
        raise _UploadError("请先在本机另存一份无密码的 PDF，或直接粘贴简历文字。")
    if len(reader.pages) > 15:
        raise _UploadError("PDF 最多支持 15 页，请只保留简历正文。")
    lines = []
    for page in reader.pages:
        page_text = page.extract_text()
        if len(page_text) > MAX_TEXT * 2:
            raise _UploadError("PDF 单页内容过长，请复制简历正文后粘贴。")
        lines.extend(_pdf_lines(page_text))
    return "\n".join(lines)


def _docx_text(data: bytes) -> str:
    # Read only the main document. Iterating its paragraph nodes in document
    # order includes tables and text boxes without repeating merged cells.
    with ZipFile(BytesIO(data)) as archive:
        parts = archive.infolist()
        if (len(parts) > 600 or sum(p.file_size for p in parts) > 32 * 1024 * 1024
                or any(p.flag_bits & 1 for p in parts)):
            raise _UploadError("Word 文件过大或已加密，请另存为简化版 DOCX。")
        if archive.namelist().count("word/document.xml") != 1:
            raise _UploadError("未找到唯一的 Word 正文，请确认文件是 DOCX。")
        with archive.open("word/document.xml") as body:
            xml = body.read(MAX_UPLOAD + 1)
    if len(xml) > MAX_UPLOAD or b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
        raise _UploadError("Word 正文结构过大或无法安全解析，请粘贴简历文字。")
    root = parse_xml(xml)
    if root.tag != qn("w:document"):
        raise _UploadError("Word 文件正文格式不受支持，请另存为标准 DOCX。")
    lines = []
    for p in root.iter(qn("w:p")):
        text = Paragraph(p, None).text.strip()
        if text and (p.style or "").startswith("ListBullet") and not _BULLET.match(text):
            text = "• " + text
        lines.append(text)
    return "\n".join(lines)


def extract_resume(data: bytes, filename: str) -> str:
    """Return normalized, editable body text. Errors never echo file contents."""
    if not isinstance(data, bytes) or not data or len(data) > MAX_UPLOAD:
        raise ValueError("请选择非空简历文件，大小不超过 8 MiB。")
    suffix = filename.rpartition(".")[2].lower() if isinstance(filename, str) else ""
    if suffix not in {"txt", "pdf", "docx"}:
        raise ValueError("请上传 PDF、DOCX 或 UTF-8 编码的 TXT，或直接粘贴简历。")
    try:
        if suffix == "txt":
            if b"\0" in data:
                raise UnicodeError()
            text = data.decode("utf-8-sig")
        elif suffix == "pdf":
            text = _pdf_text(data)
        else:
            text = _docx_text(data)
    except UnicodeError:
        raise ValueError("文字编码无法识别，请粘贴简历或另存为 UTF-8 文本。") from None
    except BadZipFile:
        raise ValueError("无法打开 Word 文档，请确认文件完整且为 DOCX。") from None
    except _UploadError:
        raise
    except Exception:
        # Third-party readers have many format-specific exceptions, sometimes
        # including fragments of the file itself. Never expose these to HTTP.
        raise ValueError("简历解析失败，请检查文件是否完好，或粘贴简历文字。") from None
    text = _clean(text)
    if not text:
        raise ValueError("未读到文字。扫描件请先在本机识别文字，再粘贴简历。")
    if len(text) > MAX_TEXT:
        raise ValueError("简历正文超过 4 万字，请仅保留与求职相关的部分。")
    return text


def _style_document(doc) -> None:
    page = doc.sections[0]
    page.page_width, page.page_height = Inches(8.5), Inches(11)
    page.top_margin = page.bottom_margin = Inches(1)
    page.left_margin = page.right_margin = Inches(1)
    for name, size, before, after in (
        ("Normal", 12, 0, 5), ("Title", 18, 0, 6),
        ("Heading 1", 15, 10, 6), ("List Bullet", 12, 0, 4)
    ):
        style = doc.styles[name]
        style.font.name = "Times New Roman"
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string("000000")
        style.font.bold = name in {"Title", "Heading 1"}
        fonts = style.element.get_or_add_rPr().rFonts
        for attr in list(fonts.attrib):
            if "theme" in attr.lower():
                del fonts.attrib[attr]
        fonts.set(qn("w:eastAsia"), "宋体" if size == 12 else "黑体")
        fmt = style.paragraph_format
        fmt.line_spacing = 1.1
        fmt.space_before, fmt.space_after = Pt(before), Pt(after)
        fmt.keep_with_next = size > 12
        fmt.widow_control = True
    for border in doc.styles["Title"].element.xpath("./w:pPr/w:pBdr/w:bottom"):
        border.set(qn("w:val"), "nil")


def make_docx(resume_text: str, title: str, company: str, highlights: list[str]) -> bytes:
    """Render the complete edited résumé plus the user's confirmed additions."""
    if (not all(isinstance(s, str) for s in (resume_text, title, company))
            or not isinstance(highlights, list)
            or any(not isinstance(s, str) for s in highlights)):
        raise ValueError("请检查简历、岗位及补充要点格式。")
    if len(resume_text) > MAX_TEXT or len(resume_text.splitlines()) > 1500:
        raise ValueError("简历最多支持 4 万字、1500 行，请精简后再生成。")
    if len(title) > 200 or len(company) > 200:
        raise ValueError("岗位名称和公司名称请各控制在 200 字内。")
    if len(highlights) > 20 or any(len(s) > 1000 for s in highlights):
        raise ValueError("补充要点最多 20 条，每条不超过 1000 字。")
    lines = [s.strip() for s in _clean(resume_text).splitlines() if s.strip()]
    title, company = (" ".join(_clean(s).split()) for s in (title, company))
    if not lines or not title:
        raise ValueError("请确认简历正文和岗位名称均已填写。")
    doc = Document()
    _style_document(doc)
    doc.core_properties.author = ""
    doc.core_properties.comments = ""
    doc.core_properties.last_modified_by = ""
    doc.core_properties.title = f"应聘 {title}"
    first = lines[0]
    if len(first) <= 20 and not _heading(first) and not _BULLET.match(first):
        doc.add_paragraph(lines.pop(0), "Title")
    target = doc.add_paragraph()
    target.add_run("应聘 " + "  ".join(filter(None, (company, title)))).bold = True
    target.paragraph_format.keep_with_next = True
    # Keep contact lines together, then place confirmed evidence before the
    # first section. No extracted JD language or inferred skills are added.
    first_section = next((i for i, line in enumerate(lines) if _heading(line)), 0)
    if 0 < first_section <= 8:
        for line in lines[:first_section]:
            doc.add_paragraph(line)
        lines = lines[first_section:]
    additions = dict.fromkeys(_BULLET.sub("", _clean(s)) for s in highlights)
    additions.pop("", None)
    if additions:
        doc.add_heading("岗位相关经历", level=1)
        for line in additions:
            doc.add_paragraph(line, "List Bullet")
    for index, line in enumerate(lines):
        if _heading(line):
            doc.add_heading(line, level=1)
        elif _BULLET.match(line):
            doc.add_paragraph(_BULLET.sub("", line), "List Bullet")
        elif (index + 1 < len(lines) and len(line) <= 60 and not line.endswith(("。", "！", "."))
              and (re.search(r"20\d\d", lines[index + 1]) or _BULLET.match(lines[index + 1]))):
            para = doc.add_paragraph()
            para.add_run(line).bold = not bool(re.search(r"20\d\d", line))
            para.paragraph_format.keep_with_next = True
        else:
            doc.add_paragraph(line)
    output = BytesIO()
    doc.save(output)
    return output.getvalue()
