"""A correction operates on chosen findings and reuses its candidate until adoption."""
import copy
import json
import unittest
from unittest.mock import Mock

import test_prose_policy as fixture
from novel_app.logic import AppError, uid
from novel_app.provider import REVIEW_VERSION
from novel_app.repairs import apply_repair_edits, repair_targets, validate_repair_checks

USAGE={'engine':'api','input_tokens':100,'output_tokens':50,'cost':.001}
BEFORE='林舟心中涌起难以言喻的情绪。'
AFTER='林舟攥住信纸，指节压得发白。'
TEXT=BEFORE+'\n\n'+'他把灯推近一些，摊开账本，逐行核对商队留下的数目。院外传来脚步声，他合上账本，把信藏进袖中。'*3
BAD={**fixture.GOOD,'passed':False,'summary':'开头的情绪描写空泛。','issues':[{'category':'language','severity':'must_fix','quote':BEFORE,'explanation':'把空泛的情绪总结改成具体动作。'}]}


class IssueRepairTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ProsePolicyTests(methodName='runTest');self.h.setUp()
        self.store=self.h.store;self.pid=self.h.pid;self.bid=self.h.bid;self.worker=self.h.worker;self.provider=self.h.provider
        with self.store.transaction() as db:
            branch,state=self.store.read_state(db,self.pid,self.bid);state['contract']['quality_policy']['max_rewrites']=0
            self.store._commit(db,self.pid,self.bid,state,'fixture',branch['head'])
        d=self.store.create_draft(self.pid,self.bid,{'title':'第一章 信纸','text':TEXT,'target_chars':100})
        self.d=self.store.save_model_review(self.pid,self.bid,d['id'],copy.deepcopy(BAD),d['version'],d['base_commit'],'test',REVIEW_VERSION)
        self.ids=[i['issue_id'] for i in self.d['review']['issues'] if i['category']=='language']
        self.provider.rewrite=Mock();self.provider.generate=Mock()
        def repair(context,draw,chapter,feedback,minimum):
            target=feedback['repair_targets'][0];quote=target.get('current_quote') or target['source_spans'][0]['quote']
            return apply_repair_edits(chapter,feedback['repair_targets'],{'edits':[{'issue_ids':[target['issue_id']],'before':quote,'after':AFTER,'explanation':'用动作呈现情绪'}]}),USAGE
        def review(context,chapter,minimum,**kwargs):
            return {**copy.deepcopy(fixture.GOOD),'repair_checks':[{'issue_id':i['issue_id'],'resolved':True,'explanation':'已改为手部动作','quote':AFTER} for i in context['repair_targets']]},USAGE
        self.provider.repair=Mock(side_effect=repair);self.provider.review=Mock(side_effect=review)
    def tearDown(self):self.h.tearDown()
    def source(self):return self.store.draft(self.pid,self.bid,self.d['id'])
    def start(self,**extra):
        d=self.source();body={'idempotency_key':uid('run'),'expected_head':d['base_commit'],'engine':'api','operation':'rewrite','rewrite_mode':'issues','draft_id':d['id'],'draft_version':d['version'],'issue_ids':self.ids,'budget':10,**extra}
        rid=self.worker.create_run(self.pid,self.bid,body)['run_id'];self.worker.tick()
        return next(r for r in self.worker.list_runs(self.pid,self.bid) if r['id']==rid)['jobs'][0]

    def test_selected_issue_is_patched_verified_and_source_remains_exact(self):
        before=self.source();job=self.start();self.assertEqual(job['status'],'awaiting_accept')
        p=self.store.rewrite_proposal(self.pid,self.bid,job['payload']['proposal_id'])['proposal']
        self.assertEqual(p['text'],TEXT.replace(BEFORE,AFTER));current=self.source();current['rewrite_proposals']=[];self.assertEqual(current,before)
        self.assertTrue(p['model_review']['repair_checks'][0]['resolved']);self.assertEqual(len(p['repair_history']),1)
        self.provider.rewrite.assert_not_called();self.provider.generate.assert_not_called()
        self.assertEqual(self.provider.repair.call_args[0][3]['repair_targets'][0]['issue_id'],self.ids[0])

    def test_unresolved_problem_has_explicit_status_and_reuses_the_same_candidate(self):
        self.provider.review.side_effect=lambda context,chapter,minimum,**kwargs:({**copy.deepcopy(fixture.GOOD),'passed':False,'repair_checks':[{'issue_id':i['issue_id'],'resolved':False,'explanation':'动作仍显生硬','quote':AFTER} for i in context['repair_targets']]},USAGE)
        job=self.start();self.assertEqual(job['error']['code'],'REPAIR_INCOMPLETE');proposal_id=job['payload']['proposal_id']
        p=self.store.draft(self.pid,self.bid,proposal_id)
        self.assertFalse(p['model_review']['repair_checks'][0]['resolved'])
        def next_repair(context,draw,chapter,feedback,minimum):
            target=feedback['repair_targets'][0]
            return apply_repair_edits(chapter,feedback['repair_targets'],{'edits':[{'issue_ids':[target['issue_id']],'before':AFTER,'after':'信纸在林舟手里皱成一团。','explanation':'调整动作'}]}),USAGE
        self.provider.repair.side_effect=next_repair
        self.provider.review.side_effect=lambda context,chapter,minimum,**kwargs:({**copy.deepcopy(fixture.GOOD),'repair_checks':[{'issue_id':i['issue_id'],'resolved':True,'explanation':'已解决','quote':'信纸在林舟手里皱成一团。'} for i in context['repair_targets']]},USAGE)
        follow=self.start(proposal_id=proposal_id,proposal_version=p['version'])
        self.assertEqual(follow['payload']['proposal_id'],proposal_id);self.assertEqual(follow['status'],'awaiting_accept')
        self.assertEqual(len(self.source()['rewrite_proposals']),1)
        self.assertEqual(len(self.store.draft(self.pid,self.bid,proposal_id)['repair_history']),2)
        self.assertEqual(self.source()['text'],TEXT)

    def test_repeat_new_run_redirects_to_existing_candidate_without_paid_call(self):
        self.start()
        with self.assertRaises(AppError) as error:self.start()
        self.assertEqual(error.exception.code,'REPAIR_PROPOSAL_AVAILABLE');self.provider.repair.assert_called_once()

    def test_stale_or_unknown_review_issue_is_rejected(self):
        with self.assertRaises(AppError):self.start(issue_ids=['invented'])
        d=self.source();self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':TEXT+'新的句子。'})
        with self.assertRaises(AppError) as error:self.start()
        self.assertEqual(error.exception.code,'REPAIR_REVIEW_STALE');self.provider.repair.assert_not_called()

    def test_no_change_wrong_span_and_overlaps_are_rejected(self):
        targets=repair_targets(self.d,self.ids)
        cases=[[],[{'issue_ids':self.ids,'before':BEFORE,'after':BEFORE}],
               [{'issue_ids':self.ids,'before':'院外传来脚步声','after':'他睡着了'}],
               [{'issue_ids':self.ids,'before':BEFORE,'after':AFTER}]*2]
        for edits in cases:
            with self.subTest(edits=edits),self.assertRaises(AppError):apply_repair_edits(self.d,targets,{'edits':edits})

    def test_missing_or_fabricated_verification_cannot_claim_resolution(self):
        for output in [{'repair_checks':[]},{'repair_checks':[{'issue_id':self.ids[0],'resolved':False,'quote':'不存在的句子','explanation':'还没解决'}]}]:
            with self.assertRaises(AppError):validate_repair_checks(output,repair_targets(self.d,self.ids),TEXT)

    def test_actual_provider_repair_payload_and_validator_use_targeted_edits(self):
        targets=repair_targets(self.d,self.ids);patch={'edits':[{'issue_ids':self.ids,'before':BEFORE,'after':AFTER,'explanation':'改成动作'}]}
        actual=self.provider.__class__.repair.__get__(self.provider)
        result=self.h.invoke(lambda:actual(self.h.context(),None,self.d,{'repair_targets':targets},100),[patch])[0]
        request=self.h.requests[0];payload=json.loads(request['messages'][1]['content'])
        self.assertEqual(payload['repair_targets'][0]['issue_id'],self.ids[0]);self.assertEqual(result['text'],TEXT.replace(BEFORE,AFTER))
        self.assertIn('定点修改',request['messages'][0]['content'])

    def test_adoption_then_save_needs_no_new_review_and_keeps_memory(self):
        job=self.start();view=self.store.rewrite_proposal(self.pid,self.bid,job['payload']['proposal_id'])
        d=self.store.resolve_rewrite_proposal(self.pid,self.bid,view['proposal']['id'],{'expected_head':self.d['base_commit'],'source_version':view['source']['version'],'proposal_version':view['proposal']['version']},apply=True)
        self.store.save_manuscript(self.pid,self.bid,d['id'],{'version':d['version'],'expected_head':d['base_commit']})
        self.assertEqual(self.h.snap()['memory_status']['chapters'],1);self.provider.review.assert_called_once()
