"""Render a completed native target, including explicitly unaccepted evidence."""
import argparse
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.native_target_observation import lines,verified_stream
from tools.deliver_natural_scene import render_frames,verify_delivery


def source(root):
    result=load(root/'result.json');campaign=load(root/'composition/result.json');attempt=campaign['attempts'][-1]
    if result['status'] not in ('TARGET_EXECUTED_REVIEW_REQUIRED','TARGET_MAPPING_VERIFIED_DYNAMICS_UNCERTIFIED'):
        raise ValueError('complete, checked target required for this playback')
    if campaign['status']!=result['status'] or file_digest(root/'composition/result.json')!=result['composition_result_sha256']:
        raise ValueError('target result binding changed')
    execution=attempt['execution'];output=Path(execution['output'])
    from clothbenchagent.process_receipt import read_process_receipt
    invocation=load(output/'process_invocation.json')
    read_process_receipt(output,invocation['argv'],invocation['cwd'],invocation['environment_digest'])
    if file_digest(output/'process_result.json')!=execution['process_receipt_sha256']:raise ValueError('native execution receipt changed')
    # Independently rewalk retained coverage/stream hashes before rendering.
    for _ in verified_stream(output,execution['identity']):pass
    f=load(root/'target/fixture.json')
    if digest(f)!=execution['identity']['fixture_digest']:raise ValueError('target fixture changed')
    return dict(raw_path=str(output/'states.jsonl'),raw_sha256=file_digest(output/'states.jsonl'),
        steps=f['steps'],dt=f['dt'],duration=f['steps']*f['dt'],object_id=f['case_id'],mode=f['mode'],
        run_id=execution['identity']['run_id'],status=result['status'],scene_accepted=False,
        bindings={str(path):file_digest(path) for path in (root/'result.json',root/'request.json',root/'composition/result.json',
            root/'target/fixture.json',output/'stream_manifest.json',output/'process_result.json',Path(__file__))})


def frames(info):
    count=0
    for i,state in enumerate(lines(info['raw_path'])):
        if i>info['steps'] or state['sequence']!=i or abs(state['time']-i*info['dt'])>1e-9:
            raise ValueError('missing/retimed native display state')
        yield i,state['time'],[(info['object_id'],state['positions'],state['triangles'])]
        count+=1
    if count!=info['steps']+1:raise ValueError('incomplete display coverage')


def render(root):
    root=Path(root).resolve();info=source(root)
    notice='本次目标映射执行记录，尚未授予场景通过。状态：'+info['status']+'。异常帧未删除或修改。'
    render_frames(info,root/'delivery',{info['object_id']:dict(shape='rectangle',mode=info['mode'])},frames,root.name,notice)
    report=verify_delivery(root)
    immutable_json(root/'delivery_result.json',dict(status='DELIVERED_UNACCEPTED_EVIDENCE',scene_accepted=False,
        frames=report['native_frames'],manifest_sha256=file_digest(root/'delivery/manifest.json')))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True,type=Path)
    args=p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else None);render(args.root)
