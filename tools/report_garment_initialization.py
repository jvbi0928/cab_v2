"""Collect real garment initialization outcomes without promoting pilot success."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest


def report(root):
    root=Path(root).resolve();runs=[]
    for folder in sorted(root.iterdir()):
        if not (folder/'request.json').is_file():continue
        ex_path=folder/'execution.json';audit_path=folder/'initialization_audit.json'
        if not ex_path.is_file() or not audit_path.is_file():raise ValueError('unfinished/unaudited run: '+folder.name)
        req=json.loads((folder/'request.json').read_text());ex=json.loads(ex_path.read_text());audit=json.loads(audit_path.read_text())
        if audit['execution_sha256']!=file_digest(ex_path):raise ValueError('execution changed since audit')
        samples=[json.loads(p.read_text()) for p in sorted(folder.glob('sample_*.json'))]
        last=samples[-1] if samples else None
        transitions=[dict(step=s['step'],time_s=s['time_s'],reason=s['decision']['reason'],
            phase=s['decision']['phase_after'],stiffness=s['decision']['applied_command']['seam_stiffness'])
            for s in samples[1:] if s['decision']['reason']!='continue']
        runs.append(dict(name=folder.name,mode=req['policy']['mode'],target=req['policy']['target'],
            status=ex['status'],initialization_gate_passed=audit['initialization_gate_passed'],
            completed_steps=ex['completed_steps'],wall_seconds=ex['wall_seconds'],timed_out=ex['timed_out'],
            input_stage_sha256=req['inputs'][req['stage']],inputs_unchanged=ex['inputs_unchanged'],
            final={k:last[k] for k in ('step','time_s','seam_max_m','cloth_max_speed_m_s','maximum_stretch','geometry')} if last else None,
            transitions=transitions,checks=audit['checks'],audit_sha256=file_digest(audit_path)))
    placement=root/'placement_v1/placement_receipt.json';port=root/'native_ports_v1/port_test.json'
    result=dict(schema='garment-initialization-summary-v1',runs=runs,
        placement=json.loads(placement.read_text()) if placement.exists() else None,
        native_port_test=json.loads(port.read_text()) if port.exists() else None,
        physics_accepted=False,autonomous_nl=False,body_motion_started=False,
        caveats=['Static-body engineering initialization, not autonomous NL or body-motion acceptance.',
                 'Same generated flat-paper fixture reused for controlled comparisons; no draped garment reused.',
                 'Parallel wall times are observations, not controlled benchmark performance measurements.',
                 'Complete stitch-aware integrator-entry observer remains pending.'])
    immutable_json(root/'summary.json',result)
    lines=['# 服装初始化实测结果','',
        '这是静止人体上的工程初始化对照，不是自然语言自主全流程，也未启动人体动作。','',
        '|实验|实际步数|模拟时间 / s|最大缝口 / mm|最终清零前速度 / m/s|初始化检查|',
        '|---|---:|---:|---:|---:|---|']
    for r in runs:
        f=r['final']
        lines.append('|%s|%d|%.3f|%.3f|%.6f|%s|'%(
            r['name'],r['completed_steps'],f['time_s'] if f else 0.,f['seam_max_m']*1000 if f else float('nan'),
            f['cloth_max_speed_m_s'] if f else float('nan'),'通过（'+r['target']+'）' if r['initialization_gate_passed'] else '未通过'))
    lines+=['','实际源代码、原生快照、失败记录和每步观测均保存在各实验目录。',
            '各实验复用同一份生成纸样作为对照，摆放组只改变初始刚性平移，不改变二维纸样尺寸或接缝。',
            '论文性能比较需单独控制硬件占用后重跑；这里的并行墙钟耗时不作为性能结论。','']
    with (root/'RESULTS.md').open('x') as f:f.write('\n'.join(lines))
    print(json.dumps(dict(summary=str(root/'summary.json'),runs=[(r['name'],r['initialization_gate_passed'],r['completed_steps']) for r in runs])))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True);report(p.parse_args().root)
