"""Local text extraction for uploaded fiction/style samples."""
import io
import posixpath
import re
import sys
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from .logic import AppError, require

VENDOR = Path(__file__).resolve().parents[1] / '.vendor'
if str(VENDOR) not in sys.path:
    sys.path.insert(0, str(VENDOR))
FORMATS = {'.txt', '.md', '.markdown', '.html', '.htm', '.docx', '.epub', '.rtf', '.pdf', '.odt'}
MAX_UPLOAD = 12 * 1024 * 1024
MAX_TEXT = 4_000_000


def decode_text(raw):
    codecs = ['utf-8-sig', 'gb18030', 'big5', 'cp1252']
    if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        codecs.insert(0, 'utf-16')
    for codec in codecs:
        try:
            return raw.decode(codec), codec
        except UnicodeError:
            pass
    raise AppError('TEXT_ENCODING', '请将文本另存为 UTF-8 后上传。')


class TextHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.skip = [], 0
    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.skip += 1
        elif tag in ('p', 'div', 'br', 'h1', 'h2', 'h3', 'li', 'tr', 'section') and not self.skip:
            self.parts.append('\n')
    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.skip = max(0, self.skip - 1)
        elif tag in ('p', 'div', 'li', 'section') and not self.skip:
            self.parts.append('\n')
    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_text(value):
    parser = TextHTML()
    parser.feed(value)
    return ''.join(parser.parts)


def safe_zip(raw):
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
        info = archive.infolist()
        require(len(info) <= 20000 and sum(i.file_size for i in info) <= 100 * 1024 * 1024 and all(i.file_size <= 12 * 1024 * 1024 for i in info), 'DOCUMENT_TOO_LARGE', '压缩文档过大，请导出所需章节后上传。')
        return archive
    except zipfile.BadZipFile:
        raise AppError('INVALID_DOCUMENT', '文档已损坏，请重新导出后上传。')


def xml_root(raw):
    require(b'<!ENTITY' not in raw.upper() and b'<!DOCTYPE' not in raw.upper(), 'INVALID_DOCUMENT', '请重新导出标准文档后上传。')
    return ET.fromstring(raw)


def rtf_text(raw):
    source = raw.decode('latin1')
    code = re.search(r'\\ansicpg(\d+)', source)
    encoding = 'cp' + code.group(1) if code else 'cp1252'
    if encoding == 'cp65001':
        encoding = 'utf-8'
    stack, skip, uc, fallback, out, binary = [], False, 1, 0, [], bytearray()
    destinations = {'fonttbl', 'colortbl', 'stylesheet', 'info', 'pict', 'object', 'header', 'footer', 'fldinst', 'generator'}
    def flush():
        if binary:
            try:
                out.append(bytes(binary).decode(encoding, errors='replace'))
            except LookupError:
                out.append(bytes(binary).decode('cp1252', errors='replace'))
            binary.clear()
    pattern = r"\\([a-zA-Z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z])|([{}])|([^\\{}]+)"
    for token in re.finditer(pattern, source):
        word, number, hexcode, symbol, brace, plain = token.groups()
        if hexcode:
            if fallback:
                fallback -= 1
            elif not skip:
                binary.append(int(hexcode, 16))
            continue
        flush()
        if brace == '{':
            stack.append((skip, uc))
        elif brace == '}':
            if stack:
                skip, uc = stack.pop()
        elif word:
            if word in destinations:
                skip = True
            elif word == 'uc':
                uc = max(0, int(number or 1))
            elif word == 'u' and number and not skip:
                out.append(chr(int(number) % 65536))
                fallback = uc
            elif word in ('par', 'line') and not skip:
                out.append('\n')
            elif word == 'tab' and not skip:
                out.append('\t')
            elif word in ('emdash', 'endash', 'lquote', 'rquote', 'ldblquote', 'rdblquote') and not skip:
                out.append({'emdash': '—', 'endash': '–', 'lquote': '‘', 'rquote': '’', 'ldblquote': '“', 'rdblquote': '”'}[word])
        elif symbol == '*':
            skip = True
        elif symbol and not skip:
            if fallback:
                fallback -= 1
            else:
                out.append({'~': ' ', '_': '-', '-': ''}.get(symbol, symbol))
        elif plain and not skip:
            count = min(fallback, len(plain))
            fallback -= count
            plain = plain[count:]
            try:
                out.append(plain.encode('latin1').decode(encoding, errors='replace'))
            except LookupError:
                out.append(plain)
    flush()
    return ''.join(out)


