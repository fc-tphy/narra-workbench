"""Discover standard web serial catalogs and download the selected chapter range."""
import hashlib
import re
import time
import urllib.parse
from html.parser import HTMLParser
from xml.etree import ElementTree as ET

from .documents import decode_text
from .logic import AppError, require
from .web_fetch import fetch_page, public_url, MAX_BYTES

CHAPTER = re.compile(r'^(?:第[\d零〇一二三四五六七八九十百千万两壹贰叁肆伍陆柒捌玖拾佰仟]+[章节回節]|chapter\s+\d+|(?:\d+|[a-z])[.\-]\w+|\d+[、.：:\s]|序章|楔子|引子|前言|后记|後記|尾声|尾聲|番外|interlude|epilogue|prologue)', re.I)
SKIP = {'script', 'style', 'noscript', 'iframe', 'nav', 'footer', 'form', 'button', 'svg'}
VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}
NOISE = re.compile(r'(^|[\s_-])(ads?|advert\w*|comment\w*|sidebar|related|recommend\w*|share\w*|social|navigation|menu|toolbar|copyright|post-meta)([\s_-]|$)', re.I)
CONTENT = re.compile(r'(^|[\s_-])(content|chaptercontent|chapter-body|chapter-content|read-content|readcontent|reading-content|entry-content|article-body|article-content|txt|txtnovel|bookcontent|novelcontent)([\s_-]|$)', re.I)
NAV_TEXT = re.compile(r'^(?:上一[页頁章节節]|下一[页頁章节節]|返回.*|.*目录|.*目錄|首页|尾页|末页|加入书架|收藏|登录|注册|previous.*|next.*|table of contents|share.*|like this.*)$', re.I)


class Node:
    def __init__(self, tag, attrs=None, parent=None):
        self.tag, self.attrs, self.parent, self.children = tag, dict(attrs or []), parent, []

    def nodes(self):
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.nodes()

    def text(self, clean=False):
        marker = self.attrs.get('id', '') + ' ' + self.attrs.get('class', '')
        if self.tag in SKIP or (clean and (NOISE.search(marker) or 'hidden' in self.attrs or 'display:none' in self.attrs.get('style', '').replace(' ', ''))):
            return ''
        value = ''.join(c.text(clean) if isinstance(c, Node) else c for c in self.children)
        if clean and self.tag == 'a' and NAV_TEXT.match(value.strip()):
            return ''
        return ('\n' + value + '\n') if self.tag in ('p', 'br', 'div', 'li', 'h1', 'h2', 'h3', 'section', 'article', 'tr', 'dd') else value


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.root = Node('root'); self.current = self.root
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        # Common catalogs omit </dd>, </li> and </p>.
        if tag in ('dd', 'dt', 'li', 'p') and self.current.tag in (tag, 'dd' if tag == 'dt' else tag):
            self.current = self.current.parent
        node = Node(tag, attrs, self.current); self.current.children.append(node)
        if tag not in VOID:
            self.current = node

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        node = self.current
        while node.parent:
            if node.tag == tag:
                self.current = node.parent
                return
            node = node.parent

    def handle_data(self, text):
        self.current.children.append(text)

    def title(self):
        nodes = list(self.root.nodes())
        for node in nodes:
            if node.tag == 'meta' and node.attrs.get('property') in ('og:novel:book_name', 'og:book:book_name'):
                return node.attrs.get('content', '')[:200]
        return next((n.text().strip()[:200] for tag in ('h1', 'title') for n in nodes if n.tag == tag and n.text().strip()), '网络小说')


def decode_page(response):
    raw = response['raw']
    prefix = raw[:3000].decode('ascii', errors='ignore')
    match = re.search(r'charset\s*=\s*["\x27]?([\w-]+)', response.get('content_type', '') + ' ' + prefix, re.I)
    if match:
        try:
            return raw.decode(match.group(1))
        except (UnicodeError, LookupError):
            pass
    return decode_text(raw)[0]


def link_url(node, base, same_host=True):
    href = node.attrs.get('href', '')
    if not href or href.startswith(('#', 'javascript:', 'mailto:')):
        return None
    try:
        if href.startswith(urllib.parse.urlsplit(base).hostname + '/'):
            href = urllib.parse.urlsplit(base).scheme + '://' + href
        url = public_url(urllib.parse.urljoin(base, href))
        if same_host and urllib.parse.urlsplit(url).hostname != urllib.parse.urlsplit(base).hostname:
            return None
        return url if url != base else None
    except AppError:
        return None


