"""A revised chapter must not compete with its superseded formal text."""
import copy
import unittest
from novel_app.prose import model_context


class CurrentReviewTextTests(unittest.TestCase):
    def setUp(self):
        self.context={'contract':{'pov':'第三人称限知'},'plan':{'chapter_id':'chapter-2'},
                      'all_saved_chapters':[{'chapter_id':'chapter-1','revision_id':'rev-1','seq':1,'title':'前章','text':'前章证据。'},
                                            {'chapter_id':'chapter-2','revision_id':'rev-2','seq':2,'title':'本章','text':'旧版错误姓名。'},
                                            {'chapter_id':'chapter-3','revision_id':'rev-3','seq':3,'title':'后章','text':'后文后果。'}],
                      'continuation_state':{'latest_chapter':{'chapter_id':'chapter-3'},'latest_ending':'后文后果。'}}

    def test_review_and_edit_keep_other_chapters_and_source_identity(self):
        before=copy.deepcopy(self.context)
        for task,source in (('model_review','chapter.text'),('rewriting','source_chapter.text')):
            data=model_context(self.context,task)
            self.assertNotIn('all_saved_chapters',data)
            self.assertEqual([r['chapter_id'] for r in data['story_memory']['recent_chapters']],['chapter-1'])
            self.assertEqual([r['chapter_id'] for r in data['later_chapter_memories']],['chapter-3'])
            self.assertEqual(data['current_chapter_reference']['text_source'],source)
            self.assertEqual(data['current_chapter_reference']['superseded_formal_revisions'],[{'revision_id':'rev-2','seq':2,'title':'本章'}])
            self.assertNotIn('旧版错误姓名。',str(data))
            self.assertNotIn('continuation_state',data)
        self.assertEqual(self.context,before)

    def test_old_latest_ending_is_removed_for_a_revised_last_chapter(self):
        self.context['plan']['chapter_id']='chapter-3'
        data=model_context(self.context,'model_review')
        self.assertNotIn('continuation_state',data)
        self.assertEqual(data['current_chapter_reference']['chapter_id'],'chapter-3')
        self.assertEqual(self.context['continuation_state']['latest_ending'],'后文后果。')

    def test_every_task_uses_memory_and_unidentified_chapters_never_leak_prose(self):
        for task in ('writing','planning','analysis'):
            self.assertNotIn('all_saved_chapters',model_context(self.context,task))
        self.context['plan']={}
        self.assertEqual(model_context(self.context,'model_review')['memory_selection']['available_chapters'],3)
        self.context['plan']={'chapter_id':'unpublished-chapter'}
        self.assertEqual(model_context(self.context,'model_review')['current_chapter_reference']['chapter_id'],'unpublished-chapter')

    def test_explicit_revision_scope_determines_the_current_chapter(self):
        self.context['revision_task']={'chapter_id':'chapter-1'}
        data=model_context(self.context,'model_review')
        self.assertEqual(data['story_memory']['recent_chapters'],[])
        self.assertEqual([r['chapter_id'] for r in data['later_chapter_memories']],['chapter-2','chapter-3'])
        self.assertEqual(data['current_chapter_reference']['chapter_id'],'chapter-1')


if __name__=='__main__':unittest.main()
