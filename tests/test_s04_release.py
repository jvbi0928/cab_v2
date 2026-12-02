"""Synthetic protocol/API controls; native execution evidence lives in output."""
import copy
from types import SimpleNamespace
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.cipc_shell_driver import validate_config, release_trailing_region, selected_regions
from clothbenchagent.contracts.scene_package import file_digest, validate_scene_package
from clothbenchagent.contracts.strict_io import load
from tools.study_s04_release import s04_protocol, configurations
from tools.check_cipc_corner_regions import evaluate_checks
from tools.render_s04_release import preview_page, finish_preview
from clothbenchagent.contracts.scene_package import immutable_json


def config_fixture(tmp_path):
    mesh=tmp_path/'cloth.obj'
    mesh.write_text('v -0.5 1 -0.5\nv 0.5 1 -0.5\nv -0.5 1 0.5\nv 0.5 1 0.5\nf 1 3 2\nf 2 3 4\n')
    return configurations(mesh,file_digest(mesh))


@pytest.mark.parametrize('n',[20,80])
def test_s04_prospective_geometry_and_disjoint_temporal_support_windows(n):
    request,p,intent=s04_protocol('synthetic',n)
    assert validate_scene_package(p)['definition_valid']
    assert p['phases']['probe']['end']==.3 and p['phases']['formal']['start']==.32
    assert p['phases']['formal']['end']==1.
    geometry=next(c for c in p['checks'] if c['check_id']=='loaded_geometry')['parameters']['references'][0]
    assert len(geometry['vertices'])==(n+1)**2 and len(geometry['faces'])==2*n*n
    assert intent['checks']==p['checks'] and '{}x{}'.format(n,n) in request['original_text']
    regions=selected_regions(geometry['vertices'],[{'minimum':[x,0,0],'maximum':[x,1,1]} for x in (0,1)])
    for c in p['checks']:
        if c['predicate_id']=='boundary.selection':
            assert c['parameters']['vertex_ids']==(regions[0] if c['stage']=='formal' else sorted(regions[0]+regions[1]))
    assert set(p['sources'])=={'s04_release_protocol_20261009'}


def test_s04_native_configs_and_missing_constraint_evidence(tmp_path):
    for config in config_fixture(tmp_path).values(): validate_config(config)
    _,p,_=s04_protocol('synthetic',20)
    checks=evaluate_checks(p,[],['formal'])
    assert all(c['status']=='UNAVAILABLE' for c in checks)


@pytest.mark.parametrize('fault',[None,'no_release','early_release','wrong_side','missing_frame','missing_constraint'])
def test_temporal_membership_checks_do_not_follow_candidate_answers(fault):
    _,package,_=s04_protocol('synthetic',20)
    left=list(range(0,441,21)); right=[v+20 for v in left]; obs=[]; clock=0.
    for i in range(51):
        if i: clock+=.02
        if (fault=='missing_frame' and i==16) or fault=='missing_constraint': continue
        release=10 if fault=='early_release' else 100 if fault=='no_release' else 15
        selected=sorted(left+right) if i<=release else right if fault=='wrong_side' else left
        obs.append({'kind':'constraint','subjects':['cloth'],'time':clock,'time_unit':'s','unit':'1',
            'value':{'vertex_ids':selected,'constraint_type':'dirichlet','complete':True}})
    checks=evaluate_checks(package,obs,['loaded','probe','formal'])
    selected=[c['status'] for c in checks if c['check_id'].endswith('_support_schedule')]
    assert len(selected)==3
    if fault is None: assert selected==['PASS']*3
    elif fault in ('missing_frame','missing_constraint'): assert 'UNAVAILABLE' in selected and 'FAIL' not in selected
    else: assert 'FAIL' in selected


@pytest.mark.parametrize('field,value',[('after_step',True),('after_step',0),('after_step',60),
    ('after_step',15.0),('region_index',0),('region_index',True),('object_id','wrong')])
def test_v3_rejects_ambiguous_or_unsafe_release(tmp_path,field,value):
    config=config_fixture(tmp_path)['normal']; config['constraint_release'][field]=value
    with pytest.raises(ValueError): validate_config(config)


def test_old_profiles_cannot_silently_accept_release(tmp_path):
    config=config_fixture(tmp_path)['normal']; config['schema']='cipc-world-shell-regions-v2'
    with pytest.raises(ValueError): validate_config(config)