def chapter_links(page, base):
    candidates = []
    for group in page.root.nodes():
        if group.tag not in ('dl', 'ul', 'ol', 'div', 'section', 'article', 'main', 'body'):
            continue
        marker = group.attrs.get('id', '') + ' ' + group.attrs.get('class', '')
        if NOISE.search(marker):
            continue
        catalog = bool(re.search(r'catalog|chapter.?list|volume.?list|book.?list|listmain|(^|\s)list(\s|$)|mulu|directory', marker, re.I)) or group.tag == 'dl'
        rows, seen = [], set()
        for n in group.nodes():
            if n.tag != 'a': continue
            ancestor = n.parent
            ignored = False
            while ancestor:
                if ancestor.tag in SKIP or (ancestor.tag not in ('body','html','root') and NOISE.search(ancestor.attrs.get('id', '') + ' ' + ancestor.attrs.get('class', ''))):
                    ignored = True; break
                ancestor = ancestor.parent
            if ignored: continue
            title = re.sub(r'\s+', ' ', n.text()).strip()
            if not title or NAV_TEXT.match(title) or not (catalog or CHAPTER.match(title)): continue
            url = link_url(n, base)
            if not url or url in seen: continue
            if re.search(r'\.(?:jpg|png|css|js|zip|pdf|epub|txt)(?:\?|$)', url, re.I): continue
            seen.add(url); rows.append({'title': title[:200], 'url': url})
        if rows:
            # Prefer the full directory over a latest-chapters widget; tied nested
            # groups favor the more specific container, retaining its source order.
            candidates.append((len(rows) * (2 if catalog else 1), len(list(group.nodes())), rows))
    return max(candidates, key=lambda x: (x[0], -x[1]))[2] if candidates else []


def next_page(page, base):
    for node in page.root.nodes():
        if node.tag == 'a' and re.fullmatch(r'\s*(?:下一[页頁]|下[页頁]|next(?:\s+page)?|[>»›]+)\s*', node.text(), re.I):
            url = link_url(node, base)
            if url: return url
    return None


def file_format(response):
    mime = response.get('content_type', '').lower()
    path = urllib.parse.urlsplit(response['url']).path.lower()
    disposition = urllib.parse.unquote(response.get('disposition', '')).lower()
    filename = re.search(r'filename\*?\s*=\s*(?:utf-8\x27\x27)?["\x27]?([^"\x27;]+)', disposition)
    if filename: path = filename.group(1).strip()
    if 'epub' in mime or path.endswith('.epub'):
        require(response['raw'].startswith(b'PK'), 'BOOK_ACCESS_REQUIRED', '这个下载链接返回了网页，请使用电子书文件的直接链接。')
        return 'epub'
    if 'text/plain' in mime or path.endswith(('.txt', '.text', '.md')):
        require('text/html' not in mime and not re.match(br'\s*(?:<!doctype\s+html|<html)', response['raw'].lstrip(b'\xef\xbb\xbf'), re.I), 'BOOK_ACCESS_REQUIRED', '下载链接返回了网页，请使用文本文件的直接链接。')
        return 'txt'
    return None


def inspect_book(url, catalog_pages=20):
    require(isinstance(catalog_pages, int) and not isinstance(catalog_pages, bool) and catalog_pages > 0,
            'INVALID_INPUT', '目录读取页数应为正整数。')
    response = fetch_page(public_url(url)); base = response['url']; origin = base; fmt = file_format(response)
    if fmt:
        title = urllib.parse.unquote(urllib.parse.urlsplit(base).path.rsplit('/', 1)[-1]) or '网络小说.' + fmt
        return {'source': 'web', 'kind': 'file', 'url': base, 'title': title[:200], 'format': fmt,
                'source_label': urllib.parse.urlsplit(base).hostname, 'bytes': len(response['raw'])}
    page = Page(decode_page(response)); title = page.title()
    rows, seen, visited = [], set(), set()
    while True:
        visited.add(base)
        for row in chapter_links(page, base):
            if row['url'] not in seen:
                rows.append(row); seen.add(row['url'])
        following = next_page(page, base)
        if not following or following in visited:
            break
        require(len(visited) < catalog_pages, 'BOOK_CATALOG_INCOMPLETE', '目录还有下一页，请增加目录读取页数后重新识别。')
        time.sleep(.3)
        response = fetch_page(following); base = response['url']; page = Page(decode_page(response))
        require(urllib.parse.urlsplit(base).hostname == urllib.parse.urlsplit(origin).hostname, 'INVALID_BOOK_SOURCE', '目录跳转到了其他网站，请粘贴最终目录链接。')
    require(rows, 'BOOK_CATALOG_NOT_FOUND', '未识别出章节目录。请粘贴小说目录页或 TXT／EPUB 文件链接；动态加载的页面可先下载文件再上传。')
    return {'source': 'web', 'kind': 'chapters', 'url': origin, 'title': title, 'format': 'txt',
            'source_label': urllib.parse.urlsplit(origin).hostname, 'chapters': rows, 'catalog_pages': len(visited)}


