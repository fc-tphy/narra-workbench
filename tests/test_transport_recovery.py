from quality_fixtures import patch_response
"""Truncated HTTP responses preserve manuscripts and interrupted-call accounting."""
import copy
import http.client
import io
import json
import socket
import unittest
import urllib.error
from unittest.mock import Mock,patch
from novel_app.logic import AppError,dump,now
from novel_app.provider import Provider
import test_review_retry as fixture


class TransportRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ReviewRetryTests(methodName='runTest');self.h.setUp()
        self.provider,self.worker,self.store=self.h.provider,self.h.worker,self.h.store
    def tearDown(self):self.h.tearDown()
    def request(self,response=None,error=None):
        validator=Mock()
        with patch('urllib.request.build_opener') as opener:
            if error:opener.return_value.open.side_effect=error
            else:opener.return_value.open.return_value=response
            with self.assertRaises(AppError) as caught:self.provider._request('test system',{},'rewriting',validator)
        validator.assert_not_called();return caught.exception
    def test_actual_chunked_http_eof_is_reported_as_incomplete_result(self):
        connection=Mock();connection.makefile.return_value=io.BytesIO(b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n1\r\n \r\n')
        response=http.client.HTTPResponse(connection);response.begin()
        error=self.request(response=response)
        self.assertEqual(error.code,'UPSTREAM_RESULT_UNKNOWN');self.assertIn('接收',error.message)
        self.assertEqual(error.details['transport']['kind'],'incomplete_read')
        self.assertEqual(error.details['transport']['received_bytes'],1)
        self.assertEqual(error.details['transport']['task'],'rewriting')
        self.assertNotIn('partial',error.details['transport'])

    def test_protocol_and_socket_read_failures_are_not_internal_job_errors(self):
        errors=[http.client.RemoteDisconnected(),http.client.BadStatusLine('not HTTP'),ConnectionResetError(),BrokenPipeError(),OSError('socket failed'),socket.timeout()]
        for original in errors:
            with self.subTest(error=type(original).__name__):
                response=Mock();response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=None)
                response.read.side_effect=original
                error=self.request(response=response)
                self.assertEqual(error.code,'UPSTREAM_RESULT_UNKNOWN')

    def test_http_status_errors_keep_their_existing_classification(self):
        error=self.request(error=urllib.error.HTTPError('https://example.invalid',429,'rate limit',{},None))
        self.assertEqual(error.code,'UPSTREAM_ERROR');self.assertTrue(error.retryable)

    def test_partial_content_and_credentials_are_not_exposed_in_error_details(self):
        error=self.request(error=http.client.IncompleteRead(b'private-partial-content',123))
        serialized=dump(error.as_dict())
        self.assertNotIn('private-partial-content',serialized);self.assertNotIn('fake',serialized)
        self.assertEqual(error.details['transport']['expected_bytes'],123)

    def test_incomplete_review_does_not_trigger_content_review_retries(self):
        self.h.create()
        with self.h.responses([http.client.IncompleteRead(b' ')]):self.h.drain()
        job=self.h.job();self.assertEqual(job['status'],'result_unknown')
        self.assertEqual(job['error']['code'],'UPSTREAM_RESULT_UNKNOWN');self.assertIsNone(job['payload']['active_call'])
        self.assertEqual(len(self.h.requests),1);self.assertEqual(len(job['payload']['attempts']),3)
        self.assertIsNone(job['payload']['usage']['cost']);self.assertEqual(job['payload']['attempts'][-1]['status'],'unknown')
        self.assertEqual(job['payload']['attempts'][-1]['usage']['transport_error']['kind'],'incomplete_read')
        self.assertEqual(self.store.draft(self.h.pid,self.h.bid,job['payload']['draft_id'])['text'],fixture.TEXT)
        self.provider.rewrite.assert_not_called()

    def test_partial_second_rewrite_resumes_same_chapter_then_finishes_batch(self):
        self.provider.repair=Mock(wraps=Provider.repair.__get__(self.provider))
        must_fix=copy.deepcopy(fixture.GOOD);must_fix['passed']=False;must_fix['layers']['language']['passed']=False
        must_fix['issues']=[{'category':'language','severity':'must_fix','quote':'她把信折好','explanation':'核对动作的先后顺序。'}]
        first={'title':'山路','text':fixture.TEXT+'她向前挪了一步。','changes':[]}
        second={**first,'text':first['text']+'她推开院门。'}
        self.h.create(max_chapters=10,auto_plan=True)
        with self.h.responses([fixture.GOOD]*3+[must_fix,lambda data:patch_response(data,first['text']),must_fix,http.client.IncompleteRead(b' ')]):
            for _ in range(20):
                if not self.worker.tick():break
        run=self.h.run_data();job=run['jobs'][-1];before=self.store.draft(self.h.pid,self.h.bid,job['payload']['draft_id'])
        saved_chapters=copy.deepcopy(self.h.snap()['state']['chapters'])
        self.assertEqual(run['progress']['completed_new_chapters'],3);self.assertEqual(run['status'],'paused')
        self.assertEqual(job['status'],'result_unknown');self.assertEqual(job['payload']['quality_round'],1)
        self.assertEqual(before['text'],first['text']);self.assertTrue(before['model_review'])
        self.assertIsNone(job['payload']['active_call']);self.assertEqual(len(job['payload']['attempts']),6)
        self.assertEqual(len(job['payload']['quality_history']),3)
        self.assertEqual(self.provider.generate.call_count,4);self.assertEqual(self.provider.repair.call_count,2)
        with self.assertRaises(AppError) as caught:self.worker.control(self.h.pid,self.h.bid,self.h.rid,'resume')
        self.assertEqual(caught.exception.code,'UPSTREAM_RESULT_UNKNOWN')
        self.worker.reconcile_usage(self.h.pid,self.h.bid,job['id'],{'confirmed_cost':.01,'reason':'mock bill verified'})
        self.worker.control(self.h.pid,self.h.bid,self.h.rid,'resume',confirm_unknown=True)
        with self.h.responses([lambda data:patch_response(data,second['text'])]+[fixture.GOOD]*7):
            for _ in range(30):
                if not self.worker.tick():break
        run=self.h.run_data();self.assertEqual(run['status'],'completed',run['jobs'][-1]['error'])
        self.assertEqual(self.provider.generate.call_count,10);self.assertEqual(self.provider.repair.call_count,3)
        self.assertEqual(self.h.snap()['state']['chapters'][:3],saved_chapters)
        self.assertEqual(run['jobs'][3]['payload']['draft_id'],before['id'])
        self.assertEqual(run['progress']['completed_new_chapters'],10)
        self.assertEqual(self.provider.repair.call_args.args[2]['text'],first['text'])
        self.assertEqual(sum(a['status']=='unknown' for a in run['jobs'][3]['payload']['attempts']),1)

    def failed_checkpoint(self,recorded=False):
        self.h.create()
        with self.h.responses([fixture.BAD_ISSUE]*3):self.h.drain()
        job=self.h.job()
        with self.store.transaction() as db:
            payload=json.loads(db.execute('SELECT payload FROM jobs WHERE id=?',(job['id'],)).fetchone()['payload'])
            payload['active_call']={'stage':'rewriting','started_at':now()}
            if recorded:
                payload['attempts'].append({'id':'saved-late-result','created_at':now(),'status':'succeeded','usage':copy.deepcopy(fixture.USAGE)})
            db.execute("UPDATE jobs SET status='failed',phase='rewriting',error=?,payload=? WHERE id=?",(dump({'code':'INTERNAL_JOB_ERROR','message':'old unhandled network error'}),dump(payload),job['id']))
        return job,payload

    def test_recovery_migrates_old_failed_active_call_once_without_editing_draft(self):
        job,payload=self.failed_checkpoint();before=self.store.draft(self.h.pid,self.h.bid,payload['draft_id']);snap=self.h.snap()
        with self.store.connect() as db:stored_before=dict(db.execute('SELECT * FROM drafts WHERE id=?',(payload['draft_id'],)).fetchone())
        self.worker.recover();self.worker.recover()
        current=self.h.job();self.assertEqual(current['status'],'result_unknown')
        self.assertEqual(current['payload']['attempts'][:-1],payload['attempts'])
        self.assertEqual(len(current['payload']['attempts']),len(payload['attempts'])+1)
        self.assertIsNone(current['payload']['active_call']);self.assertIsNone(current['payload']['usage']['cost'])
        self.assertEqual(current['payload']['quality_history'] if 'quality_history' in current['payload'] else [],payload.get('quality_history',[]))
        after=self.store.draft(self.h.pid,self.h.bid,payload['draft_id'])
        self.assertEqual(after['paused_task']['error']['code'],'UPSTREAM_RESULT_UNKNOWN')
        before['paused_task']=after['paused_task']
        self.assertEqual(after,before)
        with self.store.connect() as db:self.assertEqual(dict(db.execute('SELECT * FROM drafts WHERE id=?',(payload['draft_id'],)).fetchone()),stored_before)
        self.assertEqual(self.h.snap()['state'],snap['state']);self.assertEqual(self.h.run_data()['status'],'paused')

    def test_recovery_does_not_count_an_already_recorded_call_twice(self):
        job,payload=self.failed_checkpoint(recorded=True)
        self.worker.recover();current=self.h.job()
        self.assertEqual(current['payload']['attempts'],payload['attempts'])
        self.assertEqual(current['status'],'paused');self.assertIsNone(current['payload']['active_call'])
        self.assertIsNotNone(current['payload']['usage']['cost'])

    def test_recovery_preserves_cancelled_run_and_unrelated_failure(self):
        job,payload=self.failed_checkpoint()
        with self.store.transaction() as db:db.execute("UPDATE runs SET status='cancelled' WHERE id=?",(self.h.rid,))
        self.worker.recover();self.assertEqual(self.h.run_data()['status'],'cancelled');self.assertEqual(self.h.job()['status'],'cancelled')
        with self.store.transaction() as db:
            db.execute("UPDATE jobs SET status='failed',error=?,payload=? WHERE id=?",(dump({'code':'INVALID_MODEL_OUTPUT'}),dump(payload),job['id']))
        before=self.h.job();self.worker.recover();self.assertEqual(self.h.job(),before)
