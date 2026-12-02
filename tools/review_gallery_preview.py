"""Record an owner's sampled visual review without rewriting native results.

The caller must actually inspect the named images. Hash checking is not visual
judgment and this record is not continuous geometry/physics certification.
"""
import argparse
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load,confined


def review(preview,steps,reason):
    preview=Path(preview).absolute(); preview.relative_to(ROOT)
    manifest=load(preview/'render_manifest.json')
    if manifest['provenance']['spec']['segments']!=80: raise ValueError('only fine gallery previews can be accepted here')
    if (file_digest(confined(preview,'index.html'))!=manifest['index_sha256'] or
            file_digest(confined(preview,manifest['video']['path']))!=manifest['video']['sha256']):
        raise ValueError('rendered page or video differs from its native render manifest')
    if not reason.strip() or not steps: raise ValueError('explicit sampled steps and visual findings required')
    receipts=[]
    for step in steps:
        frame=next(f for f in manifest['frames'] if f['step']==step)
        if file_digest(confined(preview,frame['path']))!=frame['sha256']: raise ValueError('reviewed image changed')
        receipts.append(frame)
    immutable_json(preview/'visual_review.json',{'candidate_id':manifest['candidate_id'],
        'verdict':'ACCEPTED_SAMPLED_VISUAL_REVIEW','reviewer':'engineering assistant after viewing the named native render images',
        'reason':reason,'reviewed_frames':receipts,'manifest_sha256':file_digest(preview/'render_manifest.json'),
        'native_result_rewritten':False,'scope':'sampled visual suitability only, not continuous penetration/material accuracy or autonomous construction certification'})


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--preview',required=True)
    p.add_argument('--steps',type=int,nargs='+',required=True); p.add_argument('--reason',required=True); a=p.parse_args()
    review(a.preview,a.steps,a.reason)