def validate_web_selection(data):
    url = public_url(data.get('url'))
    title = data.get('title') or '网络小说'
    require(isinstance(title, str) and len(title) <= 200, 'INVALID_BOOK_SOURCE', '请填写有效书名。')
    source = {'source': 'web', 'url': url, 'title': title, 'kind': data.get('kind'), 'source_label': urllib.parse.urlsplit(url).hostname}
    if source['kind'] == 'file':
        require(data.get('format') in ('txt', 'epub'), 'INVALID_BOOK_SOURCE', '请选择 TXT 或 EPUB 文件。')
        source['format'] = data['format']
    else:
        rows = data.get('chapters')
        require(source['kind'] == 'chapters' and isinstance(rows, list) and rows, 'INVALID_BOOK_SOURCE', '请先识别目录并选择章节范围。')
        clean, seen = [], set()
        for row in rows:
            require(isinstance(row, dict) and isinstance(row.get('title'), str) and 0 < len(row['title']) <= 200, 'INVALID_BOOK_SOURCE', '章节目录格式无效。')
            chapter_url = public_url(row.get('url'))
            require(urllib.parse.urlsplit(chapter_url).hostname == urllib.parse.urlsplit(url).hostname, 'INVALID_BOOK_SOURCE', '章节必须来自所选目录的网站。')
            if chapter_url not in seen:
                clean.append({'title': row['title'], 'url': chapter_url}); seen.add(chapter_url)
        source.update(chapters=clean, format='txt')
    return source


def chapter_text(response):
    require(not file_format(response), 'BOOK_CHAPTER_INVALID', '章节地址未返回正文网页。')
    page = Page(decode_page(response)); candidates = []
    for n in page.root.nodes():
        marker = n.attrs.get('id', '') + ' ' + n.attrs.get('class', '')
        if n.tag not in ('div', 'article', 'main', 'section') or NOISE.search(marker): continue
        text = n.text(clean=True).strip()
        if CONTENT.search(marker) or n.tag in ('article', 'main'):
            # Exclude navigation-heavy containers; prefer explicit prose blocks.
            links = sum(len(a.text()) for a in n.nodes() if a.tag == 'a')
            if links < len(text) * .4:
                candidates.append((bool(CONTENT.search(marker)), len(text), text))
    require(candidates, 'BOOK_CHAPTER_INVALID', '未能识别本章正文，可能需要登录、验证或浏览器动态加载。已下载章节保留。')
    text = max(candidates)[2]
    text = re.sub(r'[ \t\u00a0]+', ' ', text)
    text = '\n\n'.join(line.strip() for line in text.splitlines() if line.strip())
    require(not re.search(r'订阅本章|訂閱本章|购买本章|購買本章|付费阅读|付費閱讀|登录后(?:阅读|查看)|登入後|subscribe to (?:read|unlock)|unlock this chapter|verify you are human|checking your browser|人机验证|安全验证', text, re.I),
            'BOOK_ACCESS_REQUIRED', '本章需要订阅、登录或访问验证，已停止下载并保留之前章节。')
    require(len(text) >= 80, 'BOOK_CHAPTER_INVALID', '本章提取文字太少，尚未当作完整章节保存，请检查来源。')
    return text, page


