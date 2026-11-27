"""Public URL isolation, directory fidelity, and resumable serial downloads."""
import copy
import ipaddress
import json
import socket
import unittest
from unittest.mock import Mock, patch

import test_prose_policy as fixture
from novel_app.logic import AppError
from novel_app.samples import SampleService
from novel_app.online_books import search_books
from novel_app.web_fetch import fetch_page, public_addresses, public_url, is_public
from novel_app.web_novels import Page, chapter_links, chapter_text, inspect_book, download_web_book, validate_web_selection, web_search

BASE = 'https://serial.example/book/'
PROSE = '山间忽然落了一场雨。她收起纸伞，沿石阶走到门前，等着里头的人应声。' * 8


def html(body, url=BASE, encoding='utf-8'):
    return {'url': url, 'raw': ('<html><head><meta charset="'+encoding+'"></head><body>'+body+'</body></html>').encode(encoding),
            'content_type': 'text/html', 'disposition': ''}


def prose(number=1, extra='', url=None):
    return html('<nav>导航</nav><article><h1>第%s章</h1><div id="chaptercontent"><p>%s</p><script>广告</script><div class="ad">不应进入正文</div>%s</div><div class="comments">不应进入正文</div></article>' % (number, str(number)+PROSE, extra), url or BASE+str(number)+'.html')


def selection(count=2):
    return {'source': 'web', 'kind': 'chapters', 'url': BASE, 'title': '山门',
            'chapters': [{'title': '第%s章' % i, 'url': BASE+str(i)+'.html'} for i in range(1, count+1)]}


