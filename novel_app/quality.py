"""Per-chapter length targets and editorial requirements."""
from .logic import count_chars, digest


def chapter_quality(state, draft):
    plan = next((p for p in state.get('plans', []) if p['id'] == draft.get('plan_id')), {})
    target = int(draft.get('target_chars') or plan.get('target_chars') or state['contract'].get('chapter_target', 2600))
    target = max(1, min(100000, target))
    enabled = not state['contract'].get('demo', False)
    policy = state['contract'].get('quality_policy', {})
    return {'target_chars': target, 'chars': count_chars(draft.get('text', '')), 'remaining_chars': max(0, target - count_chars(draft.get('text', ''))), 'enforce_length': policy.get('enforce_length', enabled), 'require_model_review': policy.get('model_review', enabled), 'max_rewrites': max(0, min(5, int(policy.get('max_rewrites', 2))))}


def draft_signature(draft):
    return digest({k: draft.get(k) for k in ('title', 'text', 'target_chars', 'pov', 'volume_id', 'unit_id', 'world_start', 'world_end', 'goal', 'scenes')})
