"""Material provenance/admission and numeric controls; no model or solver calls."""
import copy
import json
from pathlib import Path

import numpy as np
import pytest

from clothbenchagent.cipc_materials import SOURCES, export_sources, prescribed_review, prepare_material_inputs
from clothbenchagent.contracts.scene_package import digest, file_digest
from clothbenchagent.material_review import validate_material_review, check_material_bindings
from clothbenchagent.proposal_access import source_inventory, materialize_source_view
from clothbenchagent.scene_construction import SceneConstruction
from tests.test_scene_construction import build_fixture, construction_proposal
from tests.test_scene_package_pipeline import tmp_path
from tools.run_cipc_gallery_pilot import construction_access, material
from tools.study_cipc_materials import variants, metric_setup, shape_metrics, refined_mesh


def native_fixture(tmp_path):
    repo = tmp_path/'native'; repo.mkdir()
    for key, relative in SOURCES.items():
        path = repo/relative; path.parent.mkdir(parents=True,exist_ok=True)
        if key == 'native_material_base.py':
            text = 'raise RuntimeError("NEVER import this demo")\nclass Native:\n def __init__(self):\n'
            for name, values in (('density',[472.641509]*5),('thickness',[.000318]*5),
                ('Ebase',[821000.]*5),('nubase',[.243]*5),('SL',[1.0608]*5),('membEMult',[.1]*5)):
                text += '  self.cloth_'+name+'_iso = '+repr(values)+'\n'
        elif key.endswith('.py'):
            text = 'raise RuntimeError("NEVER import demo")\nclothI=0\nmembEMult=.01\nbendEMult=1\n'
        elif key == 'native_material_shell.h': text = 'k = E * std::pow(thickness, 3) / (24 * (1 - nu*nu));\n'
        else: text = 'const T k = bendingStiffMult * k0;\n'
        path.write_text(text)
    return repo


def review_fixture(tmp_path):
    repo = native_fixture(tmp_path)
    report, deps = export_sources(repo,tmp_path/'snapshots')
    review = prescribed_review(material(),deps,report)
    files = {'config':{'path':'config.json','category':'config'}}
    return review,deps,files


def test_static_survey_never_executes_demo_and_binds_full_source_bytes(tmp_path):
    review,deps,files = review_fixture(tmp_path)
    result = validate_material_review(review,deps,files)
    assert result['bound_parameters']==6 and result['physical_accuracy_certified'] is False
    check_material_bindings(review,{'config':json.dumps(material())})
    assert all(file_digest(d['path'])==d['sha256'] for d in deps.values())


@pytest.mark.parametrize('fault',['changed_value','missing_value','bool_value','duplicate','missing_source','stale_source',
                                  'unvalidated_selection','false_range','no_evidence','source_changed','bad_limitations'])
def test_material_record_refuses_false_claims_and_mutations(tmp_path,fault):
    review,deps,files = review_fixture(tmp_path); config = material()
    if fault=='changed_value': config['cloth']['youngs_modulus'] *= 2
    elif fault=='missing_value': del config['cloth']['density']
    elif fault=='bool_value': config['cloth']['density'] = True
    elif fault=='duplicate': review['parameters'].append(copy.deepcopy(review['parameters'][0]))
    elif fault=='missing_source': review['parameters'][0]['source_refs'] = []
    elif fault=='stale_source': review['parameters'][0]['source_refs'][0]['sha256'] = 'stale'
    elif fault=='unvalidated_selection': review['parameters'][0]['selection_basis'] = 'source_informed'
    elif fault=='false_range': review['parameters'][0]['range_status'] = 'validated_safe_range'
    elif fault=='no_evidence': review['validation']['status'] = 'development_compared'
    elif fault=='bad_limitations': review['validation']['limitations']='unsupported status text'
    else: Path(deps['native_material_base.py']['path']).write_text('changed')
    with pytest.raises(ValueError):
        validate_material_review(review,deps,files)
        check_material_bindings(review,{'config':json.dumps(config)})


