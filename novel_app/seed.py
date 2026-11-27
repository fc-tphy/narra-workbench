"""明确标记的虚构演示作品，正式进度只计算实际保存的正文。"""
from .logic import uid, require
from .world import world_defaults

VOLUME_NAMES = ['风起旧城', '渡河的人', '北境会盟', '白塔之下', '无名之火', '群山回响', '漫长冬夜', '裂帛', '归途未定', '众生之岸', '天光将至', '山河来信']
EVENTS = ['旧账中的北境线索浮出水面', '渡河商队的账目接受公开核验', '北境会盟进入公开议事', '白塔档案向各城开放', '失火粮仓的责任听审', '山城共同运输协定生效', '北境冬季粮道封闭', '商团联盟公开分裂', '证人归乡接受质询', '各城重新讨论共同议约', '旧案最后一份账簿交付', '新的运输规则由众人签署']


def blank_state(config):
    require(1 <= int(config.get('chapter_target', 2600)) <= 100000, 'INVALID_TARGET', '章节目标字数需在 1 至 100000 之间。')
    count = max(1, min(50, int(config.get('volume_count', 12))))
    target = max(1000, min(100000000, int(config.get('target_chars', 3120000))))
    volumes = [{'id': uid('vol'), 'seq': i + 1, 'title': '第%s卷 · 待规划' % (i + 1), 'target_chars': target // count + (1 if i < target % count else 0)} for i in range(count)]
    state = {'contract': {'title': config.get('title', '未命名作品'), 'genre': config.get('genre', '待定'), 'theme': config.get('theme', ''), 'conflict': config.get('conflict', ''), 'audience': config.get('audience', '中文长篇读者'), 'pov': config.get('pov', '第三人称限知'), 'style': config.get('style', '自然完整的中文，语气随人物与场景变化；兼顾情感、阅读停留和题材体验。'), 'target_chars': target, 'volume_count': count, 'chapter_target': int(config.get('chapter_target', 2600)), 'count_policy': 'non_whitespace_unicode', 'protagonist_id': '', 'mode': 'collaborative', 'quality_policy': {'enforce_length': True, 'model_review': True, 'max_rewrites': 2}}, 'world_day': 0, 'clock_floor': 0, 'chapter_trash': [], 'plan_version': 1, 'style_version': 1, 'volumes': volumes, 'units': [], 'milestones': [], 'characters': [], 'facts': [], 'promises': [], 'plans': [], 'style_rules': [], 'protected_spans': [], 'chapters': []}
    state['milestones'] = [{'id': uid('mil'), 'volume_id': v['id'], 'title': '第%s卷主要事件 · 待定' % v['seq'], 'day': None, 'core_event': '', 'cause': '', 'world_requirements': '', 'requirements': [], 'locks': {'time': False, 'core_event': False, 'participation': False, 'outcome': False}, 'participation': '待定', 'outcome': '开放', 'aftermath': '', 'occurred_chapter_id': None} for v in volumes]
    from .story_time import time_policy
    state['contract']['timeline_unit'] = config.get('timeline_unit', 'year')
    time_policy(state['contract'])
    return world_defaults(state)


def demo_state():
    state = blank_state({'title': '北境来信', 'genre': '架空 · 悬疑', 'theme': '信任的边界，与选择的代价', 'conflict': '寻找失踪兄长的账房，必须在粮荒与商团纷争中决定公开多少真相。', 'volume_count': 12})
    state['contract']['demo'] = True
    state['contract']['quality_policy'] = {'enforce_length': False, 'model_review': False, 'max_rewrites': 0}
    state['clock_floor'] = 164
    state['contract']['protagonist_id'] = 'char_linzhou'
    state['world_day'] = 164
    for i, v in enumerate(state['volumes']):
        v['title'] = VOLUME_NAMES[i]
        m = state['milestones'][i]
        m.update({'title': EVENTS[i], 'core_event': EVENTS[i], 'day': (i+1)*60, 'cause': '粮荒、商路纠纷与各城原有议事约定共同推动。' if i == 2 else '待作者补充世界侧原因', 'participation': '林舟亲自到场' if i == 2 else '待规划', 'aftermath': '保护证人，承担公开证词后的追索风险。' if i == 2 else '', 'locks': {'time': i == 2, 'core_event': i == 2, 'participation': i == 2, 'outcome': False}})
    v = state['volumes'][2]['id']
    state['milestones'][2]['requirements'] = [{'id': 'req_check', 'title': '核对证词', 'duration': 1, 'after': [], 'earliest': 164}, {'id': 'req_road', 'title': '沿已确认路线抵达会盟', 'duration': 12, 'after': ['req_check'], 'earliest': 164}]
    state['characters'] = [
        {'id': 'char_linzhou', 'name': '林舟', 'role': '主角 · 账房', 'goal': '带证人与账簿抵达北境会盟', 'long_goal': '找到失踪兄长，并保护协助调查的人', 'belief': '证据比立场可靠；如今开始承认隐瞒也有代价。', 'location': '青石渡', 'injury': '右手擦伤，不影响行动', 'boundary': '不以无辜者为交易筹码', 'voice': '少用比喻，先说明已知和未查证的边界。', 'planned_arc': '在保留秘密与承担责任之间学习共享必要信息。', 'observed_arc': '已交出一页转运记录；尚未重新获得全部信任。', 'relations': [{'target': 'char_shentang', 'text': '愿意按约共享线索，仍担心拖累对方。'}]},
        {'id': 'char_shentang', 'name': '沈棠', 'role': '同行者 · 引路人', 'goal': '让同行人的风险与信息对等', 'long_goal': '重建北境道路上的互助网络', 'belief': '合作要有明确条件，帮助不等于原谅。', 'location': '青石渡', 'injury': '无', 'boundary': '不接受再次隐瞒路线相关的信息', 'voice': '简短、具体；拒绝时说明条件，不反复解释情绪。', 'planned_arc': '允许有条件的重新合作。', 'observed_arc': '同意北行，保留退出条件。', 'relations': [{'target': 'char_linzhou', 'text': '接受合作，但此前渡口的损失仍未化解。'}]},
        {'id': 'char_witness', 'name': '周砚', 'role': '关键证人 · 运粮书吏', 'goal': '平安抵达会盟', 'long_goal': '洗清私改运单的指控', 'belief': '公开姓名之前需要可靠保护。', 'location': '青石渡客栈', 'injury': '旧伤已愈', 'boundary': '不暴露家人的住处', 'voice': '谨慎，讲数字时反复确认。', 'planned_arc': '从回避风险到决定作证。', 'observed_arc': '已同意提供证词，尚未公开身份。', 'relations': []}]
    state['units'] = [{'id': 'unit_north', 'volume_id': v, 'title': '把证词带到北方', 'goal': '抵达会盟，同时安排证人的安全与信任修复。', 'causal_reason': '地方衙署无权核查跨城转运记录，会盟是已存在的合法核验途径。', 'chapter_range': '271—283', 'seq': 1, 'status': '进行中'}]
    for character in state['characters']:
        character['state_at_day'] = 164
    state['facts'] = [
        {'id': 'fact_route', 'kind': 'author', 'text': '青石渡至北境议事城的已确认路线至少需要十二天。', 'entity_id': 'char_shentang', 'property': 'route_min_days', 'value': '12', 'known_by': ['char_linzhou', 'char_shentang'], 'acquired_day': 160, 'world_day': 160, 'source': {'type': 'author', 'note': '演示作品的作者确认设定'}},
        {'id': 'fact_qual', 'kind': 'author', 'text': '林舟已在第160天完成证人资格手续。', 'entity_id': 'char_linzhou', 'property': 'qualification', 'value': '已取得', 'known_by': ['char_linzhou', 'char_shentang'], 'acquired_day': 160, 'world_day': 160, 'source': {'type': 'author', 'note': '作者确认的开篇状态'}},
        {'id': 'fact_secret', 'kind': 'author', 'text': '议事城的仓簿副本藏在白塔，林舟尚不知道。', 'entity_id': 'char_linzhou', 'property': 'hidden_archive', 'value': '白塔', 'known_by': [], 'acquired_day': None, 'world_day': 120, 'source': {'type': 'author', 'note': '幕后设定，不进入限知人物上下文'}},
        {'id': 'belief_zhou', 'kind': 'belief', 'text': '周砚怀疑有人仍在追查自己的住处，尚无确证。', 'entity_id': 'char_witness', 'property': 'safety', 'value': '怀疑被追踪', 'known_by': ['char_witness'], 'acquired_day': 163, 'world_day': 163, 'source': {'type': 'author', 'note': '人物信念，不能当作客观世界事实'}}]
    state['promises'] = [{'id': 'promise_brother', 'title': '兄长为何出现在北上转运记录里？', 'kind': '信息问题', 'status': '推进', 'target_volume_id': v, 'note': '账目有了去向，人与记录之间的因果仍未揭露。', 'source': {'type': 'author', 'note': '演示作品初始承诺'}}, {'id': 'promise_trust', 'title': '林舟承诺共享会改变路线的全部线索', 'kind': '关系期待', 'status': '提出', 'target_volume_id': v, 'note': '一次交出记录还不足以兑现长期承诺。', 'source': {'type': 'author', 'note': '作者设定'}}]
    state['style_rules'] = [{'id': 'rule_show', 'scope': '旁白', 'description': '以具体动作和细节呈现情绪，避免替读者总结感受。', 'term': '他终于明白了人生的意义', 'replacement': '', 'priority': 'review', 'exceptions': ''}, {'id': 'rule_word', 'scope': '全书', 'description': '减少含混的程度词；重复不直接等于错误。', 'term': '突然之间', 'replacement': '忽然', 'priority': 'optional', 'exceptions': '有意模仿的文书可保留。'}]
    state['plans'] = [{'id': 'plan_next', 'title': '十二日的路', 'volume_id': v, 'unit_id': 'unit_north', 'goal': '核对证词与行程，让林舟在信息共享与保护证人之间作出具体安排。', 'pov': 'char_linzhou', 'world_start': 164, 'world_end': 165, 'scenes': [{'id': 'scene_a', 'title': '客栈核对证词', 'purpose': '调查 / 信息共享', 'setting': '青石渡客栈', 'participants': ['char_linzhou', 'char_shentang', 'char_witness']}, {'id': 'scene_b', 'title': '出发前的约定', 'purpose': '关系推进 / 承担代价', 'setting': '渡口', 'participants': ['char_linzhou', 'char_shentang']}]}]
    return state


DEMO_CHAPTERS = [
    ('北行', 271, 161, '离开南门时，天还没有亮。\n\n林舟把账簿裹进油布，塞在车板与行囊之间。沈棠看了一眼，没有问那一页记录放在哪里。\n\n“从这里到议事城，最快十二天。”她把一枚石子压在摊开的路图上，“雨再下两天，西边的渡口就不能走。”\n\n林舟蹲下来，看着她的手指停在岔路口。他本想问哪条路更安静，话到了嘴边，却换成另一句。\n\n“周砚的姓名在第二本运单里。检查的人如果见过那本运单，会认出他。”\n\n沈棠没有抬头。片刻后，她把石子挪到了东边的线上。\n\n“那就不走西渡。东边多半日，要多备一袋粮。”\n\n“粮钱我出。”\n\n“我说的是时间。”她折起路图，“钱也要。”\n\n林舟点点头，走回车边，把藏在行囊底下的另一页记录取了出来。'),
    ('渡口', 272, 162, '渡船只肯载两辆车。\n\n前面商队的管事数了数缆桩，又数了数人。周砚缩在第三辆车的阴影里，拇指反复擦着袖口的一块墨迹。\n\n林舟没有催船家。他从车里取出小秤，帮着把两袋受潮的粟米分开。船家看了他一阵，把排到最后的空篓挪到岸边。\n\n“人可以先过。车等下一趟。”\n\n沈棠顺着河岸看向上游。水面上漂来一根细枝，转了两个圈，被缆绳挡住。\n\n“我和周砚先走。”她说，“你把账簿留在身上，别放车里。”\n\n林舟解开油布，把账簿贴着腰收好。他原以为该由自己陪证人过河，但沈棠已经看过对岸所有能藏人的屋檐。\n\n“在茶棚等。”他说。\n\n“看得见渡口的那一间。”\n\n船撑出去，周砚始终没有回头。林舟蹲在岸边，把受潮的粮袋重新系紧。'),
    ('旧账', 273, 164, '客栈的桌脚短了一截，周砚垫了三张废纸，碗里的水才不再晃。\n\n“这笔不是粮。”他说。\n\n林舟把灯推近了一点。那一行记着四十七石，前后数目都能对上，唯独交割人的名字比旁边窄了半分。\n\n“你见过原件？”\n\n“我抄的就是原件。”周砚停了一下，“至少，交到我手里时，他们说是。”\n\n林舟提笔，在四十七旁边画了一道短线。他没有把不确定的话补成确定的。\n\n沈棠端着热水进来，看见桌面上的两本账，先把门掩上，再把碗放在缺角的那一侧。\n\n“明早走。还是十二天。”\n\n“够。”林舟算了算，“留三天核对证词，另一天作余量。”\n\n“余量不是空着给你的。”\n\n他把画了短线的那一页转向她。\n\n“所以这件事，现在就告诉你。四十七石的货物是什么，我们还不知道。”\n\n沈棠低头看了很久，把自己的路图也放到了桌上。')
]
