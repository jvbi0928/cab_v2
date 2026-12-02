"""Passive, append-only motion diagnostics around the unchanged NL pipeline.

This does not edit candidate inputs, decide solver repairs, or feed warnings to
the agent. Screening thresholds are NOT physical acceptance criteria. Raw native
evidence and pipeline statuses remain unchanged, including misleading passes.
"""
import argparse
import datetime
import hashlib
import html
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load, loads
from clothbenchagent.motion_diagnostics import POLICY
from clothbenchagent.cipc_diagnostic_adapter import CipcMotionScreen as MotionScreen, CATALOG


def utc():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class StreamReader:
    def __init__(self, raw, output):
        self.raw=Path(raw);self.output=Path(output);self.output.mkdir()
        self.stream=self.raw.open('rb');self.screen=MotionScreen()
        self.metrics=(self.output/'metrics.jsonl').open('x',encoding='utf-8')
        self.events=(self.output/'events.jsonl').open('x',encoding='utf-8')
        self.prefix=hashlib.sha256();self.bytes=0

    def drain(self, final=False):
        while True:
            start=self.stream.tell();line=self.stream.readline(POLICY['maximum_jsonl_line_bytes']+1)
            if not line:break
            if len(line)>POLICY['maximum_jsonl_line_bytes']:raise ValueError('oversized native row')
            if not line.endswith(b'\n'):
                self.stream.seek(start)
                if final:raise ValueError('truncated terminal native row')
                break
            state,flags=self.screen.consume(loads(line.decode('utf-8')))
            self.prefix.update(line);self.bytes+=len(line)
            self.metrics.write(json.dumps(state,sort_keys=True,allow_nan=False)+'\n');self.metrics.flush()
            for flag in flags:
                self.events.write(json.dumps(flag,sort_keys=True,allow_nan=False)+'\n');self.events.flush()
                print(json.dumps(dict(event='PASSIVE_WARNING',execution=self.raw.parents[1].name,details=flag)),flush=True)

    def finish(self):
        self.drain(final=True);self.stream.close();self.metrics.close();self.events.close()
        if self.raw.stat().st_size!=self.bytes or file_digest(self.raw)!=self.prefix.hexdigest():
            raise ValueError('observed stream bytes changed after sampling')
        last=self.screen.previous['metrics'] if self.screen.previous else None
        result=dict(raw_path=str(self.raw),raw_sha256=self.prefix.hexdigest(),raw_bytes=self.bytes,
            sampled_frames=self.screen.count,last=last,flags=self.screen.flags,
            status=self.screen.status, coverage=self.screen.coverage,
            metrics_sha256=file_digest(self.output/'metrics.jsonl'),events_sha256=file_digest(self.output/'events.jsonl'))
        immutable_json(self.output/'summary.json',result)
        return result


