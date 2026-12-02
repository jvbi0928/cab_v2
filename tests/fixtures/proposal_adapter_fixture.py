"""Synthetic subprocess adapter ONLY. No model or native-solver claims."""
import json
import os
from pathlib import Path
import sys
import time

context = json.loads(Path(os.environ['CBA_CONTEXT_PATH']).read_text())
action = context.get('fixture_action', 'echo')
if action == 'sleep':
    time.sleep(10)
if action == 'exit':
    sys.exit(17)
if action == 'partial_overrun':
    Path(os.environ['CBA_USAGE_PATH']).with_name('usage_checkpoint.json').write_text(json.dumps({
        'context_digest':os.environ['CBA_CONTEXT_DIGEST'],'input_tokens':150,'output_tokens':20,
        'source':'synthetic interrupted lower bound, not billed usage','complete':False}))
    sys.exit(17)
if action == 'malformed':
    Path(os.environ['CBA_PROPOSAL_PATH']).write_text('{invalid')
else:
    result = context.get('fixture_response', {'type': 'investigation', 'findings': 'synthetic fixture'})
    if action == 'isolation':
        result = {'private_read_denied': not Path(context['private_path']).exists(),
                  'skill_visible': Path('/skill/SKILL.md').exists(), 'context_write_denied': False}
        try:
            Path(os.environ['CBA_CONTEXT_PATH']).write_text('{}')
        except OSError:
            result['context_write_denied'] = True
        try:
            Path(context['authority_path']).write_text('tampered')
            result['authority_write_denied'] = False
        except OSError:
            result['authority_write_denied'] = True
    elif action == 'source_view':
        entry = context['source_view']['files']['config']
        result = {'content': Path(entry['view_path']).read_text(), 'write_denied': False,
                  'host_path_denied': not Path(entry['path']).exists()}
        try:
            Path(entry['view_path']).write_text('unauthorized')
        except OSError:
            result['write_denied'] = True
    elif action == 'compact_view':
        result = {'vertices':context['geometry']['vertices'],
            'owner_context_visible':Path(context['owner_context_path']).exists()}
    elif action == 'repair_offset_from_view':
        # Synthetic known-fault protocol: exercise the real context-delivery
        # and patch gates, not a claim of independent model diagnosis.
        view = context['source_view']['files']
        current = json.loads(Path(view['config']['view_path']).read_text())
        result = {'type': 'patch', 'candidate_digest': context['feedback']['candidate_digest'],
            'check_report_digest': context['feedback']['check_report_digest'],
            'selection_reason': 'synthetic fixture offset binding', 'alternatives': [],
            'check_ids': ['alignment'], 'cause': 'synthetic misplaced ball',
            'causal_argument': 'fixture config offset supplies observed X coordinate',
            'cause_evidence': [{'path': view['driver']['repository_relative'], 'sha256': view['driver']['sha256'], 'locator': 'position assignment'}],
            'expected_effect': 'zero X offset', 'recheck_ids': ['alignment'],
            'operations': [{'operation': 'json_field_replace', 'file_id': 'config', 'pointer': '/offset', 'before': current['offset'], 'after': 0}]}
        if context['skill_mode'] == 'on':
            result.update(procedure_id='mapping.world_transform', procedure_version='1.2')
    elif context.get('task_type') == 'production_recipe_repair':
        # A transparent recorded synthetic correction, not a model inference.
        result = context['previous_proposal']
        result['recipe'][0]['parameters']['size'][0] = 1
    Path(os.environ['CBA_PROPOSAL_PATH']).write_text(json.dumps(result))
if action != 'missing_usage':
    Path(os.environ['CBA_USAGE_PATH']).write_text(json.dumps({
        'context_digest': os.environ['CBA_CONTEXT_DIGEST'], 'input_tokens': 1,
        'output_tokens': 9999 if action == 'overrun' else 2, 'source': 'synthetic adapter fixture, not billed tokens'}))