def test_material_sources_actually_reachable_through_bounded_reader(tmp_path):
    review,deps,_ = review_fixture(tmp_path)
    policy = construction_access(); policy['repository_root'] = str(tmp_path)
    context = {'repository_root':str(tmp_path),'source_inventory':source_inventory(deps)}
    delivered,manifest = materialize_source_view(tmp_path/'inputs',context,policy)
    assert set(manifest['files'])==set(SOURCES)
    assert all(Path(e['path']).is_file() for e in manifest['files'].values())
    assert manifest['total_bytes']>0 and delivered['source_view']['files']==manifest['files']


@pytest.mark.parametrize('mutation',['none','snapshot','native','review'])
def test_prefreeze_survey_is_rechecked_not_overwritten_at_construction(tmp_path,mutation):
    repo=native_fixture(tmp_path); root=tmp_path/'new_trial'
    first=prepare_material_inputs(repo,root,material())
    if mutation=='none':
        assert prepare_material_inputs(repo,root,material())==first
        return
    path={'snapshot':root/'native_material_sources/native_material_base.py',
          'native':repo/SOURCES['native_material_base.py'],'review':root/'material_review.json'}[mutation]
    path.write_text(path.read_text()+'\n# changed\n')
    before=path.read_bytes()
    with pytest.raises(ValueError): prepare_material_inputs(repo,root,material())
    assert path.read_bytes()==before


def material_owner(tmp_path,mode):
    old = build_fixture(tmp_path,skill_mode=mode,calls=1)
    source = old.repository/'material.py'; source.write_text('speed_default = 1\n')
    policy = copy.deepcopy(old.policy)
    policy['dependencies']['material_source'] = {'path':str(source),'sha256':file_digest(source),'category':'source'}
    policy['material_review'] = {'schema_version':'material-selection-v1','profile_id':'synthetic-test','selected_by':'test owner',
        'parameters':[{'file_id':'config','pointer':'/speed','value':1,'unit':'m/s','meaning':'synthetic bound speed',
            'selection_basis':'task_prescribed','source_refs':[{'dependency_id':'material_source','sha256':file_digest(source),
                'locator':'line 1'}],'example_values':[1],'range_status':'example_values_not_validated_range',
            'rationale':'test provenance contract, not a real material'}],
        'validation':{'status':'not_evaluated','evidence_refs':[],'limitations':['synthetic fixture']}}
    return SceneConstruction(tmp_path/'reviewed_build',old.instance,old.repository,policy,mode)


@pytest.mark.parametrize('mode',['on','off'])
@pytest.mark.parametrize('change',[False,True])
def test_construction_gate_is_real_and_same_with_skill_off(tmp_path,mode,change):
    owner = material_owner(tmp_path,mode)
    seen=[]
    def provider(context):
        seen.append(context)
        proposal = construction_proposal(owner,context)
        if change:
            config = json.loads(proposal['files']['config']); config['speed'] = 2
            proposal['files']['config'] = json.dumps(config)
        return proposal
    result = owner.run(provider)
    assert seen[0]['construction_policy']['material_review']==owner.policy['material_review']
    assert result['solver_executions']==0
    assert result['status']==('BUDGET_EXHAUSTED' if change else 'BUILT')
    candidate = Path(seen[0]['candidate_directory'])
    if change:
        assert not list(candidate.iterdir())
        rejection = json.loads((owner.root/'admissions/1.json').read_text())
        assert 'frozen material selection changed' in rejection['reason']


def test_diagnostic_variants_declared_before_results_and_motion_is_separate_task():
    cases=variants()
    assert len({c['id'] for c in cases})==len(cases)==11
    for scene in ('S01','S02'):
        group=[c for c in cases if c['scene']==scene and 'motion' not in c]
        base=group[0]
        for c in group[1:]:
            assert sum(c[k]!=base[k] for k in ('dt','segments','bend_scale','stretch_scale'))==1
    motion=cases[-1]
    assert motion['task_variant']!='unchanged_geometry_and_supports'
    assert motion['motion']['velocities'][0][0]*motion['dt']*motion['motion']['steps']==pytest.approx(.075)


