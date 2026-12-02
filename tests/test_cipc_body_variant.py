import json
from pathlib import Path

import pytest

from clothbenchagent.cipc_body_variant import create, verify, write_surface
from clothbenchagent.contracts.scene_package import file_digest


def bundle(tmpdir):
    root = Path(str(tmpdir)); repo = root/'repo'; frames = repo/'Projects/FEMShell/input/Rumba_Dancing'
    frames.mkdir(parents=True)
    body = dict(vertices=[[0.,0.,0.],[1.,0.,0.],[0.,1.,0.],
                          [0.,0.,2.],[1.,0.,2.],[0.,1.,2.]], faces=[[0,1,2],[3,4,5]])
    bp = root/'parent.obj'; write_surface(bp, body)
    for i in range(2):
        write_surface(frames/('shell%d.obj'%i), dict(vertices=[[x+i*.01,z+.75,-y] for x,y,z in body['vertices']], faces=body['faces']))
    out = root/'derived'
    create(repo,bp,file_digest(bp),[3],['Rumba_Dancing'],2,out)
    return out, repo, bp


def test_actual_roundtrip_and_every_pose_use_exact_projection(tmpdir):
    out,repo,_=bundle(tmpdir)
    result=verify(out/'body_motion_bundle.json',out/'body.obj','Rumba_Dancing',2,repo)
    assert result['mapping_verified'] and result['removed_vertices']==3 and result['retained_vertices']==3
    assert len(result['paths'])==2


@pytest.mark.parametrize('fault',['mapping','frame_id','derived_coordinate','derived_topology','source_pose',
                                  'body_coordinate','metadata','retarget_claim','redirect','sequence','count',
                                  'source_redirect'])
def test_false_bundle_claims_fail_closed(tmpdir,fault):
    out,repo,_=bundle(tmpdir); path=out/'body_motion_bundle.json'; r=json.loads(path.read_text())
    sequence='Rumba_Dancing'; count=2
    if fault=='mapping': r['new_to_source_vertices'][0]=1
    elif fault=='frame_id': r['sequences'][sequence][1]['source_frame']=3
    elif fault in ('derived_coordinate','derived_topology','body_coordinate','source_pose'):
        record=(r['body'] if fault=='body_coordinate' else r['sequences'][sequence][1]['source' if fault=='source_pose' else 'derived'])
        asset=Path(record['path']); text=asset.read_text()
        if fault=='derived_topology': text=text.replace('f 1 2 3','f 2 1 3')
        else:
            lines=text.splitlines(); i=next(i for i,s in enumerate(lines) if s.startswith('v '))
            parts=lines[i].split();parts[1]=str(float(parts[1])+.2);lines[i]=' '.join(parts);text='\n'.join(lines)+'\n'
        asset.write_text(text);record['sha256']=file_digest(asset)
    elif fault=='metadata': r['vertices']=999
    elif fault=='retarget_claim': r['motion_retargeted']=True
    elif fault=='redirect':
        asset=out/'copy.obj'; asset.write_text((out/'body.obj').read_text());r['body']['path']=str(asset)
    elif fault=='sequence': sequence='Kick'
    elif fault=='count': count=3
    elif fault=='source_redirect':
        record=r['sequences'][sequence][1]['source']
        asset=out/'forged_source.obj'; asset.write_bytes(Path(record['path']).read_bytes())
        record['path']=str(asset)  # Identical bytes and hash are still the wrong native source.
    path.write_text(json.dumps(r))
    with pytest.raises(ValueError): verify(path,out/'body.obj',sequence,count,repo)


def test_native_repository_is_caller_authority(tmpdir):
    out,repo,_=bundle(tmpdir)
    with pytest.raises(ValueError,match='configured native sequence'):
        verify(out/'body_motion_bundle.json',out/'body.obj','Rumba_Dancing',2,repo.parent/'wrong_repo')


def test_reference_bundle_binding(tmpdir):
    from tools.run_garment_initialization import checked_body_bundle
    out,_,_=bundle(tmpdir); path=out/'body_motion_bundle.json'
    base=dict(body_variant_bundle=dict(path=str(path),sha256=file_digest(path)))
    assert checked_body_bundle(base,str(path),'observer')==path
    assert checked_body_bundle({},None,None) is None
    with pytest.raises(ValueError,match='requires'):
        checked_body_bundle(base,str(path),None)
    with pytest.raises(ValueError,match='bound together'):
        checked_body_bundle({},str(path),'observer')
    with pytest.raises(ValueError,match='bound together'):
        checked_body_bundle(base,None,'observer')
    other=out/'copy.json'; other.write_bytes(path.read_bytes())
    with pytest.raises(ValueError,match='differs'):
        checked_body_bundle(base,str(other),'observer')
    path.write_text(path.read_text()+'\n')
    with pytest.raises(ValueError,match='changed'):
        checked_body_bundle(base,str(path),'observer')


def test_bundle_without_observer_fails_before_reading_reference():
    from types import SimpleNamespace
    from tools.run_garment_initialization import run
    args=SimpleNamespace(body_motion_bundle='bundle.json',observer_build=None,reference_request='missing')
    with pytest.raises(ValueError,match='requires'):
        run(args)


def test_wrong_parent_hash_does_not_create_candidate(tmpdir):
    out,repo,bp=bundle(tmpdir); target=out.parent/'rejected'
    with pytest.raises(ValueError,match='identity'):
        create(repo,bp,'0'*64,[3],['Rumba_Dancing'],2,target)
    assert not target.exists()


@pytest.mark.parametrize('accuracy',['strict-v1','balanced-v2','absolute-5mm-v3'])
def test_dynamics_requires_explicit_bundle_and_preserves_parent_threshold(tmpdir,accuracy):
    from clothbenchagent.garment_dynamics import motion_manifest, motion_targets
    out,repo,bp=bundle(tmpdir)
    original=motion_manifest(repo,bp,'Rumba_Dancing',2,accuracy_policy=accuracy)
    with pytest.raises(ValueError,match='topology'):
        motion_manifest(repo,out/'body.obj','Rumba_Dancing',2)
    derived=motion_manifest(repo,out/'body.obj','Rumba_Dancing',2,out/'body_motion_bundle.json',accuracy_policy=accuracy)
    assert derived['body_nodes']==3 and original['body_nodes']==6
    assert derived['body_max_error_m']==original['body_max_error_m']
    assert derived['body_variant']['mapping_verified'] is True
    targets=motion_targets(derived['frames'][1],5)
    parent=motion_targets(original['frames'][1],5)
    assert targets=={i:parent[i] for i in (5,6,7)}
