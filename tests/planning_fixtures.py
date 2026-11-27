"""Complete, deterministic planner responses; no external model is used in tests."""
import copy


def complete_plan(plan):
    return {'bridge_from':'接续前章留下的行动','turning_point':'人物发现新的阻力',
            'result':'取得继续行动所需的线索','next_hook':'循线前往下一处',
            'pacing':'先蓄势再推进，结尾消化变化','tension_curve':'2→4→2',
            'release':'行动后整理收获并处理伤势','payoff':'解决当前线索的归属',
            'next_rhythm':'下一章从新的选择开始', **copy.deepcopy(plan)}


def fake_plan(context, instruction):
    plan = context.get('plan', {})
    start = instruction.get('start_day', 0)
    title=plan.get('title')
    if not title or title in ('未命名章节','待补充','待定','待规划'):title='山路'
    return (complete_plan({'title':title, 'goal':plan.get('goal') or '继续调查',
        'pov':plan.get('pov',''), 'world_start':start,'world_end':start+1,
        'scenes':[{'title':'出发','purpose':'调查线索并消化前章后果','setting':'山门','participants':[]}]}),
        {'engine':'api','input_tokens':0,'output_tokens':0,'cached_input_tokens':0,'cost':0})