def report(root, result, filename='index.html', summary_file='observer_result.json'):
    esc=lambda x:html.escape(str(x),quote=True)
    frames=result.get('formal',{});detail=frames.get('last') or {}
    text=['<!doctype html><html lang="zh"><meta charset="utf-8"><title>自主试验与被动监测</title>',
        '<style>body{font:17px sans-serif;max-width:1100px;margin:25px auto;background:#fafcff;color:#20323c}pre{white-space:pre-wrap}iframe{width:100%;height:1080px;border:0}.warn{background:#fff1db;padding:18px}canvas{width:100%;height:260px;border:1px solid #ddd}</style>',
        '<h1>自然语言自主试验：原始结果与动力学监测</h1>',
        '<p class="warn">流程结果：'+esc(result.get('pipeline_status'))+'；动力学筛查：'+esc(result.get('diagnostic_status'))+
        '。流程通过不等于运动正确。本页不授予物理合格结论；异常未经解释与验证前，不纳入合格场景。</p>',
        '<p>已观测正式积分步：'+esc(detail.get('step'))+'；实际时长：'+esc(detail.get('time_s'))+' 秒。监测数据不反馈给 Agent，不修改输入和仿真。</p>',
        '<details><summary>完整自然语言输入</summary><pre>'+esc((root/'input.txt').read_text())+'</pre></details>',
        '<h2>异常记录</h2><pre>'+esc(json.dumps(frames.get('flags',[]),ensure_ascii=False,indent=2))+'</pre>']
    if result.get('prior_delivery_issue'):text.append('<p class="warn">'+esc(result['prior_delivery_issue'])+'</p>')
    if result.get('delivery')=='DELIVERED':text.append('<iframe title="实际仿真帧" src="'+esc(result.get('delivery_relative','trial/delivery/index.html'))+'"></iframe>')
    text.append('<h2>自由顶点动能（对数坐标；单位 J）</h2><canvas id="energy" width="1100" height="260"></canvas>')
    rows=[]
    if result.get('formal_execution'):
        metrics=root/'diagnostics'/result['formal_execution']/'metrics.jsonl'
        rows=[json.loads(line) for line in metrics.read_text().splitlines()]
    values=[[r['step'],r['free_kinetic_energy_J']] for r in rows]
    text.append('<script>const data='+json.dumps(values)+';const c=document.getElementById("energy"),x=c.getContext("2d");'
        'x.fillStyle="#fff";x.fillRect(0,0,c.width,c.height);if(data.length){let ys=data.map(p=>Math.log10(Math.max(p[1],1e-16))),lo=Math.min(...ys),hi=Math.max(...ys);'
        'x.strokeStyle="#176b87";x.beginPath();data.forEach((p,i)=>{let a=45+i*(c.width-65)/Math.max(1,data.length-1),b=225-(ys[i]-lo)*200/Math.max(1,hi-lo);if(i)x.lineTo(a,b);else x.moveTo(a,b)});x.stroke();'
        'x.fillStyle="#20323c";x.font="15px sans-serif";x.fillText("log10(J): "+lo.toFixed(1)+" .. "+hi.toFixed(1),45,18);x.fillText("原生步 0 .. "+data[data.length-1][0],45,250)}</script>')
    text.append('<p><a href="'+esc(summary_file)+'">完整监测结果与交付核验</a> · <a href="observer_protocol.json">预先固定的筛查规则与限制</a> · <a href="trial/result.json">未改写的流程结果</a></p></html>')
    (root/filename).write_text('\n'.join(text),encoding='utf-8')