def extract_document(name, raw, full_text=False):
    suffix = Path(name).suffix.lower()
    require(suffix in FORMATS, 'UNSUPPORTED_FORMAT', '支持 TXT、Markdown、DOCX、PDF、EPUB、HTML、RTF 和 ODT；旧版 DOC 请先另存为 DOCX。')
    require(0 < len(raw) <= MAX_UPLOAD, 'UPLOAD_SIZE', '单个样本请控制在 12 MB 以内。', 413)
    metadata = {'format': suffix.lstrip('.'), 'bytes': len(raw)}
    try:
        if suffix in ('.txt', '.md', '.markdown', '.html', '.htm'):
            text, codec = decode_text(raw)
            metadata['encoding'] = codec
            if suffix in ('.html', '.htm'):
                text = html_text(text)
        elif suffix == '.rtf':
            text = rtf_text(raw)
        elif suffix in ('.docx', '.odt'):
            with safe_zip(raw) as archive:
                if suffix == '.docx':
                    root = xml_root(archive.read('word/document.xml'))
                    text = '\n\n'.join(''.join(n.text or '' for n in p.iter() if n.tag.rsplit('}', 1)[-1] == 't') for p in root.iter() if p.tag.rsplit('}', 1)[-1] == 'p')
                else:
                    root = xml_root(archive.read('content.xml'))
                    text = '\n\n'.join(''.join(p.itertext()) for p in root.iter() if p.tag.rsplit('}', 1)[-1] in ('p', 'h'))
        elif suffix == '.epub':
            with safe_zip(raw) as archive:
                names = archive.namelist()
                files = []
                if 'META-INF/container.xml' in names:
                    container = xml_root(archive.read('META-INF/container.xml'))
                    opf = next((node.attrib.get('full-path') for node in container.iter() if node.tag.rsplit('}', 1)[-1] == 'rootfile'), None)
                    if opf and opf in names:
                        package = xml_root(archive.read(opf))
                        items = {n.attrib['id']: n.attrib.get('href', '') for n in package.iter() if n.tag.rsplit('}', 1)[-1] == 'item' and 'id' in n.attrib}
                        for node in package.iter():
                            if node.tag.rsplit('}', 1)[-1] == 'itemref':
                                path = posixpath.normpath(posixpath.join(posixpath.dirname(opf), unquote(items.get(node.attrib.get('idref'), '')).split('#')[0]))
                                if path in names:
                                    files.append(path)
                if not files:
                    files = sorted(n for n in names if n.lower().endswith(('.xhtml', '.html', '.htm')))
                text = '\n\n'.join(html_text(decode_text(archive.read(n))[0]) for n in files)
        else:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(raw), strict=False)
            if reader.is_encrypted:
                require(reader.decrypt(''), 'ENCRYPTED_DOCUMENT', '请上传已解密的 PDF 文本版。')
            require(len(reader.pages) <= 1500, 'DOCUMENT_TOO_LARGE', '请将 PDF 分卷后上传，每份最多 1500 页。')
            metadata['pages'] = len(reader.pages)
            chunks = []
            for page in reader.pages:
                stream = page.get_contents()
                require(stream is None or len(stream.get_data()) <= 12 * 1024 * 1024, 'DOCUMENT_TOO_LARGE', 'PDF 页面内容过大，请重新导出文本版。')
                chunks.append(page.extract_text() or '')
            text = '\n\n'.join(chunks)
    except AppError:
        raise
    except Exception:
        raise AppError('DOCUMENT_PARSE', '这份文档读取失败，请另存为 TXT 或 DOCX 后重试。')
    text = text.replace('\x00', '').replace('\r\n', '\n').replace('\r', '\n')
    text = re.sub(r'\n[ \t]*\n(?:[ \t]*\n)+', '\n\n', text).strip()
    require(bool(text), 'EMPTY_DOCUMENT', '样本没有可读取的文字。扫描 PDF 请先进行文字识别，或上传文本版。')
    metadata['truncated'] = not full_text and len(text) > MAX_TEXT
    return text if full_text else text[:MAX_TEXT], metadata


def select_passages(text, maximum=12000):
    paragraphs = []
    for match in re.finditer(r'[^\n]+', text):
        body = match.group()
        offset = match.start() + len(body) - len(body.lstrip())
        body = body.strip()
        if len(body) >= 20:
            # Long single-line TXT novels also contribute middle and ending samples.
            paragraphs.extend((offset + start, body[start:start + 1400]) for start in range(0, len(body), 1400))
    if not paragraphs:
        paragraphs = [(0, text)]
    selected, used = [], set()
    n = min(12, len(paragraphs))
    per_passage = min(1400, maximum // max(1, n))
    for i in range(n):
        index = round(i * (len(paragraphs) - 1) / max(1, n - 1))
        if index in used:
            continue
        used.add(index)
        offset, quote = paragraphs[index]
        quote = quote[:min(per_passage, maximum - sum(len(p['text']) for p in selected))]
        if not quote:
            break
        selected.append({'id': 'passage_%s' % (i + 1), 'start_codepoint': offset, 'text': quote})
    return selected