def download_web_book(selection, state, checkpoint):
    source = validate_web_selection(selection)
    def read(url, timeout=25):
        for attempt in range(3):
            checkpoint()
            try:
                return fetch_page(url, timeout=timeout)
            except AppError as error:
                if error.code != 'BOOK_SOURCE_UNAVAILABLE' or attempt == 2: raise
                time.sleep(1)
    if source['kind'] == 'file':
        response = read(source['url'], timeout=60)
        fmt = file_format(response)
        require(fmt == source['format'], 'BOOK_CHAPTER_INVALID', '下载结果与预览文件格式不同，请重新识别链接。')
        source['url'] = response['url']; raw = response['raw']
    else:
        rows = source['chapters']; saved = state.setdefault('downloaded_chapters', [])
        require(len(saved) <= len(rows) and all(r['url'] == rows[i]['url'] for i, r in enumerate(saved)), 'BOOK_DOWNLOAD_CHANGED', '目录范围与已保存的下载进度不一致，请重新导入。')
        known_urls = {r['url'] for r in rows}
        for row in rows[len(saved):]:
            state['download_progress'] = {'completed': len(saved), 'total': len(rows), 'current': row['title'], 'stage': 'downloading'}
            checkpoint()  # Also checks project deletion/cancellation before any request.
            parts, visited, url = [], set(), row['url']
            while url:
                require(url not in visited and len(visited) < 100, 'BOOK_CHAPTER_INVALID', '章节分页出现循环或异常，请检查目录。')
                visited.add(url); response = read(url)
                require(urllib.parse.urlsplit(response['url']).hostname == urllib.parse.urlsplit(source['url']).hostname,
                        'INVALID_BOOK_SOURCE', '章节跳转到了其他网站，请使用最终来源的目录。')
                text, page = chapter_text(response)
                parts.append(text)
                following = next_page(page, response['url'])
                # A "next chapter" link is never followed: the saved manifest controls order.
                url = following if following and following not in known_urls else None
                if url:
                    checkpoint(); time.sleep(.3)
            content = '\n\n'.join(parts)
            digest = hashlib.sha256(content.encode()).hexdigest()
            require(not any(s.get('hash') == digest for s in saved), 'BOOK_CHAPTER_INVALID', '网站返回了与已下载章节相同的内容，请检查是否为验证页；原进度已保留。')
            require(sum(len(s['text'].encode('utf-8')) for s in saved) + len(content.encode('utf-8')) <= MAX_BYTES,
                    'UPLOAD_SIZE', '所选章节超过 12 MB，请缩小章节范围分批导入。', 413)
            saved.append({**row, 'text': content, 'hash': digest})
            state['download_progress'].update(completed=len(saved), current=row['title'])
            checkpoint()
            if len(saved) < len(rows): time.sleep(.5)
        raw = '\n\n'.join(s['title'] + '\n\n' + s['text'] for s in saved).encode('utf-8')
        source.update(downloaded_count=len(saved), total_chapters=len(rows), format='txt')
        state['download_progress'].update(stage='completed')
    require(0 < len(raw) <= MAX_BYTES, 'UPLOAD_SIZE', '下载内容为空或超过 12 MB，请调整章节范围。')
    name = re.sub(r'[\\/:*?"<>|]', '_', source['title'])[:150]
    if not name.lower().endswith('.' + source['format']): name += '.' + source['format']
    return name, raw, source


def web_search(title):
    """Search result pages are candidates only; catalog inspection precedes import."""
    query = '"' + title + '" ' + ('小说 目录' if re.search(r'[\u4e00-\u9fff]', title) else 'novel table of contents')
    url = 'https://www.bing.com/search?' + urllib.parse.urlencode({'q': query, 'format': 'rss'})
    response = fetch_page(url, timeout=20)
    try:
        root = ET.fromstring(response['raw'])
    except ET.ParseError as error:
        raise AppError('BOOK_SOURCE_UNAVAILABLE', '网文搜索暂时不可用，可以直接粘贴目录链接。', 502) from error
    rows, seen = [], set()
    terms = re.findall(r'[\u4e00-\u9fff]+|[a-z0-9]+',title.lower())
    for item in root.findall('.//item'):
        try:
            link = public_url(item.findtext('link', ''))
        except AppError:
            continue
        if link in seen: continue
        description = (item.findtext('title','') + ' ' + item.findtext('description','')).lower()
        if not all(term in description for term in terms): continue
        seen.add(link)
        rows.append({'source': 'web', 'url': link, 'title': item.findtext('title', title)[:200],
                     'author': '', 'language': '', 'source_label': urllib.parse.urlsplit(link).hostname,
                     'availability': '检查目录后选择下载范围'})
    if not rows:
        try:
            response = fetch_page('https://html.duckduckgo.com/html/?' + urllib.parse.urlencode({'q':query}),timeout=20)
        except AppError as error:
            raise AppError('BOOK_SOURCE_UNAVAILABLE', '搜索服务暂时无法连接，请直接粘贴已找到的目录或文本链接。', 502) from error
        page = Page(decode_page(response))
        for node in page.root.nodes():
            if node.tag != 'a' or 'result__a' not in node.attrs.get('class',''):continue
            link = link_url(node,response['url'],same_host=False)
            if not link:continue
            wrapped = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query).get('uddg')
            try: link = public_url(wrapped[0] if wrapped else link)
            except AppError:continue
            if link in seen:continue
            seen.add(link)
            rows.append({'source':'web','url':link,'title':node.text().strip()[:200],
                         'author':'','language':'','source_label':urllib.parse.urlsplit(link).hostname,'availability':'检查目录后选择下载范围'})
    rows.sort(key=lambda row:bool(re.search(r'目录|章节|全文|chapter|contents|fiction|novel|serial',row['title'],re.I)),reverse=True)
    return rows[:15]
