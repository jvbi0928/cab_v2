import copy

import pytest

from clothbenchagent.capability_graph.operations import check_source_ref, profile_source_anchors
from clothbenchagent.contracts.scene_package import file_digest
from tests.test_scene_package_pipeline import tmp_path


def evidence(root):
    native=root/'native'; native.mkdir()
    framework=root/'framework'; framework.mkdir()
    source=framework/'bridge.py'; source.write_text('def actual_consumer():\n    pass\n')
    pinned=dict(root='framework',path='bridge.py',sha256=file_digest(source),symbol='def actual_consumer',line=1)
    context={'profile':{'source_refs':{'bridge':pinned}}}
    anchors=profile_source_anchors(context,{'framework':str(framework),'repository':str(native)})
    ref={k:v for k,v in pinned.items() if k!='root'};ref['profile_source_id']='bridge'
    return native,framework,ref,anchors


def test_exact_profile_anchor_resolves_without_widening_repository(tmp_path):
    native,framework,ref,anchors=evidence(tmp_path)
    check_source_ref(ref,native,anchors)
    with pytest.raises(ValueError,match='registered'):
        check_source_ref(ref,native)
    plain={k:v for k,v in ref.items() if k!='profile_source_id'}
    with pytest.raises(ValueError):
        check_source_ref(plain,native,anchors)
    assert profile_source_anchors(None,{'framework':str(framework)})=={}


@pytest.mark.parametrize('key,value',[('path','../framework/bridge.py'),('path','other.py'),
    ('sha256','0'*64),('line',2),('symbol','pass'),('profile_source_id','unregistered')])
def test_source_ref_cannot_retarget_registered_anchor(tmp_path,key,value):
    native,framework,ref,anchors=evidence(tmp_path)
    changed=dict(ref,**{key:value})
    with pytest.raises(ValueError,match='registered'):
        check_source_ref(changed,native,anchors)


def test_registered_source_is_rehashed_on_each_validation(tmp_path):
    native,framework,ref,anchors=evidence(tmp_path)
    (framework/'bridge.py').write_text('def actual_consumer():\n    return "changed"\n')
    with pytest.raises(ValueError,match='version changed'):
        check_source_ref(ref,native,anchors)
