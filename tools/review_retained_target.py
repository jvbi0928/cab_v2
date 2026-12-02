"""Review a settled target with repaired checks; never rerun its simulation."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.repository_target_review import review,render,verify


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path);parser.add_argument('--job')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--render',action='store_true');parser.add_argument('--render-only',action='store_true')
    args=parser.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else None)
    if args.render_only:
        if args.root or args.job or args.render:parser.error('render-only uses only the already reviewed output')
        print(json.dumps(render(args.output),ensure_ascii=False));return
    if not args.root or not args.job:parser.error('review needs root and latest target job')
    result=review(args.root,args.job,args.output)
    print(json.dumps(result,ensure_ascii=False),flush=True)
    if args.render and result['status']=='RETAINED_TARGET_CHECKED':
        # Bounded display service. No solver/runtime launch and no network.
        command=['/usr/local/bin/blender','-b','-t','8','--python',str(Path(__file__).resolve()),'--',
            '--render-only','--output',str(args.output.resolve())]
        with (args.output/'render.log').open('xb') as log:
            subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=3600,check=True)
        verify(args.output)
        print((args.output/'delivery_result.json').read_text(),flush=True)


if __name__=='__main__':main()
