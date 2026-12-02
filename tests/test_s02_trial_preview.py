"""New audit-schema/candidate labels; synthetic only."""
import json
import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_shell_trial_preview import prepared
from clothbenchagent.contracts.scene_package import file_digest
from tools.render_cipc_shell_trial import trial_frames


@pytest.mark.parametrize('fault',[None,'result','authority','missing_source','legacy_mislabel','unknown_scene'])
@pytest.mark.parametrize('candidate',['S02','S03'])
def test_preview_candidate_label_is_bound_not_a_free_caption(tmp_path,fault,candidate):
    root,path=prepared(tmp_path)
    audit=json.loads(path.read_text()); result_path=root/'result.json'
    result=json.loads(result_path.read_text()); result['candidate_id']=candidate if fault!='result' else 'S01'
    result_path.write_text(json.dumps(result))
    authority=root/'authority.json'; authority.write_text(json.dumps({'candidate_id':candidate if fault!='authority' else 'S01'}))
    audit.update(schema_version='shell-autonomous-development-audit-v2',candidate_id=candidate)
    audit['source_hashes'].update({'result.json':file_digest(result_path),'authority.json':file_digest(authority)})
    if fault=='missing_source': del audit['source_hashes']['authority.json']
    if fault=='legacy_mislabel': audit['schema_version']='s01-autonomous-development-audit-v1'
    if fault=='unknown_scene': audit['candidate_id']='S99'
    path.write_text(json.dumps(audit))
    if fault:
        with pytest.raises(ValueError): trial_frames(root,path)
    else:
        frames,provenance=trial_frames(root,path)
        assert provenance['candidate_id']==candidate and len(frames)==4
        frames,_=trial_frames(root,path,all_frames=True)
        assert len(frames)==31 and [f[0] for f in frames]==list(range(31))
