"""Human-scale story time; stored coordinates remain backwards-compatible."""
import math
from .logic import require

UNITS = {'year': ('年', 365), 'month': ('月', 365 / 12), 'era': ('纪元', 3650000), 'hour': ('小时', 1 / 24), 'day': ('日', 1)}


def time_policy(contract):
    unit = contract.get('timeline_unit', 'year')
    require(unit in UNITS, 'INVALID_TIME_UNIT', '请选择年、月、纪元或小时作为故事时间尺度。')
    label, factor = UNITS[unit]
    return {'unit': unit, 'label': label, 'coordinate_factor': factor,
            'instruction': '整体规划按题材使用年、月、季节、时代或纪元表达跨度，场景可用时辰。允许概述、闭关、季节更替与有后果的时间跳跃，不逐日填满长篇。'}


def normalize_plan_time(output, contract):
    if 'time_start' not in output and 'time_end' not in output: return
    factor = time_policy(contract)['coordinate_factor']
    for name in ('start', 'end'):
        value = output.get('time_' + name)
        require(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0,
                'INVALID_MODEL_OUTPUT', '章节时间需要按本次时间尺度填写非负数字。', 502)
        output['world_' + name] = round(value * factor, 9)


def model_time(context):
    policy = time_policy(context.get('contract', {}))
    current = (context.get('plan') or {}).get('world_start', context.get('world_day') or 0)
    return dict(policy, current=current / policy['coordinate_factor'],
                stored_coordinates='world_start/world_end/world_day 是兼容存档坐标；除以 coordinate_factor 得到当前时间单位。新规划返回 time_start/time_end，使用 unit，不把存档数字直接当成年数。')