def test_stretch_bending_compensation_and_units():
    c=material()['cloth']; cases=variants()
    for case in cases:
        e=c['youngs_modulus']*case['stretch_scale']
        multiplier=c['bending_multiplier']*case['bend_scale']/case['stretch_scale']
        assert e*multiplier==pytest.approx(c['youngs_modulus']*c['bending_multiplier']*case['bend_scale'])


def test_shape_metrics_rigid_and_stretch_cases():
    p=np.array([[0.,0.,0.],[1.,0.,0.],[0.,1.,0.],[1.,1.,0.]])
    setup=metric_setup(p,[[0,1,2],[1,3,2]])
    for points,stretch in ((p,1),(p+3,1),(p*1.05,1.05)):
        m=shape_metrics(points,[[0,0,0]]*4,[.25]*4,setup)
        assert m['max_principal_stretch']==pytest.approx(stretch)
        assert m['min_principal_stretch']==pytest.approx(stretch)
        assert m['adjacent_normal_angle_max_deg']==pytest.approx(0)
        assert m['kinetic_energy_j']==0


def test_refinement_preserves_extent_and_topology_count(tmp_path):
    from clothbenchagent.asset_formats import read_mesh
    p=[[i/20-.5,1.,j/20-.5] for j in range(21) for i in range(21)]
    path=tmp_path/'fine.obj'; refined_mesh({'vertices':p},path,40)
    mesh=read_mesh(path,'obj-tri-v1')
    assert len(mesh['vertices'])==1681 and len(mesh['faces'])==3200
    assert np.min(mesh['vertices'],axis=0)==pytest.approx([-.5,1.,-.5])
    assert np.max(mesh['vertices'],axis=0)==pytest.approx([.5,1.,.5])


def test_gallery_checks_effective_material_not_only_config():
    from tools.run_cipc_gallery_pilot import s01_protocol,s02_protocol
    from clothbenchagent.scene_verifier.predicates import evaluate_predicate, EvidenceUnavailable
    for protocol in (s01_protocol,s02_protocol):
        _,package,_=protocol('material-regression')
        assert package['package_version']=='0.2.0'
        for name in ('lame_lambda_min','lame_lambda_max','shear_mu_min','shear_mu_max','shell_bending_multiplier'):
            check=next(c for c in package['checks'] if c['check_id']=='loaded_'+name)
            expected=(check['parameters']['minimum']+check['parameters']['maximum'])/2
            row={'kind':'effective_parameter','subjects':['cloth'],'time':0,'unit':check['parameters']['unit'],
                 'value':expected,'metric':name,'basis':'runtime_effective'}
            args=({'cloth':{'object_ids':['cloth']}},package['roles'],package['phases']['loaded'])
            assert evaluate_predicate(check,[row],*args)[0]=='PASS'
            row['value']*=2
            assert evaluate_predicate(check,[row],*args)[0]=='FAIL'
            with pytest.raises(EvidenceUnavailable): evaluate_predicate(check,[],*args)


@pytest.mark.parametrize('option',['motion','newton','steps'])
def test_study_controls_cannot_enter_frozen_formal_execution(tmp_path,monkeypatch,option):
    from tests.test_s02_regions import v2_config
    from clothbenchagent.cipc_shell_driver import run
    monkeypatch.setenv('CBA_RUN_ID','synthetic'); monkeypatch.setenv('CBA_STAGE','formal')
    config=v2_config(tmp_path)
    kwargs={'development_motion':{'steps':1,'velocities':[[.1,0,0],[-.1,0,0]]}} if option=='motion' else (
        {'development_newton_tolerance':1e-5} if option=='newton' else {})
    with pytest.raises(ValueError,match='material study|material-study|bounded development'):
        run(config,tmp_path,tmp_path,tmp_path/'forbidden',100 if option=='steps' else 1,**kwargs)
    assert not (tmp_path/'forbidden').exists()