class WebNovelTests(unittest.TestCase):
    def test_private_and_credential_urls_are_rejected(self):
        urls = ['file:///etc/passwd', 'http://localhost/test', 'http://127.0.0.1/', 'http://[::1]/',
                'http://169.254.169.254/', 'https://user:pass@site.example/', 'https://site.example:8765/',
                'https://x.local/', 'https://x.internal/', 'https://site.example/\nsecret', 'http://224.0.0.1/']
        for url in urls:
            with self.subTest(url=url), self.assertRaises(AppError): public_url(url)
        self.assertEqual(public_url('https://serial.example/目录#章节'), 'https://serial.example/%E7%9B%AE%E5%BD%95')

    def test_dns_mixed_public_private_and_mapped_ip_rejected(self):
        rows = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 443))]
        with patch('novel_app.web_fetch.socket.getaddrinfo', return_value=rows), self.assertRaises(AppError): public_addresses('site.example',443)
        self.assertFalse(is_public(ipaddress.ip_address('::ffff:127.0.0.1')))

    def test_redirect_cannot_fetch_private_target(self):
        conn = Mock(); response = Mock(status=302)
        response.getheader.side_effect=lambda k:'http://127.0.0.1:8765/api/provider' if k=='Location' else None
        conn.getresponse.return_value=response
        with patch('novel_app.web_fetch.PublicConnection', return_value=conn) as factory, patch('novel_app.web_fetch.public_addresses',return_value=['93.184.216.34']), self.assertRaises(AppError):
            fetch_page(BASE)
        self.assertEqual(factory.call_count,1);conn.close.assert_called_once()

    def test_short_network_body_is_not_accepted(self):
        conn=Mock();response=Mock(status=200);response.read.return_value=b'partial'
        response.getheader.side_effect=lambda k:'1000' if k=='Content-Length' else None
        conn.getresponse.return_value=response
        with patch('novel_app.web_fetch.PublicConnection',return_value=conn),patch('novel_app.web_fetch.public_addresses',return_value=['93.184.216.34']),self.assertRaises(AppError) as error:fetch_page(BASE)
        self.assertEqual(error.exception.code,'BOOK_SOURCE_UNAVAILABLE')

    def test_catalog_preserves_order_deduplicates_and_ignores_navigation(self):
        page=Page('<nav><a href="bad">第一章广告</a></nav><div class="latest"><a href="3">第三章</a></div><dl><dd><a href="1">第一章</a><dd><a href="2">第二章</a><dd><a href="3">第三章</a><dd><a href="1#top">第一章</a></dl><div class="related"><a href="99">第九章推荐</a></div>')
        rows=chapter_links(page,BASE)
        self.assertEqual([r['url'] for r in rows],[BASE+'1',BASE+'2',BASE+'3'])

    def test_paginated_catalog_is_all_or_error_not_silently_partial(self):
        first=html('<h1>山门</h1><dl><dd><a href="1.html">第一章</a></dd></dl><a href="index2.html">下一页</a>')
        second=html('<dl><dd><a href="2.html">第二章</a></dd></dl>', BASE+'index2.html')
        with patch('novel_app.web_novels.fetch_page',side_effect=[first,second]),patch('novel_app.web_novels.time.sleep'):
            book=inspect_book(BASE)
        self.assertEqual(len(book['chapters']),2);self.assertEqual(book['catalog_pages'],2)
        with patch('novel_app.web_novels.fetch_page',return_value=first),self.assertRaises(AppError) as error:inspect_book(BASE,1)
        self.assertEqual(error.exception.code,'BOOK_CATALOG_INCOMPLETE')

    def test_directory_redirect_uses_final_host_for_import(self):
        page=html('<dl><dd><a href="1.html">第一章</a></dd></dl>','https://www.serial.example/book/')
        with patch('novel_app.web_novels.fetch_page',return_value=page):book=inspect_book(BASE)
        self.assertEqual(validate_web_selection(book)['chapters'][0]['url'],'https://www.serial.example/book/1.html')

    def test_gb18030_body_and_noise_removal(self):
        response=html('<div id="content"><p>'+PROSE+'</p><div class="ads">广告文字</div><script>广告代码</script><a href="2">下一章</a></div>',encoding='gb18030')
        text,_=chapter_text(response)
        self.assertIn('她收起纸伞',text);self.assertNotIn('广告',text);self.assertNotIn('下一章',text)

    def test_paywall_and_login_pages_are_not_prose(self):
        for response in (html('<div class="entry-content">请登录后阅读'+PROSE+'</div>'),html('<div id="content">订阅本章'+PROSE+'</div>'),html('<form>验证页面</form>')):
            with self.subTest(response=response['raw'][:50]),self.assertRaises(AppError):chapter_text(response)

    def test_direct_text_download_and_html_disguise(self):
        response={'url':BASE+'download?id=1','raw':PROSE.encode(),'content_type':'application/octet-stream','disposition':'attachment; filename="novel.txt"'}
        with patch('novel_app.web_novels.fetch_page',return_value=response):
            book=inspect_book(response['url']);name,raw,source=download_web_book(book,{},lambda:None)
        self.assertEqual(raw,PROSE.encode());self.assertTrue(name.endswith('.txt'))
        response.update(raw=b'<html>login</html>',content_type='text/html')
        with patch('novel_app.web_novels.fetch_page',return_value=response),self.assertRaises(AppError):inspect_book(response['url'])

    def test_chapter_manifest_rejects_cross_site_links(self):
        book=selection();book['chapters'][0]['url']='https://elsewhere.example/book/1'
        with self.assertRaises(AppError):validate_web_selection(book)

    def test_interrupted_download_resumes_without_fetching_saved_chapters(self):
        state={};saved=[]
        with patch('novel_app.web_novels.fetch_page',side_effect=[prose(1),AppError('BOOK_CHAPTER_INVALID','bad')]),patch('novel_app.web_novels.time.sleep'),self.assertRaises(AppError):
            download_web_book(selection(),state,lambda:saved.append(copy.deepcopy(state)))
        self.assertEqual(len(state['downloaded_chapters']),1)
        with patch('novel_app.web_novels.fetch_page',return_value=prose(2)) as fetch,patch('novel_app.web_novels.time.sleep'):
            _,raw,source=download_web_book(selection(),state,lambda:None)
        self.assertEqual(fetch.call_count,1);self.assertEqual(fetch.call_args.args[0],BASE+'2.html')
        self.assertEqual(source['downloaded_count'],2);self.assertEqual(state['download_progress']['stage'],'completed')
        self.assertTrue(raw.decode().index('第1章')<raw.decode().index('第2章'))

    def test_chapter_pagination_and_next_chapter_not_followed(self):
        first=prose(1, '<a href="1_2.html">下一页</a>')
        second=prose(2, '<a href="2.html">下一章</a>',BASE+'1_2.html')
        with patch('novel_app.web_novels.fetch_page',side_effect=[first,second]) as fetch,patch('novel_app.web_novels.time.sleep'):
            _,raw,_=download_web_book(selection(1),{},lambda:None)
        self.assertEqual(fetch.call_count,2);self.assertIn(('2'+PROSE).encode(),raw)

    def test_temporary_connection_errors_retry_same_chapter(self):
        with patch('novel_app.web_novels.fetch_page',side_effect=[AppError('BOOK_SOURCE_UNAVAILABLE','offline'),prose(1)]) as fetch,patch('novel_app.web_novels.time.sleep'):
            _,_,source=download_web_book(selection(1),{},lambda:None)
        self.assertEqual(fetch.call_count,2);self.assertEqual(source['downloaded_count'],1)

    def test_search_results_are_untrusted_candidates_not_download_manifests(self):
        response={'raw':b'<rss><channel><item><title>Novel</title><link>https://serial.example/book/</link></item><item><title>Local</title><link>http://127.0.0.1/</link></item></channel></rss>'}
        with patch('novel_app.web_novels.fetch_page',return_value=response):rows=web_search('Novel')
        self.assertEqual(len(rows),1);self.assertNotIn('chapters',rows[0])
        with self.assertRaises(AppError):validate_web_selection(rows[0])
        with patch('novel_app.web_novels.web_search',return_value=rows),patch('novel_app.online_books.wiki_search') as wiki:
            result=search_books('Novel','web')
        self.assertEqual(result['results'],rows);wiki.assert_not_called()


class WebNovelServiceTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ProsePolicyTests(methodName='runTest');self.h.setUp()
        self.store,self.provider=self.h.store,self.h.provider;self.pid,self.bid=self.h.pid,self.h.bid
        self.samples=SampleService(self.store,self.provider);self.samples._submit=Mock()
    def tearDown(self):self.h.tearDown()
    def row(self,id):
        with self.store.connect() as db:
            row=self.store.one(db,'SELECT * FROM style_samples WHERE id=?',(id,))
        return row,json.loads(row['payload'])

    def test_download_failure_cannot_trigger_learning_and_resume_keeps_first_chapter(self):
        result=self.samples.import_book(self.pid,self.bid,{'book':selection(),'analyze':False,'apply':False})
        id=result['id'];self.samples._analyze_full=Mock()
        with patch('novel_app.web_novels.fetch_page',side_effect=[prose(1),AppError('BOOK_CHAPTER_INVALID','missing')]),patch('novel_app.web_novels.time.sleep'):
            self.samples._process(self.pid,id,False)
        row,payload=self.row(id)
        self.assertEqual(row['status'],'failed');self.assertEqual(len(payload['downloaded_chapters']),1);self.samples._analyze_full.assert_not_called()
        self.samples.resume_download(self.pid,self.bid,id)
        with patch('novel_app.web_novels.fetch_page',return_value=prose(2)) as fetch,patch('novel_app.web_novels.time.sleep'):
            self.samples._process(self.pid,id,False)
        row,payload=self.row(id)
        self.assertEqual(fetch.call_count,1);self.assertEqual(row['status'],'uploaded');self.assertFalse(payload['download_pending']);self.assertNotIn('downloaded_chapters',payload)

    def test_pause_invalidates_late_download_and_restart_recovers_progress(self):
        id=self.samples.import_book(self.pid,self.bid,{'book':selection(),'analyze':False})['id']
        def fetched(url,**kwargs):
            if url.endswith('2.html'):self.samples.pause_download(self.pid,self.bid,id)
            return prose(1 if url.endswith('1.html') else 2)
        with patch('novel_app.web_novels.fetch_page',side_effect=fetched),patch('novel_app.web_novels.time.sleep'):
            self.samples._process(self.pid,id,False)
        row,payload=self.row(id)
        self.assertEqual(row['status'],'failed');self.assertEqual(len(payload['downloaded_chapters']),1)
        self.samples.resume_download(self.pid,self.bid,id);self.samples.recover()
        row,payload=self.row(id);self.assertTrue(payload['download_pending']);self.assertEqual(len(payload['downloaded_chapters']),1)
        visible=self.samples.list(self.pid,self.bid)[0]
        self.assertTrue(visible['download_pending']);self.assertNotIn('chapters',visible['online_source'])

    def test_analyze_after_pending_download_sets_download_status(self):
        id=self.samples.import_book(self.pid,self.bid,{'book':selection(1),'analyze':False})['id']
        self.samples.pause_download(self.pid,self.bid,id)
        self.provider.require_tasks=Mock();self.provider.route_snapshot=Mock(return_value={})
        self.samples.analyze(self.pid,self.bid,id,{'budget':1,'analysis_mode':'full'})
        row,_=self.row(id);self.assertEqual(row['status'],'processing')


if __name__ == '__main__':unittest.main()
