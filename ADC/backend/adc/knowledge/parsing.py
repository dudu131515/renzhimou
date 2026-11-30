from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath
import posixpath
import re
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile


MAX_CHUNKS = 600
CHUNK_LENGTH = 430
MAX_XML_BYTES = 8 * 1024 * 1024
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"w": W, "p": P, "a": A}
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")
PUNCTUATION = re.compile(r"(?<=[。！？；!?;])\s*|\n+")


class ParseProblem(ValueError):
    pass


@dataclass(frozen=True)
class Section:
    text: str
    heading: str = ""
    kind: str = ""
    number: int | None = None


def visible_text(text):
    return re.sub(r"[^\S\n]+", " ", text.replace("\r\n", "\n").replace("\r", "\n")).strip()


def plain_text(raw, markdown):
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ParseProblem("文本编码无法识别，请保存为 UTF-8 后重试。")
    if re.search(r"[\x00-\x08\x0e-\x1f]", text):
        raise ParseProblem("文件不是可读取的文本，请检查扩展名和编码。")
    heading = ""
    for line in text.splitlines():
        match = HEADING.match(line) if markdown else None
        if match:
            heading = match[1]
        elif line.strip():
            yield Section(visible_text(line), heading)


def pdf_sections(raw):
    if not raw.startswith(b"%PDF-"):
        raise ParseProblem("PDF 格式不正确或文件已损坏。")
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError:
        raise ParseProblem("服务器缺少 PDF 解析组件。") from None
    try:
        reader = PdfReader(BytesIO(raw))
        if reader.is_encrypted:
            raise ParseProblem("PDF 已加密，请上传可直接读取的副本。")
        if len(reader.pages) > 200:
            raise ParseProblem("PDF 超过 200 页，请拆分后上传。")
        for number, page in enumerate(reader.pages, 1):
            text = visible_text(page.extract_text() or "")
            if text:
                first_line = text.splitlines()[0]
                yield Section(text, first_line[:180] if len(first_line) <= 65 else "", "page", number)
    except (PdfReadError, EOFError, OSError, TypeError, IndexError, RecursionError):
        raise ParseProblem("PDF 解析失败，文件可能已损坏。") from None


def xml_part(archive, name):
    info = archive.getinfo(name)
    if info.file_size > MAX_XML_BYTES:
        raise ParseProblem("Office 文件的一个章节过大，请拆分后重试。")
    xml = archive.read(info)
    if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
        raise ParseProblem("Office 文件含有无法处理的文档声明。")
    return ET.fromstring(xml)


def word_sections(archive):
    doc = xml_part(archive, "word/document.xml")
    heading_styles = {"Title", *(f"Heading{i}" for i in range(1, 10))}
    if "word/styles.xml" in archive.namelist():
        for style in xml_part(archive, "word/styles.xml").findall("w:style", NS):
            if style.find("w:pPr/w:outlineLvl", NS) is not None or style.get(f"{{{W}}}styleId") in heading_styles:
                heading_styles.add(style.get(f"{{{W}}}styleId"))
    page = 1 if doc.find(".//w:lastRenderedPageBreak", NS) is not None or any(
        node.get(f"{{{W}}}type") == "page" for node in doc.findall(".//w:br", NS)
    ) else None
    heading = ""
    for paragraph in doc.findall(".//w:body//w:p", NS):
        style = paragraph.find("w:pPr/w:pStyle", NS)
        paragraphs = [""]
        for element in paragraph.iter():
            if element.tag == f"{{{W}}}t":
                paragraphs[-1] += element.text or ""
            elif element.tag == f"{{{W}}}lastRenderedPageBreak" or (
                element.tag == f"{{{W}}}br" and element.get(f"{{{W}}}type") == "page"
            ):
                paragraphs.append("")
        for index, text in enumerate(paragraphs):
            if index and page is not None:
                page += 1
            text = visible_text(text)
            if not text:
                continue
            if style is not None and style.get(f"{{{W}}}val") in heading_styles:
                heading = text
            yield Section(text, heading, "page" if page is not None else "", page)


def slide_sections(archive):
    presentation = xml_part(archive, "ppt/presentation.xml")
    relationships = xml_part(archive, "ppt/_rels/presentation.xml.rels")
    paths = {link.get("Id"): link.get("Target", "") for link in relationships if link.get("TargetMode") != "External"}
    slide_nodes = presentation.findall("p:sldIdLst/p:sldId", NS)
    if len(slide_nodes) > 200:
        raise ParseProblem("演示文稿超过 200 页，请拆分后上传。")
    for number, node in enumerate(slide_nodes, 1):
        target = paths.get(node.get(f"{{{R}}}id"), "")
        path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else "ppt/" + target)
        if not re.fullmatch(r"ppt/slides/slide[0-9]+\.xml", path):
            raise ParseProblem("PPTX 幻灯片关系不正确。")
        slide = xml_part(archive, path)
        texts = [visible_text("".join(element.text or "" for element in paragraph.findall(".//a:t", NS)))
                 for paragraph in slide.findall(".//a:p", NS)]
        texts = [text for text in texts if text]
        if texts:
            yield Section("\n".join(texts), texts[0], "slide", number)


def office_sections(raw, suffix):
    try:
        with ZipFile(BytesIO(raw)) as archive:
            files = archive.infolist()
            if len(files) > 3000 or sum(info.file_size for info in files) > 48 * 1024 * 1024:
                raise ParseProblem("Office 文件解压后过大，请拆分后上传。")
            content_types = xml_part(archive, "[Content_Types].xml")
            expected = "/word/document.xml" if suffix == ".docx" else "/ppt/presentation.xml"
            if expected not in {node.get("PartName") for node in content_types}:
                raise ParseProblem("Office 文件格式与扩展名不一致。")
            yield from (word_sections(archive) if suffix == ".docx" else slide_sections(archive))
    except (BadZipFile, ET.ParseError, KeyError, RuntimeError, NotImplementedError, OSError):
        raise ParseProblem("Office 文件损坏或已加密，无法读取文档结构。") from None


def segment(sections):
    chunks = []
    pending = ""
    location = ("", "", None)
    for section in sections:
        next_location = (section.heading[:180], section.kind, section.number)
        for sentence in PUNCTUATION.split(section.text):
            for offset in range(0, len(sentence), CHUNK_LENGTH):
                part = sentence[offset:offset + CHUNK_LENGTH].strip()
                if not part:
                    continue
                if pending and (location != next_location or len(pending) + len(part) + 1 > CHUNK_LENGTH):
                    chunks.append(Section(pending, *location))
                    pending = ""
                    if len(chunks) >= MAX_CHUNKS:
                        raise ParseProblem("文档文字过多，请拆分后上传。")
                pending = (pending + "\n" + part).strip()
                location = next_location
    if pending:
        chunks.append(Section(pending, *location))
    return chunks


def parse_document(raw, filename):
    suffix = PurePosixPath(filename).suffix.lower()
    if suffix == ".pdf":
        sections = pdf_sections(raw)
    elif suffix in {".docx", ".pptx"}:
        sections = office_sections(raw, suffix)
    else:
        sections = plain_text(raw, suffix == ".md")
    chunks = segment(sections)
    if not chunks:
        if suffix == ".pdf":
            raise ParseProblem("PDF 无可提取的文字。扫描件请先 OCR 再上传。")
        raise ParseProblem("没有提取到可入库的文字。")
    return chunks
