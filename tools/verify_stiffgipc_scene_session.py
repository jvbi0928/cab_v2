"""Real GPU SceneSession integration, explicitly NOT observer certification.

The current port noninterference study is unresolved, so this uses a labeled
development/unprofiled path. ACCEPTED here only means the listed engineering
checks passed, not that StiffGIPC is admitted to the scientific benchmark.
"""
import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json, register_scene_package, instantiate_task
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.scene_verifier.session import SceneSession


def package():
    refs = ['gpu_port_development']
    checks = []
    def add(cid, predicate, stage, parameters, evidence):
        checks.append({'check_id':cid,'requirement_refs':[cid],'predicate_id':predicate,'predicate_version':'1.0',
            'subjects':['cloth'],'stage':stage,'phase_ref':stage,'parameters':parameters,
            'evidence_requirements':evidence,'mandatory':True,'dependencies':[],'source_refs':refs})
    for stage in ('loaded','probe','formal'):
        add(stage+'_inventory','object.inventory',stage,{},['object_state'])
        add(stage+'_finite','numerical.finite_state',stage,{'fields':['position','velocity','mass']},['numerical_state'])
        add(stage+'_clock','evidence.coverage',stage,{'kind':'position'},['position'])
    add('loaded_mesh','geometry.mesh_validity','loaded',{'representation':'shell','unit':'m'},['vertex_positions','mesh_topology'])
    return {'schema_version':'1.0','package_id':'stiffgipc_scene3_development','package_version':'0.1.0',
        'definition_status':'confirmed','sources':{'gpu_port_development':{'visibility':'construction',
            'kind':'engineering_test','description':'Native fixed-corner cloth scene 3; inventory, complete 0/.01/.02 clock, mesh validity and finite state only. No noninterference/material/contact certification.'}},
        'requirements':[{'requirement_id':c['check_id'],'mandatory':True,'source_refs':refs} for c in checks],
        'parameters':{},'roles':{'cloth':{'count':1,'mode':'dynamic_constraint','representations':['cloth'],'source_refs':refs}},
        'phases':{s:{'stage':s,'time_unit':'s','start':0,'end':0 if s=='loaded' else .02,
            'max_sample_gap':.01,'time_tolerance':0,'source_refs':refs} for s in ('loaded','probe','formal')},
        'checks':checks,'assets':[],'references':[],'metrics':[],
        'access':{'cohort':'shared_task','construction_asset_ids':[]},
        'budgets':{'max_repair_attempts':3,'max_solver_executions':3,'max_solver_seconds':90,'max_agent_calls':1,'max_agent_seconds':1}}


def run(args):
    manifest, result = load(args.build_manifest), load(args.build_result)
    source, binary = Path(manifest['source_root']), Path(result['binary'])
    root = Path(args.output).resolve()
    root.mkdir(parents=True,exist_ok=False)
    definition = package()
    reg = register_scene_package(definition,root/'registry',{'author':'engineering owner, NOT scientific approval',
        'confirmed_at':'2026-11-04','package_digest':digest(definition)})
    instance = instantiate_task(reg)
    observer = {'adapter':'stiffgipc-device-v1','scene_no':3,'frame_limit':2,'length_unit':'m','center_definition':'centroid'}
    config = immutable_json(root/'launch_configuration.json', observer)
    driver = source/'StiffGIPC/gl_main.cu'
    files = {'binary':{'path':str(binary),'category':'executable'},
        'driver':{'path':str(driver),'category':'source'}, 'launch_config':{'path':str(config),'category':'config'},
        'manifest':{'path':str(Path(args.build_manifest).resolve()),'category':'build_receipt'},
        'result':{'path':str(Path(args.build_result).resolve()),'category':'build_receipt'}}
    asset_paths = [source/'Assets/triMesh/cloth_high.obj',source/'Assets/sorted_mesh/cloth_high_sorted.16.obj',
                   source/'Assets/sorted_mesh/cloth_high_sorted.16.part']
    for i,path in enumerate(asset_paths):
        files['asset_'+str(i)] = {'path':str(path),'category':'asset'}
    common = {'capability_id':'cloth.loader','field_path':'importer.load_geometry','data_type':'mesh_path',
              'unit':'m','entrypoint':'set_case4'}
    mapping = {'instance_digest':instance['instance_digest'],'repository_version':manifest['source_digest'],
        'roles':{'cloth':dict(common,object_ids=['cloth:0'],mode='dynamic_constraint',representation='cloth',verified_features=[])}}
    line = next(i for i,t in enumerate(driver.read_text().splitlines(),1) if t=='void set_case4()')
    capabilities = {'repository_version':manifest['source_digest'], 'capabilities':[dict(common,status='supported',
        modes=['dynamic_constraint'],representations=['cloth'],features=[],source_refs=[{
            'path':'StiffGIPC/gl_main.cu','sha256':file_digest(driver),'symbol':'void set_case4()','line':line}])]}
    work = root/'native_work'
    work.mkdir()
    plan = {'evidence_basis':'measured_solver_run','dependency_inventory_confirmed':True,'native_observer':observer,
        'stages':{s:{'argv':[str(binary)],'cwd':str(work),'timeout_seconds':30,
            'sources':[{'path':'device_snapshots.jsonl','origin':'runtime_export','adapter_id':'stiffgipc-device-jsonl-v1'}]}
            for s in ('loaded','probe','formal')},
        'execution_contract':{'schema_version':'native-execution-contract-v1','requested_backend':'gpu','precision':'double',
            'binary_file_id':'binary','proof_id':'stiffgipc-device-v1','build_reference':{
                'kind':'stiffgipc-fresh-build-v1','manifest_file_id':'manifest','result_file_id':'result','command_file_ids':[]}},
        'repair_policy':{'allowed_json_fields':{}},
        'execution_environment':{'cohort':'development_not_paper_unprofiled_port','os':sys.platform,
            'hardware':'GTX 1080 Ti queried again in native receipts','threads':1,'gpu':'requested, independently checked by device snapshot',
            'time_step':.01,'resolution':{'vertices':4225,'triangles':8192,'source_asset_sha256':file_digest(asset_paths[0])},
            'stopping_criteria':'two native steps per invocation; loaded checks inspect t=0 but all executed steps/costs retained'}}
    os.environ.update(DISPLAY=':1',XAUTHORITY='/run/user/1000/gdm/Xauthority',
                      LD_LIBRARY_PATH='/home/gts/.local/cuda-12.2/lib64',OMP_NUM_THREADS='1')
    os.environ.pop('LD_PRELOAD',None)
    immutable_json(root/'validation_scope.json',{'real_model_used':False,'observer_noninterference':'UNRESOLVED',
        'repository_profile_admitted':False,'scope':'Engineering Session dispatch/backend integration only. Do not count as MSC, autonomous construction or certified observer success.'})
    owner = SceneSession(root/'scene_run',instance,files,mapping,capabilities,plan,source,skill_mode='off')
    outcome = owner.run()
    print({k:outcome[k] for k in ('status','reason','solver_executions','repair_attempts','last_reliable_completed_stage')})
    print({'actual_backends':[r.get('actual_backend') for r in outcome['backend_receipts']],
           'observer_noninterference':'UNRESOLVED','repository_profile_admitted':False})
    return 0 if outcome['status']=='ACCEPTED' else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build-manifest','build-result','output'):
        parser.add_argument('--'+name,required=True)
    return run(parser.parse_args())


if __name__ == '__main__':
    sys.exit(main())
