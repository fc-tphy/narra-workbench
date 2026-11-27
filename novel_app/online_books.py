"""Title lookup, public book catalogs and checked web-novel imports."""
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .logic import AppError, require

HOSTS = {'zh.wikisource.org', 'en.wikisource.org', 'ws-export.wmcloud.org', 'gutendex.com', 'www.gutenberg.org', 'gutenberg.org'}
MAX_BYTES = 12 * 1024 * 1024


def safe_url(url):
    value = urllib.parse.urlsplit(url)
    require(value.scheme == 'https' and value.hostname in HOSTS and not value.username and not value.password
            and value.port in (None, 443), 'INVALID_BOOK_SOURCE', '请选择书目检索提供的公开来源。')
    return url


class SourceRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Gutenberg's ebook aliases currently send an HTTP Location even for an
        # HTTPS request. Keep the same approved host/path and upgrade to HTTPS.
        target = urllib.parse.urlsplit(newurl)
        if target.scheme == 'http' and target.hostname in ('www.gutenberg.org', 'gutenberg.org') and target.port in (None, 80) and not target.username and not target.password:
            newurl = urllib.parse.urlunsplit(target._replace(scheme='https', netloc=target.hostname))
        return super().redirect_request(req, fp, code, msg, headers, safe_url(newurl))


def fetch(url, json_data=False, timeout=90):
    safe_url(url)
    try:
        request = urllib.request.Request(url, headers={'User-Agent': 'Narra/0.8 (local reading and style study)', 'Accept': 'application/json' if json_data else '*/*'})
        with urllib.request.build_opener(SourceRedirect()).open(request, timeout=timeout) as response:
            raw = response.read(MAX_BYTES + 1)
        require(len(raw) <= MAX_BYTES, 'UPLOAD_SIZE', '该书文件超过 12 MB，请下载文本版后上传。', 413)
        return json.loads(raw.decode('utf-8')) if json_data else raw
    except (OSError, ValueError, urllib.error.URLError) as error:
        raise AppError('BOOK_SOURCE_UNAVAILABLE', '书目来源暂时无法连接，请稍后重试。', 502) from error


def wiki_search(title, language='zh'):
    url = f'https://{language}.wikisource.org/w/api.php?' + urllib.parse.urlencode({'action': 'query', 'format': 'json', 'list': 'search', 'srsearch': title, 'srnamespace': 0, 'srlimit': 12})
    data = fetch(url, True, timeout=20)
    results, seen = [], set()
    for row in data.get('query', {}).get('search', []):
        # Prefer the book's root page, so a matching chapter imports the entire edition.
        name = row['title'].split('/')[0]
        if name in seen: continue
        seen.add(name)
        results.append({'source': 'wikisource', 'language': language, 'title': name, 'author': '',
                        'url': f'https://{language}.wikisource.org/wiki/' + urllib.parse.quote(name),
                        'source_label': '维基文库', 'format': 'epub', 'availability': '按书目目录导出全文'})
    return results


def gutenberg_search(title):
    data = fetch('https://gutendex.com/books/?' + urllib.parse.urlencode({'search': title, 'copyright': 'false'}), True, timeout=20)
    return [{'source': 'gutenberg', 'book_id': r['id'], 'title': r['title'], 'author': '、'.join(a['name'] for a in r.get('authors', [])),
             'language': ', '.join(r.get('languages', [])), 'url': 'https://www.gutenberg.org/ebooks/' + str(r['id']),
             'source_label': 'Project Gutenberg', 'format': 'txt', 'availability': '公共版权全文'}
            for r in data.get('results', []) if r.get('copyright') is False and any(k.startswith('text/plain') for k in r.get('formats', {}))][:12]


def search_books(title, scope='catalog'):
    require(isinstance(title, str) and 0 < len(title.strip()) <= 160, 'INVALID_BOOK_TITLE', '请输入要查找的书名。')
    results, errors = [], []
    require(scope in ('catalog', 'web', 'all'), 'INVALID_INPUT', '请选择网文、公开书库或全部来源。')
    from .web_novels import web_search
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = []
        if scope in ('web', 'all'):
            futures.append(('网文网页', pool.submit(web_search, title.strip())))
        if scope in ('catalog', 'all'):
            futures.extend([('维基文库', pool.submit(wiki_search, title.strip())), ('Project Gutenberg', pool.submit(gutenberg_search, title.strip()))])
        for label, future in futures:
            try: results.extend(future.result())
            except AppError as error: errors.append(label + '：' + error.message)
    return {'results': results, 'warnings': errors}


def validate_selection(data):
    require(isinstance(data, dict), 'INVALID_BOOK_SOURCE', '请选择书目检索结果。')
    source = data.get('source')
    if source == 'web':
        from .web_novels import validate_web_selection
        return validate_web_selection(data)
    if source == 'gutenberg':
        require(isinstance(data.get('book_id'), int) and not isinstance(data['book_id'], bool) and data['book_id'] > 0, 'INVALID_BOOK_SOURCE', '书目编号无效。')
        return {'source': source, 'book_id': data['book_id']}
    require(source == 'wikisource' and data.get('language') in ('zh', 'en'), 'INVALID_BOOK_SOURCE', '请选择书目检索结果。')
    title = data.get('title')
    require(isinstance(title, str) and 0 < len(title) <= 200 and ':' not in title and not any(ord(c) < 32 for c in title), 'INVALID_BOOK_SOURCE', '请选择作品正文的书目名称。')
    return {'source': source, 'language': data['language'], 'title': title}


def download_book(selection):
    source = validate_selection(selection)
    if source['source'] == 'gutenberg':
        book = fetch('https://gutendex.com/books/' + str(source['book_id']) + '/', True)
        require(book.get('copyright') is False, 'BOOK_UNAVAILABLE', '这份书目没有可导入的公共全文。')
        formats = book.get('formats', {})
        url = formats.get('text/plain; charset=utf-8') or next((v for k, v in formats.items() if k.startswith('text/plain')), None)
        require(url, 'BOOK_UNAVAILABLE', '这份书目暂时没有文本版。')
        raw = fetch(url)
        title = book['title']
        source.update(title=title, author='、'.join(a['name'] for a in book.get('authors', [])), url='https://www.gutenberg.org/ebooks/' + str(book['id']))
        ext = '.txt'
    else:
        title = source['title']
        url = 'https://ws-export.wmcloud.org/?' + urllib.parse.urlencode({'lang': source['language'], 'format': 'epub-3', 'page': title})
        raw = fetch(url)
        require(raw.startswith(b'PK'), 'BOOK_UNAVAILABLE', '文库未能导出这部作品的电子书，请选择另一个书目版本。')
        source['url'] = f'https://{source["language"]}.wikisource.org/wiki/' + urllib.parse.quote(title)
        ext = '.epub'
    require(raw, 'BOOK_UNAVAILABLE', '来源返回了空文件。')
    filename = re.sub(r'[\\/:*?"<>|]', '_', title)[:150] + ext
    return filename, raw, source
