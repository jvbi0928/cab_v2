"""Download a pinned public GitHub TEXT reference; never assets or run outputs.

Explicit owner operation with network, outside the internal coding workspace.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import sys
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.agent_workspace import canonical_directory,safe_path
from clothbenchagent.repository_reference import git_blob,reference_manifest


def get(url,limit):
    with urlopen(Request(url,headers={'User-Agent':'ClothBenchAgent-reference-audit'}),timeout=45) as response:
        data=response.read(limit+1)
    if len(data)>limit:raise ValueError('upstream response exceeds reference limit')
    return data


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--github',required=True,help='owner/repository')
    p.add_argument('--revision',default='main');p.add_argument('--local',type=Path,required=True)
    p.add_argument('--example-dir',required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',a.github) or not re.fullmatch(r'[A-Za-z0-9_.-]+',a.revision):
        p.error('bounded public GitHub coordinates required')
    from clothbenchagent.agent_workspace import relative_path
    relative_path(a.example_dir)
    local=canonical_directory(a.local.absolute());out=canonical_directory(a.output.absolute())
    if out.exists():p.error('fresh reference output required')
    api='https://api.github.com/repos/'+a.github
    commit=json.loads(get(api+'/commits/'+a.revision,4*1024**2))['sha']
    if not re.fullmatch('[0-9a-f]{40}',commit):raise ValueError('invalid pinned commit')
    response=json.loads(get(api+'/git/trees/'+commit+'?recursive=1',16*1024**2))
    if response.get('truncated'):raise ValueError('incomplete Git tree; reference rejected')
    tree={r['path']:r['sha'] for r in response['tree'] if r['type']=='blob' and r.get('mode')=='100644'}
    examples=sorted(s for s in tree if Path(s).parent.as_posix()==a.example_dir and s.endswith('.py'))
    if not examples:raise ValueError('no upstream example scripts in explicit directory')
    selected=set(examples)
    # Fetch changed core definitions for source-level comparisons, not every
    # object/mesh in the upstream archive. Full-tree hashes retain provenance.
    for name,sha in tree.items():
        if name.startswith(('Library/','Python/Drivers/')) and Path(name).suffix in ('.py','.h','.hpp','.cpp'):
            q=safe_path(local,name,False)
            if q.is_file() and q.stat().st_size<=2*1024**2 and git_blob(q.read_bytes())!=sha:selected.add(name)
    if 'README.md' in tree:selected.add('README.md')
    if len(selected)>256:raise ValueError('reference download scope too large')
    base='https://raw.githubusercontent.com/'+a.github+'/'+commit+'/'
    def fetch(name):
        data=get(base+name,2*1024**2);data.decode('utf-8')
        if b'\0' in data or git_blob(data)!=tree[name]:raise ValueError('upstream blob mismatch: '+name)
        return name,data
    with ThreadPoolExecutor(max_workers=6) as pool:payloads=list(pool.map(fetch,sorted(selected)))
    if sum(len(data) for _,data in payloads)>32*1024**2:raise ValueError('reference text grant exceeded')
    out.mkdir(parents=True)
    for name,data in payloads:
        q=safe_path(out,name,False);q.parent.mkdir(parents=True,exist_ok=True)
        with q.open('xb') as stream:stream.write(data)
    immutable_json(out/'reference.json',dict(schema_version='repository-reference-v1',
        upstream='https://github.com/'+a.github,commit=commit,requested_revision=a.revision,tree=tree,
        examples=examples,downloaded={name:file_digest(out/name) for name,_ in payloads},
        origin='owner_requested_public_upstream_text_download',assets_downloaded=False))
    reference_manifest(out)
    print(json.dumps(dict(output=str(out),commit=commit,examples=len(examples),text_files=len(payloads))))


if __name__=='__main__':main()
