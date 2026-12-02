import copy
from pathlib import Path
import pytest
from clothbenchagent.garment_library import design_for, audit_pattern, canonical_pattern
from clothbenchagent.cipc_garment_assets import read_native_obj, inspect_bundle


def test_design_does_not_mutate_or_accept_arbitrary_class():
    base={'meta':{k:dict(v=None,type='select_null',range=[None,'Shirt']) for k in ('upper','wb','bottom')},
          'shirt':{'width':dict(v=1.05,type='float',range=[1,1.3])}}
    old=copy.deepcopy(base)
    assert design_for(base,'tshirt',{'shirt.width':1.2})['shirt']['width']['v']==1.2
    assert base==old
    for overrides in ({'meta.upper':'Shirt'},{'shirt.width':2},{'shirt.width':True},{'shirt.width':float('nan')},{'unknown':1}):
        with pytest.raises(ValueError):design_for(base,'tshirt',overrides)


def pattern():
    panel=dict(vertices=[[0,0],[10,0],[0,10]],rotation=[0,0,0],translation=[0,0,0],
               edges=[dict(endpoints=[0,1]),dict(endpoints=[1,2]),dict(endpoints=[2,0])])
    return dict(properties={'units_in_meter':100},pattern=dict(panels={'a':panel,'b':copy.deepcopy(panel)},
                stitches=[[dict(panel='a',edge=0),dict(panel='b',edge=1)]]))


def test_pattern_seam_identity_and_units():
    p=pattern(); assert audit_pattern(p)==dict(panels=2,edges=6,curved_edges=0,seam_pairs=1,unstitched_edges=4)
    p['pattern']['stitches']*=2
    with pytest.raises(ValueError,match='multiply'):audit_pattern(p)
    p=pattern();p['properties']['units_in_meter']=1
    with pytest.raises(ValueError,match='centimetre'):audit_pattern(p)
    p=pattern();p['pattern']['panels']['a']['edges'][0]['endpoints']=[0,2]
    with pytest.raises(ValueError,match='loop'):audit_pattern(p)


def test_canonicalization_preserves_curve_and_seam_direction():
    p=pattern();p['pattern']['stitches'].append([dict(panel='b',edge=2),dict(panel='a',edge=1),'right_wrong'])
    p['pattern']['panels']['a']['edges'][0]['curvature']={'type':'quadratic','params':[[.5,.2]]}
    q=copy.deepcopy(p);q['pattern']['stitches'].reverse();q['pattern']['panel_order']=['b','a']
    assert canonical_pattern(q)==canonical_pattern(p)
    assert canonical_pattern(q)['pattern']['panels']['a']['edges'][0]==p['pattern']['panels']['a']['edges'][0]
    assert p['pattern']['stitches'][1] in canonical_pattern(q)['pattern']['stitches']


@pytest.mark.parametrize('curve',[
    {'type':'quadratic','params':[[.5,float('nan')]]},
    {'type':'cubic','params':[[.5,.2]]},
    {'type':'circle','params':[-1,0,1]},
    {'type':'unregistered','params':[]}])
def test_reject_malformed_curve(curve):
    p=pattern();p['pattern']['panels']['a']['edges'][0]['curvature']=curve
    with pytest.raises(ValueError):audit_pattern(p)


def test_native_stage_requires_uv_identity_and_zero_based_stitch(tmpdir):
    path=Path(str(tmpdir))/'stage.obj'
    text='v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0 1\nf 1/1 2/2 3/3\nstitch 0 1 2 0.5\n'
    path.write_text(text)
    assert read_native_obj(path,True)['stitches']==[([0,1,2],.5)]
    for bad in (text.replace('3/3','3/2'),text.replace('0 1 2 0.5','0 1 3 0.5'),text.replace('0.5','1.5'),text.replace('vt 0 1','vt 2 0')):
        path.write_text(bad)
        with pytest.raises(ValueError):read_native_obj(path,True)


def bundle(tmpdir):
    repo=Path(str(tmpdir));base=repo/'Projects/FEMShell/input'
    (base/'dress_knife').mkdir(parents=True);(base/'Kick').mkdir()
    stage='v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0 1\nf 1/1 2/2 3/3\nstitch 0 1 2 0.5\n'
    (base/'dress_knife/stage.obj').write_text(stage)
    (base/'wm2_15k.obj').write_text('v 0 0 0\nv 1 0 0\nv 0 0 1\nf 1 2 3\n')
    (base/'dress_knife/drape.obj').write_text('v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\nf 4 5 6\n')
    (base/'Kick/shell0.obj').write_text('v 0 .75 0\nv 1 .75 0\nv 0 1.75 0\nf 1 2 3\n')
    return repo,base


def test_native_bundle_clock_and_length(tmpdir):
    repo,base=bundle(tmpdir)
    report=inspect_bundle(repo,'dress_knife','Kick',1)
    assert report['frames'][0]['native_step']==1 and report['frames'][0]['source_frame']==0
    assert report['garment_vertices']==3 and report['body_vertices']==3
    with pytest.raises(ValueError,match='sequence'):inspect_bundle(repo,'dress_knife','Kick',2)
    (base/'Kick/shell2.obj').write_text((base/'Kick/shell0.obj').read_text())
    with pytest.raises(ValueError,match='sequence'):inspect_bundle(repo,'dress_knife','Kick',1)


def test_native_bundle_rejects_same_count_wrong_identity(tmpdir):
    repo,base=bundle(tmpdir)
    p=base/'Kick/shell0.obj';p.write_text(p.read_text().replace('f 1 2 3','f 1 3 2'))
    with pytest.raises(ValueError,match='identity'):inspect_bundle(repo,'dress_knife','Kick',1)


def test_native_bundle_rejects_wrong_pose_and_composite_drape(tmpdir):
    repo,base=bundle(tmpdir)
    p=base/'Kick/shell0.obj';old=p.read_text();p.write_text(old.replace('1.75','2.75'))
    with pytest.raises(ValueError,match='frame zero'):inspect_bundle(repo,'dress_knife','Kick',1)
    p.write_text(old);p=base/'dress_knife/drape.obj';p.write_text(p.read_text().replace('f 4 5 6','f 4 6 5'))
    with pytest.raises(ValueError,match='drape'):inspect_bundle(repo,'dress_knife','Kick',1)


def test_export_diagnostic_never_upgrades_timeout_to_acceptance(tmpdir):
    from clothbenchagent.contracts.scene_package import immutable_json,file_digest
    from tools.audit_cipc_garment_exports import audit
    repo,base=bundle(tmpdir);root=repo/'run';(root/'native').mkdir(parents=True)
    preflight=inspect_bundle(repo,'dress_knife','Kick',1)
    immutable_json(root/'preflight.json',preflight)
    source=base/'dress_knife/drape.obj'
    immutable_json(root/'request.json',dict(inputs={str(source):file_digest(source)}))
    immutable_json(root/'execution.json',dict(returncode=None,timed_out=True,inputs_unchanged=True))
    empty=audit(root)
    assert empty['body_max_coordinate_error_m'] is None and empty['native_seconds_available'] is None
    assert empty['frames']==[] and empty['physics_accepted'] is False
    (root/'native/shell0.obj').write_text(source.read_text())
    (root/'native/shell1.obj').write_text(source.read_text())
    report=audit(root)
    assert report['completed_exported_steps']==1 and not report['execution_complete']
    assert report['physics_accepted'] is False
    (root/'native/shell1.obj').write_text('v 0 0 0\nf 1 2 3\n')
    report=audit(root)
    assert report['completed_exported_steps']==0 and report['invalid_exports']
