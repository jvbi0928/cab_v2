"""Negative evidence controls; no model or native solver is invoked here."""
import hashlib
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import immutable_json
from tools.report_shell_expansion import audit_case,authored_candidate


def test_unrun_and_running_are_not_success(tmpdir):
    batch=Path(str(tmpdir))
    assert audit_case(batch,'two_pins')['status']=='NOT_RUN'
    (batch/'runs/two_pins').mkdir(parents=True)
    row=audit_case(batch,'two_pins')
    assert row['status']=='RUNNING' and not row['success']


def test_error_before_scene_is_retained_with_exact_zero_cost(tmpdir):
    batch=Path(str(tmpdir)); root=batch/'runs/two_pins'; root.mkdir(parents=True)
    immutable_json(root/'pipeline_error.json',{'status':'ERROR','error':'synthetic blocked preflight',
        'proposal_budget':{'totals':{'calls':0,'tokens':0}},'execution_budget':{'totals':{'tokens':0}}})
    row=audit_case(batch,'two_pins')
    assert row['status']=='ERROR' and row['reason']=='synthetic blocked preflight'
    assert not row['success'] and row['tokens']['exact_total_tokens']==0


def candidate_fixture(tmpdir):
    root=Path(str(tmpdir)); scene=root/'construction/scene_run'; scene.mkdir(parents=True)
    (root/'construction/responses').mkdir(); (scene/'events').mkdir()
    proposal={'type':'construction','files':{'config':'{"mode":"static"}\n','driver':'# synthetic\n'},
              'mapping':{'synthetic':True},'capabilities':{'synthetic':True}}
    files={}
    for key,value in proposal['files'].items():
        path=root/(key+'.txt'); path.write_text(value)
        files[key]={'path':str(path),'category':'config' if key=='config' else 'source'}
    candidate={'input_files':files,'mapping':proposal['mapping'],'capabilities':proposal['capabilities']}
    record={'candidate':candidate,'candidate_input_fingerprint':{
        key:{'sha256':hashlib.sha256(value.encode()).hexdigest()} for key,value in proposal['files'].items()}}
    immutable_json(root/'construction/construction_record.json',record)
    immutable_json(root/'construction/responses/1.json',proposal)
    immutable_json(scene/'mapping_plan.json',proposal['mapping']); immutable_json(scene/'capabilities.json',proposal['capabilities'])
    return root,scene,proposal


def test_model_files_and_mapping_provenance(tmpdir):
    root,scene,p=candidate_fixture(tmpdir)
    assert authored_candidate(root,scene,[p])['verified']
    (root/'config.txt').write_text('{"mode":"free_dynamics"}\n')
    with pytest.raises(ValueError,match='outside original response'): authored_candidate(root,scene,[p])


def test_saved_response_without_model_origin_is_rejected(tmpdir):
    root,scene,p=candidate_fixture(tmpdir)
    with pytest.raises(ValueError,match='differs from model'): authored_candidate(root,scene,[])


def test_native_preview_cannot_render_unaccepted_case(tmpdir):
    from tools.render_shell_expansion import frames_from_audit
    from clothbenchagent.contracts.scene_package import file_digest
    root=Path(str(tmpdir)); immutable_json(root/'batch_plan.json',{'synthetic':True})
    immutable_json(root/'expansion_audit.json',{'batch_plan_sha256':file_digest(root/'batch_plan.json'),
        'cases':[{'case_id':'two_pins','success':False}]})
    with pytest.raises(ValueError,match='successful fully audited'): frames_from_audit(root,'two_pins')


def test_analytic_algorithm_participates_in_generic_checker_identity(monkeypatch):
    from clothbenchagent.scene_verifier import versioning
    monkeypatch.setattr(versioning,'file_digest',lambda p:'a'*64)
    first=versioning.checker_code_digest()
    monkeypatch.setattr(versioning,'file_digest',lambda p:'b'*64 if p.name=='analytic_surface.py' else 'a'*64)
    assert versioning.checker_code_digest()!=first


def test_source_snapshot_is_immutable_and_detects_source_drift(monkeypatch,tmpdir):
    from tools import archive_shell_expansion_sources as mod
    from clothbenchagent.contracts.scene_package import file_digest
    root=Path(str(tmpdir)); source=root/'repository'; source.mkdir()
    (source/'module.py').write_text('# original\n'); monkeypatch.setattr(mod,'ROOT',source)
    batch=root/'batch'; batch.mkdir()
    immutable_json(batch/'batch_plan.json',{'source_files':{'module.py':file_digest(source/'module.py')}})
    mod.archive(batch)
    assert (batch/'source_snapshot/files/module.py').read_text()=='# original\n'
    with pytest.raises(ValueError,match='never overwrite'): mod.archive(batch)
    second=root/'second'; second.mkdir()
    immutable_json(second/'batch_plan.json',{'source_files':{'module.py':file_digest(source/'module.py')}})
    (source/'module.py').write_text('# revised\n')
    with pytest.raises(ValueError,match='already differs'): mod.archive(second)
    assert not (second/'source_snapshot').exists()


def test_preview_material_lookup_is_independent_of_blender_language():
    from types import SimpleNamespace
    from tools.render_shell_expansion import principled_shader
    shader=SimpleNamespace(name='原理化 BSDF',type='BSDF_PRINCIPLED')
    material=SimpleNamespace(node_tree=SimpleNamespace(nodes=[
        SimpleNamespace(name='材质输出',type='OUTPUT_MATERIAL'),shader]))
    assert principled_shader(material) is shader
    material.node_tree.nodes.append(SimpleNamespace(name='other',type='BSDF_PRINCIPLED'))
    with pytest.raises(ValueError,match='exactly one'): principled_shader(material)
