"""Validate memory candidates and separate entity labels from fact kinds."""
import copy
from .logic import AppError

KINDS = ('world', 'belief', 'reader')
ENTITY_KINDS = ('character', 'place', 'faction')
STATE_PROPERTIES = ('location', 'injury', 'goal', 'long_goal', 'observed_arc')


def invalid(path, message, allowed=None, received=None):
    detail = {'kind': 'review_schema', 'path': path, 'message': message}
    if allowed is not None: detail.update(allowed=list(allowed), received=received)
    raise AppError('INVALID_MODEL_OUTPUT', message, 502, retryable=True,
                   details={'review_validation': detail})


def validate_changes(changes):
    if not isinstance(changes, list): invalid('changes', '状态变化 changes 需要是数组，无变化时使用 []。')
    normalized, adjustments = copy.deepcopy(changes), []
    for index, change in enumerate(normalized):
        path = 'changes[%s]' % index
        if not isinstance(change, dict): invalid(path, path + ' 需要是状态变化对象。')
        for key in ('quote', 'text'):
            if not isinstance(change.get(key), str): invalid(path + '.' + key, path + '.' + key + ' 需要填写文字。')
        for key in ('entity_id', 'property'):
            if not isinstance(change.get(key, ''), str): invalid(path + '.' + key, path + '.' + key + ' 需要使用文字编号。')
        known = change.get('known_by', [])
        if not isinstance(known, list) or not all(isinstance(person, str) for person in known):
            invalid(path + '.known_by', path + '.known_by 需要是人物编号数组。')
        kind = change.get('kind')
        # Only recognize explicit entity labels on supported state properties.
        # Subjective/reader properties and unknown labels still need a clear kind.
        if kind in ENTITY_KINDS and change.get('property') in STATE_PROPERTIES and change.get('entity_type') in (None, '', kind):
            change.update(kind='world', entity_type=kind)
            adjustments.append({'path':path + '.kind', 'from':kind, 'to':'world', 'entity_type':kind})
        if change.get('kind') not in KINDS:
            invalid(path + '.kind', path + '.kind 应使用 world（正文事实）、belief（人物信念）或 reader（读者披露）；人物、地点和势力类型填写在 entity_type。', KINDS, kind)
    changes[:] = normalized
    return adjustments
