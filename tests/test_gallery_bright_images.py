import copy
import json
from pathlib import Path
import pytest
from clothbenchagent.contracts.scene_package import file_digest
from tools.gallery_bright_sources import PROFILE,sample_steps
from tools.publish_gallery_bright import verify_images,review


@pytest.fixture
def tmp_path(tmpdir): return Path(str(tmpdir))


def test_bright_profile_does_not_raise_world_lighting_or_smooth_geometry():
    assert PROFILE['lighting_world_rgba']==[.88,.91,.97,1]
    assert PROFILE['lighting_world_strength']==.65
    assert PROFILE['camera_background_strength']>PROFILE['lighting_world_strength']
    assert PROFILE['resolution_px']==1600 and PROFILE['samples']==64
    assert not PROFILE['geometry_modifiers'] and not PROFILE['smooth_shading'] and not PROFILE['interpolation']


@pytest.mark.parametrize('cid,last', [('S01',100),('S02',100),('S02',200),('S03',30),('S04',50),('S17',60),('S24',60)])
def test_sampling_has_four_unique_native_steps_with_start_and_end(cid,last):
    steps=sample_steps(cid,last)
    assert len(steps)==len(set(steps))==4 and sorted(steps)==steps and steps[0]==0 and steps[-1]==last


def fixture(root):
    folder=root/'S05'; folder.mkdir(); study=root/'study'; study.mkdir()
    (study/'raw.jsonl').write_text('native fixture'); (study/'result.json').write_text('{"status":"PASS"}')
    (study/'plan.json').write_text('{"spec":{}}')
    plan={'profile':PROFILE,'entries':[{'candidate_id':'S05','study':str(study),'native_plan_sha256':file_digest(study/'plan.json')}]}
    (root/'collection_plan.json').write_text(json.dumps(plan))
    images=[]
    for name,step in [('hero',60),('frame_0000',0),('frame_0020',20),('frame_0040',40),('frame_0060',60)]:
        path=folder/(name+'.png'); path.write_bytes(name.encode())
        images.append({'path':path.name,'sha256':file_digest(path),'step':step,'time_s':step*.02})
    source={'source':str(study/'raw.jsonl'),'source_sha256':file_digest(study/'raw.jsonl'),
        'result_path':str(study/'result.json'),'result_sha256':file_digest(study/'result.json'),
        'study_root':str(study),'plan_sha256':file_digest(study/'plan.json'),
        'spec':{'candidate_id':'S05','steps':60,'duration':1.2}}
    manifest={'schema':'bright-native-stills-v1','candidate_id':'S05','variant':'main','pilot_only':False,
        'geometry_modifiers':[],'smooth_shading':False,'interpolation':False,'model_calls':0,'formal_ready':False,
        'agent_closed_loop_success':False,'collection_plan_sha256':file_digest(root/'collection_plan.json'),
        'images':images,'provenance':source,'profile':PROFILE}
    (folder/'render_manifest.json').write_text(json.dumps(manifest)); return folder,manifest


def test_review_binds_all_five_images_and_native_result(tmp_path):
    folder,_=fixture(tmp_path)
    review(folder,'test fixture review only')
    assert verify_images(folder,True)['candidate_id']=='S05'


@pytest.mark.parametrize('fault',['image','native','result','plan','pilot','formal','smooth','time','identity','profile','duplicate','review'])
def test_presentation_changes_are_not_silently_accepted(tmp_path,fault):
    folder,m=fixture(tmp_path)
    if fault in ('image','native','result','plan'):
        path={'image':folder/'hero.png','native':tmp_path/'study/raw.jsonl','result':tmp_path/'study/result.json','plan':tmp_path/'study/plan.json'}[fault]
        path.write_text('changed')
    elif fault=='review':
        with pytest.raises((ValueError,OSError)): verify_images(folder,True)
        return
    else:
        if fault=='pilot': m['pilot_only']=True
        if fault=='formal': m['formal_ready']=True
        if fault=='smooth': m['smooth_shading']=True
        if fault=='time': m['images'][1]['time_s']=.1
        if fault=='identity': m['candidate_id']='S06'
        if fault=='profile': m['profile']=dict(PROFILE,lighting_world_strength=9)
        if fault=='duplicate': m['images'][2]=copy.deepcopy(m['images'][1])
        (folder/'render_manifest.json').write_text(json.dumps(m))
    with pytest.raises((ValueError,KeyError,StopIteration)): verify_images(folder)
