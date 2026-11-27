from quality_fixtures import patch_response
"""Creation guidance and language-first audits have separate responsibilities."""
import copy,json,unittest
from unittest.mock import patch
import test_prose_policy as harness_module
from novel_app.logic import AppError,uid,dump
from novel_app.provider import REVIEW_VERSION
from novel_app.editorial import exact_terms

GOOD=copy.deepcopy(harness_module.GOOD)
TEXT=harness_module.TEXT
CHAPTER=copy.deepcopy(harness_module.CHAPTER)


def bad_report(category='language',quote='她把药篓放在门边',rule_ids=None):
    output=copy.deepcopy(GOOD);output['passed']=False
    key='language' if category in ('language','style') else 'narrative' if category=='character' else 'continuity'
    output['layers'][key]={'passed':False,'summary':'本层有一处明确必改。'}
    output['issues']=[{'category':category,'severity':'must_fix','quote':quote,'explanation':'本处存在有原文依据的问题。','rule_ids':rule_ids or []}]
    return output


class LayeredReviewTests(unittest.TestCase):
    def setUp(self):
        self.h=harness_module.ProsePolicyTests(methodName='runTest');self.h.setUp()
        self.store,self.provider,self.worker=self.h.store,self.h.provider,self.h.worker;self.pid,self.bid=self.h.pid,self.h.bid
    def tearDown(self):self.h.tearDown()
    def rule(self,**fields):
        data={'id':'natural-dialogue','scope':'全书','description':'对白要保留正常交流必需的数量、对象与语气。','term':'','priority':'must_fix','exceptions':'','replacement':'',**fields}
        self.store.mutate(self.pid,self.bid,self.h.snap()['branch']['head'],'style',data);return data
    def draft(self,text=TEXT):return self.store.create_draft(self.pid,self.bid,{'title':'门边的灯','text':text,'target_chars':100})
    def run_one(self,outputs):
        self.worker.create_run(self.pid,self.bid,{'expected_head':self.h.snap()['branch']['head'],'idempotency_key':uid('run'),'engine':'api','mode':'automatic','max_chapters':1,'budget':10,'use_dice':False})
        self.h.invoke(lambda:(self.worker.tick(),self.worker.tick()),outputs)
        return self.worker.list_runs(self.pid,self.bid)[0]

    def test_creation_guidance_reaches_planning_writing_and_rewrite_but_not_review(self):
        self.h.save();self.rule();ctx=self.h.context();instruction={'start_day':0,'volume_progress':{},'volume_ending':False}
        plan={'title':'门外来人','goal':'决定是否开门','pov':'','world_start':0,'world_end':0,'scenes':[{'title':'门边','purpose':'听到敲门','setting':'药房'}]}
        self.h.invoke(lambda:self.provider.__class__.plan_next(self.provider,ctx,instruction),[plan]);self.h.invoke(lambda:self.provider.generate(ctx,None),[CHAPTER]);self.h.invoke(lambda:self.provider.rewrite(ctx,None,CHAPTER,'补一个动作',100),[CHAPTER]);self.h.invoke(lambda:self.provider.review(ctx,CHAPTER,100),[GOOD])
        for request in self.h.requests[:3]:
            self.assertIn(harness_module.CUSTOM,request['messages'][0]['content']);user=json.loads(request['messages'][1]['content']);self.assertIn('language_rules',user['context']);self.assertNotIn('anti_ai_prompt',user['context']['contract'])
        review=self.h.requests[-1];self.assertNotIn(harness_module.CUSTOM,dump(review));self.assertEqual(json.loads(review['messages'][1]['content'])['context']['language_rules'][0]['id'],'natural-dialogue')

    def test_three_explicit_layers_use_one_review_call_and_survive_storage(self):
        draft=self.draft();result=self.h.invoke(lambda:self.provider.review(self.h.context(),draft,100),[GOOD])
        saved=self.store.save_model_review(self.pid,self.bid,draft['id'],result[0],draft['version'],draft['base_commit'],'mock',REVIEW_VERSION)
        self.assertEqual(len(self.h.requests),1);self.assertEqual([x['id'] for x in saved['review']['layers']],['language','narrative','continuity']);self.assertTrue(all(x['checked'] and x['passed'] for x in saved['review']['layers']));self.assertEqual(saved['review']['review_format'],'layered')

    def test_language_rules_with_no_term_are_still_sent_for_semantic_review(self):
        rule=self.rule();ctx=self.h.context();output=bad_report(rule_ids=[rule['id']]);draft=self.draft()
        reviewed=self.h.invoke(lambda:self.provider.review(ctx,draft,100),[output])[0]
        saved=self.store.save_model_review(self.pid,self.bid,draft['id'],reviewed,draft['version'],draft['base_commit'],'mock',REVIEW_VERSION)
        issue=next(i for i in saved['review']['issues'] if rule['id'] in i['rule_ids']);self.assertEqual(issue['rule_ids'],[rule['id']]);self.assertEqual(issue['layer'],'language');self.assertFalse(saved['review']['layers'][0]['passed'])

    def test_local_check_splits_comma_semicolon_and_newline_terms(self):
        self.rule(term='眼底闪过一丝,嘴角勾起一抹；命运的齿轮\n眼底闪过一丝',replacement='按实际语义重新组织句子。\n保留人物意图。')
        d=self.draft('她眼底闪过一丝笑，嘴角勾起一抹冷意。命运的齿轮转了起来。'*3);report=self.store.review_draft(self.pid,self.bid,d['id'])['review'];issues=[i for i in report['issues'] if i['category']=='language']
        self.assertEqual(len(issues),3);self.assertTrue(all(i['severity']=='must_fix' for i in issues));self.assertEqual(len({i['source_spans'][0]['quote'] for i in issues}),3)
        self.assertTrue(all(not i['extensions']['suggested_text'] and i['extensions']['rewrite_guidance'] for i in issues));self.assertEqual(len(exact_terms({'term':'甲,甲；乙\n丙'})),3)

    def test_rule_scope_and_exceptions_prevent_automatic_hard_failures(self):
        self.rule(scope='旁白',term='眼底闪过一丝,嘴角勾起一抹',exceptions='人物在模仿说书人口气时允许。');d=self.draft('她眼底闪过一丝笑，嘴角勾起一抹冷意。'*3);r=self.store.review_draft(self.pid,self.bid,d['id'])['review']
        self.assertTrue(all(i['severity']=='review' for i in r['issues'] if i['category']=='language'))

    def test_uncertain_story_comments_do_not_force_rewrite_or_hide_language_pass(self):
        output=copy.deepcopy(GOOD);output['issues']=[{'category':'logic','severity':'review','quote':'她把药篓放在门边','explanation':'可以留意后文是否交代药量。'}]
        run=self.run_one([CHAPTER,output]);self.assertEqual(run['status'],'completed');self.assertEqual(len(self.h.requests),2);self.assertEqual(self.h.snap()['counts']['chapters'],1)

    def test_proven_continuity_error_still_blocks_even_when_language_passes(self):
        d=self.draft();output=bad_report('logic');saved=self.store.save_model_review(self.pid,self.bid,d['id'],output,d['version'],d['base_commit'],'mock',REVIEW_VERSION)
        self.assertTrue(saved['review']['layers'][0]['passed']);self.assertFalse(saved['review']['layers'][2]['passed'])
        with self.assertRaises(AppError):self.store.accept_draft(self.pid,self.bid,d['id'],{'version':saved['version'],'expected_head':d['base_commit'],'confirm_changes':[],'confirm_impact':True})

    def test_missing_or_inconsistent_layers_are_rejected(self):
        cases=[];missing=copy.deepcopy(GOOD);missing.pop('layers');cases.append(missing)
        bad=copy.deepcopy(GOOD);bad['layers']['language']['passed']=False;cases.append(bad)
        uncertain=copy.deepcopy(GOOD);uncertain['passed']=False;uncertain['layers']['language']['passed']=False;uncertain['issues']=[{'category':'language','severity':'review','quote':'她把药篓放在门边','explanation':'可能可以更简洁。'}];cases.append(uncertain)
        for output in cases:
            with self.subTest(output=output),self.assertRaises(AppError):self.h.invoke(lambda:self.provider.review(self.h.context(),CHAPTER,100),[output])

    def test_optimistic_flags_follow_required_fixes_without_losing_the_report(self):
        output=bad_report('logic');output['passed']=True;output['layers']['continuity']['passed']=True
        reviewed,usage=self.h.invoke(lambda:self.provider.review(self.h.context(),CHAPTER,100),[output])
        self.assertFalse(reviewed['passed']);self.assertFalse(reviewed['layers']['continuity']['passed'])
        self.assertTrue(reviewed['layers']['language']['passed']);self.assertTrue(reviewed['layers']['narrative']['passed'])
        self.assertEqual(reviewed['issues'],output['issues']);self.assertEqual(reviewed['summary'],output['summary'])
        self.assertEqual(reviewed['changes'],output['changes']);self.assertEqual(len(self.h.requests),1)
        adjustments=reviewed['consistency_adjustments']
        self.assertEqual([a['path'] for a in adjustments],['layers.continuity.passed','passed'])
        self.assertTrue(all(a['original'] is True and a['corrected'] is False and a['must_fix_count']==1 for a in adjustments))
        self.assertEqual(usage['review_consistency_adjustments'],adjustments)
        d=self.draft();saved=self.store.save_model_review(self.pid,self.bid,d['id'],reviewed,d['version'],d['base_commit'],'mock',REVIEW_VERSION)
        self.assertEqual(saved['model_review']['consistency_adjustments'],adjustments)
        self.assertFalse(saved['review']['model_passed']);self.assertFalse(saved['review']['layers'][2]['passed'])

    def test_negative_conclusion_without_required_fixes_is_not_silently_approved(self):
        for path in ('passed','continuity'):
            output=copy.deepcopy(GOOD)
            if path=='passed':output['passed']=False
            else:output['layers'][path]['passed']=False
            with self.subTest(path=path),self.assertRaises(AppError) as error:
                self.h.invoke(lambda:self.provider.review(self.h.context(),CHAPTER,100),[output])
            self.assertTrue(error.exception.retryable)
            self.assertEqual(error.exception.details['review_validation']['kind'],'review_conclusion')
            self.assertEqual(error.exception.details['review_validation']['must_fix_count'],0)

    def test_flag_reconciliation_does_not_accept_invalid_quotes_or_rule_ids(self):
        for invalid in ('quote','rule_ids'):
            output=bad_report();output['passed']=True;output['layers']['language']['passed']=True
            output['issues'][0][invalid]='不存在的原句。' if invalid=='quote' else ['unknown-rule']
            with self.subTest(invalid=invalid),self.assertRaises(AppError):
                self.h.invoke(lambda:self.provider.review(self.h.context(),CHAPTER,100),[output])

    def test_model_cannot_invent_rule_ids_or_raise_an_optional_rule_to_must_fix(self):
        self.rule(priority='optional');ctx=self.h.context()
        for ids in (['other-book-rule'],['natural-dialogue']):
            with self.subTest(ids=ids),self.assertRaises(AppError):self.h.invoke(lambda:self.provider.review(ctx,CHAPTER,100),[bad_report(rule_ids=ids)])

    def test_language_issues_are_ordered_before_story_issues(self):
        output=copy.deepcopy(GOOD);output['issues']=[{'category':category,'severity':'optional','quote':'她把药篓放在门边','explanation':category} for category in ('logic','character','language')]
        result=self.h.invoke(lambda:self.provider.review(self.h.context(),CHAPTER,100),[output])[0]
        self.assertEqual([i['category'] for i in result['issues']],['language','character','logic'])

    def test_rewrite_does_not_resend_recursive_draft_history(self):
        chapter={**CHAPTER,'rewrite_history':[{'text':'旧稿'*10000}],'model_review':{'summary':'旧报告'*1000},'review':{'issues':[]}}
        self.h.invoke(lambda:self.provider.rewrite(self.h.context(),None,chapter,{'priority':'language_first'},100),[CHAPTER]);data=json.loads(self.h.requests[-1]['messages'][1]['content'])
        self.assertEqual(data['source_chapter']['text'],TEXT);self.assertNotIn('rewrite_history',data['source_chapter']);self.assertNotIn('model_review',data['source_chapter']);self.assertIn('先处理语言',self.h.requests[-1]['messages'][0]['content'])

    def test_rewrite_receives_each_matched_rule_once_instead_of_repeating_long_descriptions(self):
        rule=self.rule(term='药篓,绳结',description='# 句法与动作规则\n'+'逐句检查动作的实际意义。'*300)
        clean={**CHAPTER,'text':TEXT.replace('药篓','篮子').replace('绳结','扣子')}
        run=self.run_one([CHAPTER,GOOD,lambda data:patch_response(data,clean['text']),GOOD]);self.assertEqual(run['status'],'completed')
        rewrite=next(r for r in self.h.requests if 'source_chapter' in r['messages'][1]['content']);feedback=json.loads(rewrite['messages'][1]['content'])['feedback']
        self.assertEqual([r['id'] for r in feedback['language_rules']],[rule['id']]);self.assertEqual(feedback['priority'],'language_first')
        self.assertTrue(all(len(i['explanation'])<250 for i in feedback['issues'] if i['category']=='language'))

    def test_legacy_report_is_preserved_without_claiming_separate_layer_checks(self):
        d=self.draft();old={'passed':True,'summary':'旧版综合审核通过。','issues':[],'changes':[]};saved=self.store.save_model_review(self.pid,self.bid,d['id'],old,d['version'],d['base_commit'],'old-model','reviewer.v1+style.v1')
        self.assertEqual(saved['review']['review_format'],'legacy');self.assertTrue(saved['review']['model_passed']);self.assertTrue(all(not l['checked'] and l['passed'] is None for l in saved['review']['layers']))

    def test_layered_reports_survive_project_export_and_import(self):
        d=self.draft();saved=self.store.save_model_review(self.pid,self.bid,d['id'],GOOD,d['version'],d['base_commit'],'mock',REVIEW_VERSION)
        self.store.accept_draft(self.pid,self.bid,d['id'],{'version':saved['version'],'expected_head':d['base_commit'],'confirm_changes':[],'confirm_impact':True})
        exported=self.store.export(self.pid,self.bid);package=json.loads(harness_module.Path(exported['path']).read_text());imported=self.store.import_package(package);snapshot=self.store.snapshot(imported['project_id'],imported['branch_id']);restored=self.store.revision(imported['project_id'],imported['branch_id'],snapshot['state']['chapters'][0]['revision_id'])
        self.assertEqual(restored['model_review']['layers'],GOOD['layers']);self.assertEqual(restored['model_review']['review_version'],REVIEW_VERSION)
