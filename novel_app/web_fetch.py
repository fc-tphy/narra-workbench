"""Public web downloads with checked redirects and connections pinned to public IPs."""
import http.client
import ipaddress
import re
import socket
import ssl
import urllib.parse
import zlib

from .logic import AppError, require

MAX_BYTES = 12 * 1024 * 1024


def public_url(url):
    require(isinstance(url, str) and 0 < len(url.strip()) <= 4096 and not re.search(r'[\x00-\x20\x7f\\]', url.strip()),
            'INVALID_BOOK_SOURCE', '请输入完整的网页或文本下载链接。')
    try:
        value = urllib.parse.urlsplit(url.strip())
        host = (value.hostname or '').encode('idna').decode('ascii').lower().rstrip('.')
        port = value.port
        require(value.scheme in ('https', 'http') and host and not value.username and not value.password
                and port in (None, 443 if value.scheme == 'https' else 80),
                'INVALID_BOOK_SOURCE', '请使用公开网站的 HTTP 或 HTTPS 链接。')
        require(host != 'localhost' and not host.endswith(('.localhost', '.local', '.internal')),
                'INVALID_BOOK_SOURCE', '请使用公开网站的链接。')
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None:
            require(is_public(address), 'INVALID_BOOK_SOURCE', '请使用公开网站的链接。')
        netloc = '[' + host + ']' if ':' in host else host
        return urllib.parse.urlunsplit((value.scheme, netloc, urllib.parse.quote(value.path or '/', safe="/%:@!$&'()*+,;=-._~"),
                                       urllib.parse.quote(value.query, safe="/%?:@!$&'()*+,;=-._~"), ''))
    except (ValueError, UnicodeError) as error:
        raise AppError('INVALID_BOOK_SOURCE', '链接格式无效，请复制完整地址。') from error


def is_public(address):
    mapped = getattr(address, 'ipv4_mapped', None)
    if mapped is not None:
        return is_public(mapped)
    return address.is_global and not any((address.is_multicast, address.is_reserved, address.is_unspecified,
                                          address.is_loopback, address.is_link_local))


def public_addresses(host, port):
    rows = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses = list(dict.fromkeys(r[4][0] for r in rows))
    require(addresses and all(is_public(ipaddress.ip_address(a)) for a in addresses),
            'INVALID_BOOK_SOURCE', '该链接没有指向公开网站。')
    return addresses


class PublicConnection(http.client.HTTPConnection):
    def connect(self):
        last = None
        for address in self.addresses:
            try:
                self.sock = socket.create_connection((address, self.port), self.timeout)
                if self.tls:
                    self.sock = ssl.create_default_context().wrap_socket(self.sock, server_hostname=self.host)
                return
            except OSError as error:
                last = error
                if self.sock:
                    self.sock.close()
                    self.sock = None
        raise last or OSError('No address')


def fetch_page(url, timeout=25, max_bytes=MAX_BYTES):
    """Never send app credentials, cookies, proxy credentials or client-supplied headers."""
    visited = set()
    try:
        for _ in range(8):
            url = public_url(url)
            require(url not in visited, 'BOOK_REDIRECT_LOOP', '网站重定向循环，请使用最终目录链接。')
            visited.add(url)
            value = urllib.parse.urlsplit(url)
            port = 443 if value.scheme == 'https' else 80
            connection = PublicConnection(value.hostname, port, timeout=timeout)
            connection.addresses = public_addresses(value.hostname, port)
            connection.tls = value.scheme == 'https'
            try:
                path = urllib.parse.urlunsplit(('', '', value.path, value.query, ''))
                connection.request('GET', path, headers={'User-Agent': 'Narra/0.8.1 (personal reading)',
                                   'Accept': 'text/html,text/plain,application/epub+zip,*/*;q=0.5', 'Accept-Encoding': 'identity'})
                response = connection.getresponse()
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader('Location')
                    require(location, 'BOOK_SOURCE_UNAVAILABLE', '网站返回了无效跳转。')
                    url = urllib.parse.urljoin(url, location)
                    continue
                require(response.status not in (401, 402, 403), 'BOOK_ACCESS_REQUIRED', '网站要求登录、订阅或访问验证，请选择可直接阅读的来源。', 422)
                require(response.status == 200, 'BOOK_SOURCE_UNAVAILABLE', '网站返回 HTTP %s，请稍后重试或更换链接。' % response.status, 502)
                raw = response.read(max_bytes + 1)
                require(len(raw) <= max_bytes, 'UPLOAD_SIZE', '下载文件超过 12 MB，请按章节范围分批导入。', 413)
                length = response.getheader('Content-Length')
                require(not length or not length.isdigit() or len(raw) == int(length),
                        'BOOK_SOURCE_UNAVAILABLE', '网站传输中断，已保留下载进度，请继续下载。', 502)
                encoding = (response.getheader('Content-Encoding') or '').lower()
                if encoding in ('gzip', 'deflate'):
                    decoder = zlib.decompressobj(31 if encoding == 'gzip' else 15)
                    raw = decoder.decompress(raw, max_bytes + 1)
                    require(len(raw) <= max_bytes and not decoder.unconsumed_tail, 'UPLOAD_SIZE', '解压后的下载文件过大，请分批导入。', 413)
                    require(decoder.eof, 'BOOK_SOURCE_UNAVAILABLE', '网站传输中断，已保留下载进度，请继续下载。', 502)
                return {'url': url, 'raw': raw, 'content_type': response.getheader('Content-Type') or '',
                        'disposition': response.getheader('Content-Disposition') or ''}
            finally:
                connection.close()
        raise AppError('BOOK_REDIRECT_LOOP', '网站跳转次数过多，请使用最终目录链接。')
    except (OSError, http.client.HTTPException, zlib.error) as error:
        raise AppError('BOOK_SOURCE_UNAVAILABLE', '网页连接中断或响应超时，已下载的章节保留，可继续下载。', 502) from error
