"""One stop condition shared by volume planning, queuing, saves and progress."""
from .chapter_segments import covered, positive


def configure_volume_goal(state, volume, config):
    config.update(volume_goal_mode='word_count', volume_target_chapters=None)
    total = volume.get('chapter_count_estimate')
    units = [u for u in state.get('units', []) if u.get('volume_id') == volume['id']]
    # A changed word target is an explicit custom scope. Otherwise a complete
    # chapter-range outline is authoritative: longer prose must not skip its ending.
    if (config['volume_target_chars'] == volume['target_chars'] and positive(total)
            and covered(units, total)):
        config.update(volume_goal_mode='chapter_plan', volume_target_chapters=total)


def volume_progress(state, config):
    volume = next((v for v in state['volumes'] if v['id'] == config.get('volume_id')), None)
    chapters = [c for c in state['chapters'] if c.get('volume_id') == config.get('volume_id')]
    chars = sum(c['chars'] for c in chapters)
    target = int(config.get('volume_target_chars') or (volume or {}).get('target_chars') or 0)
    total = config.get('volume_target_chapters')
    planned = config.get('volume_goal_mode') == 'chapter_plan' and positive(total)
    remaining = max(0, total - len(chapters)) if planned else None
    return {'volume_id': config.get('volume_id'), 'title': (volume or {}).get('title', ''),
            'chars': chars, 'target_chars': target, 'remaining_chars': max(0, target - chars),
            'chapters': len(chapters), 'target_chapters': total if planned else None,
            'remaining_chapters': remaining, 'completion_basis': 'chapter_plan' if planned else 'word_count',
            'complete': remaining == 0 if planned else chars >= target}


def is_volume_ending(config, progress, chapter_target):
    if config.get('writing_scope') not in ('volume', 'book'):
        return False
    if progress['completion_basis'] == 'chapter_plan':
        return progress['remaining_chapters'] == 1
    return progress['remaining_chars'] <= chapter_target
