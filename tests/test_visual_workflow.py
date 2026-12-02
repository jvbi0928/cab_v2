"""Synthetic process + actual renderer tests, not native cloth experiments."""
import copy
import json
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.scene_verifier.session import SceneSession
from clothbenchagent.scene_verifier.visual_workflow import validate_plan, triggered
from tests.test_scene_package_pipeline import tmp_path, session_fixture, instance_fixture, status


def policy():
    return {'schema_version': 'auxiliary-visual-plan-v1', 'max_render_seconds': 20,
            'rules': [{'rule_id': 'initial_alignment', 'check_ids': ['alignment'], 'trigger': 'scheduled',
                       'stage': 'loaded', 'times_seconds': [0], 'roles': ['cloth'],
                       'cameras': [{'elevation_degrees': 60, 'azimuth_degrees': 30, 'dpi': 40}]}]}


def session(tmp_path, offset=0, geometry=True):
    base = session_fixture(tmp_path, offset=offset, skill_mode='off')
    if geometry:
        path = Path(base.files['driver']['path'])
        text = path.read_text().replace('        count = config.get', '''        rows.append(dict(kind="vertex_positions", subjects=["cloth-runtime"], time=t, time_unit="s", unit="m",
                         value={"0":[0,0,0], "1":[1,0,0], "2":[0,1,0]}, component_complete=True))
        rows.append(dict(kind="mesh_topology", subjects=["cloth-runtime"], time=t, time_unit="s", unit="1",
                         value={"complete":True, "faces":[[0,1,2]], "tets":[]}))
        count = config.get''')
        path.write_text(text)
        for cap in base.capabilities['capabilities']:
            cap['source_refs'][0]['sha256'] = file_digest(path)
    plan = dict(base.plan, visual_auxiliary=policy())
    return SceneSession(tmp_path/'visual_run', base.instance, base.files, base.mapping_definition,
                        base.capabilities, plan, base.repository_root, skill_mode='off')


def reviewer(conflict=None, invisible=None):
    def respond(context):
        assert context['request']['authority'] == 'auxiliary_only_no_PASS'
        manifest = json.loads((Path(context['image_root'])/'render_manifest.json').read_text())
        frame = manifest['frames'][0]
        return [{'check_id': 'alignment', 'objects': ['cloth-runtime'], 'frame_path': frame['path'],
                 'time_seconds': frame['time_seconds'], 'visible_observation': 'Synthetic visible triangle',
                 'invisible_parts': invisible or [], 'conflict': conflict, 'confidence': 1, 'status': 'PASS'}]
    return respond


def test_rendered_without_reviewer_is_not_claimed_as_reviewed(tmp_path):
    owner = session(tmp_path)
    result = owner.run()
    assert result['status'] == 'ACCEPTED'
    assert result['visual_reviews'][0]['status'] == 'RENDERED_NOT_REVIEWED'
    assert result['agent_calls'] == 0 and result['solver_executions'] == 3
    assert result['render_seconds'] > 0 and result['repair_attempts'] == 0


def test_visible_conflict_with_numeric_pass_stays_unresolved(tmp_path):
    owner = session(tmp_path)
    result = owner.run(visual_provider=reviewer('identity'))
    assert result['status'] == 'UNAVAILABLE'
    assert status(owner.reports[-1], 'alignment') == 'UNAVAILABLE'
    row = next(r for r in owner.reports[-1]['checks'] if r['check_id'] == 'alignment')
    assert row['numerical_status'] == 'PASS'
    assert result['agent_calls'] == 1 and result['solver_executions'] == 1
    assert result['repair_attempts'] == 0
    assert 'status' not in result['visual_reviews'][0]['findings'][0]


def test_visual_cannot_override_numerical_fail(tmp_path):
    owner = session(tmp_path, offset=1)
    result = owner.run(visual_provider=reviewer())
    assert result['status'] == 'FAIL'
    assert status(owner.reports[-1], 'alignment') == 'FAIL'


def test_occlusion_does_not_reject_independently_sufficient_evidence(tmp_path):
    result = session(tmp_path).run(visual_provider=reviewer(invisible=['ball behind cloth']))
    assert result['status'] == 'ACCEPTED'
    assert result['visual_reviews'][0]['findings'][0]['visual_status'] == 'UNAVAILABLE'


def test_missing_geometry_does_not_invent_a_frame_or_call_a_model(tmp_path):
    result = session(tmp_path, geometry=False).run(visual_provider=lambda _: pytest.fail('must not review absent image'))
    assert result['status'] == 'ACCEPTED'
    assert result['visual_reviews'][0]['status'] == 'UNAVAILABLE'
    assert not result['visual_reviews'][0]['findings'] and result['agent_calls'] == 0


def test_wrong_frame_is_rejected_and_no_repeat_vote(tmp_path):
    owner = session(tmp_path)
    def wrong(context):
        values = reviewer('geometry')(context)
        values[0]['time_seconds'] = 9
        return values
    result = owner.run(visual_provider=wrong)
    assert result['status'] == 'ACCEPTED'
    assert result['visual_reviews'][0]['status'] == 'UNAVAILABLE'
    assert result['agent_calls'] == 1


def test_image_tamper_revokes_permit(tmp_path):
    owner = session(tmp_path)
    owner._visual_provider = reviewer()
    report = owner.evaluate_stage('loaded')
    assert report['summary']['stage_pass'] and owner.has_permit('loaded')
    image = next((owner.root/'visuals').rglob('*.png'))
    image.write_bytes(b'changed')
    assert not owner.has_permit('loaded')


@pytest.mark.parametrize('mutation', ['time', 'camera', 'subject', 'trigger', 'stage', 'extra'])
def test_unfrozen_or_invalid_visual_requests_rejected(mutation):
    plan = policy()
    rule = plan['rules'][0]
    if mutation == 'time': rule['times_seconds'] = [.1]
    if mutation == 'camera': rule['cameras'][0]['dpi'] = 10000
    if mutation == 'subject': rule['roles'] = ['unbound']
    if mutation == 'trigger': rule['trigger'] = 'best_looking'
    if mutation == 'stage': rule['stage'] = 'formal'
    if mutation == 'extra': rule['command'] = ['arbitrary']
    with pytest.raises(ValueError):
        validate_plan(plan, instance_fixture())


def test_trigger_is_numeric_status_driven_not_appearance():
    rule = policy()['rules'][0]
    rule['trigger'] = 'evidence_gap'
    report = {'summary': {'stage': 'loaded'}, 'checks': [{'check_id': 'alignment', 'status': 'PASS', 'reason': 'predicate_satisfied'}]}
    assert not triggered(rule, report)
    report['checks'][0]['status'] = 'UNAVAILABLE'
    assert triggered(rule, report)
