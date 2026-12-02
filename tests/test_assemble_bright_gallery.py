import json
from pathlib import Path
import pytest
from PIL import Image
from clothbenchagent.contracts.scene_package import file_digest
from tools.publish_gallery_bright import review
from tools.assemble_bright_gallery import assemble,audit,scene_page


@pytest.fixture
def tmp_path(tmpdir): return Path(str(tmpdir))


def collection(root,cids,static=False):
    root.mkdir(); entries=[]
    for cid in cids:
        study=root/('native_'+cid); study.mkdir()
        (study/'plan.json').write_text('{}'); (study/'result.json').write_text('{"status":"PASS"}'); (study/'raw.jsonl').write_text('synthetic unit fixture, not simulation')
        entries.append({'candidate_id':cid,'name':'test '+cid,'study':str(study),'native_plan_sha256':file_digest(study/'plan.json')})
    (root/'collection_plan.json').write_text(json.dumps({'entries':entries,'profile':{}}))
    for entry in entries:
        cid=entry['candidate_id']; study=Path(entry['study'])
        folders=[(cid,'main')]+([('S02_static','static_companion')] if cid=='S02' and static else [])
        for name,variant in folders:
            folder=root/name; folder.mkdir(); images=[]
            for name,step in [('hero',60),('frame_0000',0),('frame_0020',20),('frame_0040',40),('frame_0060',60)]:
                path=folder/(name+'.png'); Image.new('RGB',(8,8),(230,240,250)).save(str(path))
                images.append({'path':path.name,'step':step,'time_s':step*.02,'sha256':file_digest(path)})
            manifest={'schema':'bright-native-stills-v1','candidate_id':cid,'variant':variant,'pilot_only':False,
                'collection_plan_sha256':file_digest(root/'collection_plan.json'),'profile':{},'images':images,
                'geometry_modifiers':[],'smooth_shading':False,'interpolation':False,'model_calls':0,'formal_ready':False,'agent_closed_loop_success':False,
                'provenance':{'source':str(study/'raw.jsonl'),'source_sha256':file_digest(study/'raw.jsonl'),
                    'result_path':str(study/'result.json'),'result_sha256':file_digest(study/'result.json'),
                    'study_root':str(study),'plan_sha256':file_digest(study/'plan.json'),
                    'spec':{'candidate_id':cid,'steps':60,'duration':1.2}}}
            (folder/'render_manifest.json').write_text(json.dumps(manifest)); review(folder,'Synthetic layout unit test only')
    return root


def test_assembly_keeps_bytes_and_rejects_changed_companion(tmp_path,monkeypatch):
    import tools.assemble_bright_gallery as module
    monkeypatch.setattr(module,'ROOT',tmp_path)
    base=collection(tmp_path/'base',['S%02d'%i for i in range(1,25)],True)
    retry=collection(tmp_path/'retry',['S02']); output=tmp_path/'final'
    result=assemble(base,retry,output)
    assert result['native_stills']==125 and result['scenes']==24
    assert file_digest(output/'S02/hero.png')==file_digest(retry/'S02/hero.png')
    assert file_digest(output/'S01/hero.png')==file_digest(base/'S01/hero.png')
    assert Image.open(str(output/'S01-S24_overview.png')).size==(2400,3924)
    assert 'static/frame_0000.png' in (output/'S02/index.html').read_text()
    (base/'S02_static/hero.png').write_bytes(b'changed')
    with pytest.raises(ValueError): audit(output)


def test_incomplete_scene_list_never_creates_delivery(tmp_path,monkeypatch):
    import tools.assemble_bright_gallery as module
    monkeypatch.setattr(module,'ROOT',tmp_path)
    base=collection(tmp_path/'base',['S01']); retry=collection(tmp_path/'retry',['S02'])
    output=tmp_path/'final'
    with pytest.raises(ValueError): assemble(base,retry,output)
    assert not output.exists()


def test_html_preserves_license_and_labels_without_css_format_errors():
    images=[{'path':'hero.png','step':60,'time_s':1.2}]+[{'path':'f%d.png'%i,'step':i,'time_s':i*.02} for i in (0,20,40,60)]
    text=scene_page('S21','name <unsafe>',images,licensed=True)
    assert '&lt;unsafe&gt;' in text and 'Narain' in text and 'LICENSE_ARCSim.txt' in text
    assert 'body{font:' in text and '论文正式' in text