def run(root,text,expected_steps,expected_seconds,prior):
    from tools import run_natural_scene as entry
    if root.exists() or root!=root.resolve() or not root.parent.is_dir():raise ValueError('fresh canonical root required')
    if text.is_symlink() or not text.is_file():raise ValueError('plain input file required')
    if not 1<=expected_steps<=400 or abs(expected_seconds/0.02-expected_steps)>1e-9:
        raise ValueError('explicit owner monitoring horizon required')
    runtime=entry.installed_garment_runtime();repository,build=entry.cli_dependencies(None,None,runtime)
    hashes=entry.manifest(repository,build,text)
    for f in (__file__,ROOT/'tools/deliver_natural_scene.py',ROOT/'tools/archive_natural_trial_sources.py'):
        hashes[str(Path(f).resolve())]=file_digest(f)
    root.mkdir();(root/'diagnostics').mkdir();(root/'input.txt').write_bytes(text.read_bytes())
    protocol=dict(policy=POLICY,started_at=utc(),source_files=hashes,input_sha256=file_digest(text),
        expected_steps=expected_steps,expected_seconds=expected_seconds,
        monitor_authority='read native outputs; write diagnostics only; no candidate/parameter/threshold edits or feedback to model',
        comparison_prior_result=str(prior) if prior else None,
        prior_result_sha256=file_digest(prior/'result.json') if prior else None,
        prior_not_exposed_to_agent=True,scientific_acceptance=False)
    immutable_json(root/'observer_protocol.json',protocol)
    argv=['/home/gts/anaconda3/bin/python3','-B',str(ROOT/'tools/run_natural_scene.py'),
        '--text',str(root/'input.txt'),'--output',str(root/'trial'),'--output-base',str(root),
        '--repository',str(repository),'--build-directory',str(build)]
    if runtime:argv+=['--garment-runtime',str(runtime)]
    readers={};errors=[];start=time.monotonic()
    with (root/'pipeline.log').open('x') as log:
        proc=subprocess.Popen(argv,cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT,
            env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
        immutable_json(root/'started.json',dict(pid=proc.pid,argv=argv,started_at=utc()))
        while True:
            for raw in sorted((root/'trial/construction/scene_run/executions').glob('*/observations/observations.jsonl')):
                name=raw.parents[1].name
                if name not in readers:readers[name]=StreamReader(raw,root/'diagnostics'/name)
                reader=readers[name]
                if reader is not None:
                    try:reader.drain()
                    except Exception as exc:
                        errors.append(dict(execution=name,error=type(exc).__name__+': '+str(exc)))
                        reader.stream.close();reader.metrics.close();reader.events.close();readers[name]=None
                        print(json.dumps(dict(event='OBSERVER_ERROR',details=errors[-1])),flush=True)
            if proc.poll() is not None:break
            time.sleep(2)
    summaries={}
    for name,reader in readers.items():
        if reader is not None:
            try:summaries[name]=reader.finish()
            except Exception as exc:errors.append(dict(execution=name,error=type(exc).__name__+': '+str(exc)))
    final_path=root/'trial/result.json';pipeline=load(final_path) if final_path.exists() else {}
    formal=sorted((n for n in summaries if n.startswith('formal-')),key=lambda n:int(n.split('-')[1]))
    selected=formal[-1] if formal else None;summary=summaries.get(selected,{})
    last=summary.get('last') or {}
    covered=last.get('step')==expected_steps and abs(last.get('time_s',-1)-expected_seconds)<1e-9 and summary.get('sampled_frames')==expected_steps+1
    result=dict(pipeline_returncode=proc.returncode,pipeline_status=pipeline.get('status','MISSING_RESULT'),
        pipeline_result_sha256=file_digest(final_path) if final_path.exists() else None,
        pipeline_tokens=pipeline.get('proposal_budget',{}).get('totals',{}),
        token_accounting=pipeline.get('proposal_budget',{}).get('token_accounting',{}),
        formal_execution=selected,formal=summary,expected_horizon_covered=covered,
        diagnostic_status='OBSERVER_ERROR' if errors else 'INCOMPLETE' if not covered else summary.get('status'),
        errors=errors,physically_accepted=False,delivery='NOT_DELIVERED',
        limitations=[name+': '+item['reason'] for name,item in CATALOG.items() if item['availability']!='supported'],
        wall_seconds_before_render=time.monotonic()-start)
    try:
        entry.frozen(hashes)
        if pipeline:
            from tools.archive_natural_trial_sources import archive
            result['archive']=archive(root/'trial')
        if pipeline.get('status')=='ACCEPTED' and covered:
            with (root/'render.log').open('x') as log:
                rendered=subprocess.run(['/usr/local/bin/blender','-b','-t','2','--python-exit-code','1','--python',str(ROOT/'tools/deliver_natural_scene.py'),
                    '--','--root',str(root/'trial')],cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT,timeout=10800)
            result['render_returncode']=rendered.returncode
            if rendered.returncode==0:
                from tools.deliver_natural_scene import verify_delivery
                verify_delivery(root/'trial');result['delivery']='DELIVERED'
        entry.frozen(hashes)
    except Exception as exc:result['delivery_or_archive_error']=type(exc).__name__+': '+str(exc)
    result['finished_at']=utc();result['wall_seconds']=time.monotonic()-start
    immutable_json(root/'observer_result.json',result);report(root,result)
    print(json.dumps(dict(event='FINISHED',root=str(root),pipeline_status=result['pipeline_status'],
        diagnostic_status=result['diagnostic_status'],delivery=result['delivery'])),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True,type=Path)
    p.add_argument('--text',required=True,type=Path);p.add_argument('--expected-steps',required=True,type=int)
    p.add_argument('--expected-seconds',required=True,type=float);p.add_argument('--prior',type=Path)
    a=p.parse_args();run(a.root,a.text,a.expected_steps,a.expected_seconds,a.prior)


if __name__=='__main__':main()