def native_stub(fault=None):
    sim=SimpleNamespace(t=.3,X=None,nodeAttr=None,DBC=None,DBCMotion=None,Elem=None,tet=None,
        elasticity=None,tetElasticity=None,bodyForce=None)
    state={'constraints':[[0,0,-.5,1,0],[1,1,.5,1,0]],
        'constraint_motions':[[0,1,0,0,0,0],[1,2,0,0,0,0]],'nodes':[{'id':0,'position':[-.5,1,0]}],'step':{'sequence':15}}
    if fault=='moving': state['constraint_motions'][1][2]=1
    if fault=='empty': state['constraint_motions'][1][0]=2
    def pop(*args):
        state['constraints'].pop()
        if fault!='stale_motion': state['constraint_motions'].pop()
        if fault=='teleport': state['nodes'][0]['position'][1]=2
        if fault=='retime': state['step']['sequence']+=1
    fem=SimpleNamespace(DiscreteShell=SimpleNamespace(CBA_Runtime_Snapshot=lambda *args:copy.deepcopy(state)),Pop_Back_Dirichlet=pop)
    return sim,fem


def test_release_calls_native_pop_and_records_actual_seam(tmp_path,monkeypatch):
    monkeypatch.setenv('CBA_RUN_ID','synthetic'); sim,fem=native_stub()
    release={'after_step':15,'object_id':'cloth','region_index':1}
    event=release_trailing_region(sim,fem,release,15,tmp_path)
    assert event['removed_vertex_ids']==[1]
    assert event['before']['constraints'][:1]==event['after']['constraints']
    assert load(tmp_path/'constraint_release.json')==event


@pytest.mark.parametrize('fault',['moving','empty','stale_motion','teleport','retime','wrong_step'])
def test_release_refuses_extra_native_changes_or_bad_group(tmp_path,monkeypatch,fault):
    monkeypatch.setenv('CBA_RUN_ID','synthetic'); sim,fem=native_stub(fault)
    with pytest.raises(ValueError):
        release_trailing_region(sim,fem,{'after_step':15},14 if fault=='wrong_step' else 15,tmp_path)
    assert not (tmp_path/'constraint_release.json').exists()


def test_s04_page_does_not_format_css_braces_or_hide_engineering_origin():
    page=preview_page(80)
    assert 'body{font:' in page and '80×80' in page and '12,800' in page and '6,561' in page
    assert '没有新增框架模型调用' in page and 's04_release_native.mp4' in page
    assert all('frame_{:04d}.png'.format(i) in page for i in (0,15,30,50))


@pytest.mark.parametrize('fault',[None,'frame','movie','source','renderer'])
def test_html_recovery_cannot_relabel_changed_render_artifacts(tmp_path,fault):
    # Explicit synthetic byte fixtures, not render or native simulation evidence.
    entries=[]
    for i in range(51):
        p=tmp_path/('frame_{:04d}.png'.format(i)); p.write_bytes(b'synthetic image hash fixture')
        entries.append({'path':p.name,'sha256':file_digest(p),'step':i,'time_s':i*.02})
    movie=tmp_path/'video.mp4'; movie.write_bytes(b'synthetic movie hash fixture')
    raw=tmp_path/'raw.jsonl'; raw.write_text('synthetic, not native evidence')
    renderer=tmp_path/'renderer_source.py'; renderer.write_text('# synthetic renderer identity\n')
    immutable_json(tmp_path/'render_manifest.json',{'candidate_id':'S04','frames':entries,
        'agent_closed_loop_success':False,'model_calls':0,'renderer_source_sha256':file_digest(renderer),
        'video':{'path':movie.name,'sha256':file_digest(movie),'frames':51,'interpolation':False},
        'provenance':{'segments':80,'source':str(raw),'source_sha256':file_digest(raw)}})
    if fault:
        path={'frame':tmp_path/entries[-1]['path'],'movie':movie,'source':raw,'renderer':renderer}[fault]
        path.write_bytes(b'changed')
        with pytest.raises(ValueError): finish_preview(tmp_path)
        assert not (tmp_path/'index.html').exists()
    else:
        finish_preview(tmp_path)
        assert load(tmp_path/'gallery_completion.json')['status']=='COMPLETE'
        assert (tmp_path/'index.html').read_text()==preview_page(80)
