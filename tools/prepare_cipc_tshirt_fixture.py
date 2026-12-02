"""Declared engineering fitting fixture, NOT an autonomous NL interpretation.

Keeps the mesh measurements, chosen landmarks and provisional estimates apart.
This fixture may guide a later body-profile adapter; it is not that adapter.
"""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json, file_digest
from tools.generate_garmentcode_patterns import generate
from tools.mesh_garmentcode_panels import mesh


def prepare(survey, repository, output):
    import yaml
    survey, repository, output=Path(survey).resolve(),Path(repository).resolve(),Path(output).absolute()
    if output.exists() or output!=output.resolve(): raise ValueError('fresh output required')
    s=json.loads(survey.read_text())
    if s['transform']!='GarmentCode frame metres = [native_x, native_z+0.75, -native_y]; +Z is front':
        raise ValueError('reviewed coordinate convention required')
    if file_digest(s['body'])!=s['body_sha256']: raise ValueError('body source changed')
    base=yaml.safe_load((repository/'assets/bodies/mean_all.yaml').read_text())['body']
    height=100*(s['maximum_m'][1]-s['minimum_m'][1]); scale=height/base['height']
    angles={'arm_pose_angle','shoulder_incl','hip_inclination'}
    body={k:float(v if k in angles else v*scale) for k,v in base.items()}
    provenance={k:'provisional scaled upstream preset; NOT measured' for k in body}
    def assign(k,v,why): body[k]=float(v);provenance[k]=why
    assign('height',height,'full native mesh bounding height')
    for field,section in [('bust','bust'),('waist','waist'),('hips','hips')]:
        assign(field,s['sections'][section]['perimeter_m']*100,'triangle-plane perimeter at declared '+section+' level')
    neck=s['sections']['neck']
    assign('neck_w',100*(neck['maximum_m'][0]-neck['minimum_m'][0]),'neck section X extent')
    # Engineering landmarks read from the actual T-pose survey, not claimed as
    # a general anatomical detector or tailor-exact tape measurements.
    shoulder_neck_y=1.275; waist_y=s['sections']['waist']['level_m']
    assign('head_l',height-shoulder_neck_y*100,'mesh height minus declared shoulder-neck reference 1.275 m')
    assign('waist_line',100*(shoulder_neck_y-waist_y),'vertical shoulder-neck to declared waist')
    assign('hips_line',100*(waist_y-s['sections']['hips']['level_m']),'declared waist minus hips levels')
    assign('bust_line',100*(shoulder_neck_y-s['sections']['bust']['level_m']),'vertical projected bust depth, not tape-over-bust')
    assign('vert_bust_line',body['bust_line'],'same vertical projected depth')
    assign('back_width',body['bust']*.5,'provisional equal front/back allocation, not measured arc')
    assign('waist_back_width',body['waist']*.5,'provisional equal front/back allocation')
    assign('shoulder_w',32,'declared shoulder landmark width from T-pose survey')
    assign('shoulder_incl',10,'declared drafting slope; not automatically measured')
    assign('armscye_depth',12,'declared shoulder-neck to underarm depth')
    assign('arm_length',43,'declared shoulder to wrist length in T-pose survey')
    assign('arm_pose_angle',0,'native horizontal T-pose')
    output.mkdir(parents=True)
    with (output/'body_measurements.yaml').open('x') as stream: yaml.safe_dump({'body':body},stream)
    overrides={'shirt.width':1.15,'shirt.length':1.2,'sleeve.length':.35}
    immutable_json(output/'fixture.json',dict(schema='cipc-tshirt-fitting-fixture-v1',
        scope='hand-declared engineering fixture, not autonomous NL',survey=str(survey),survey_sha256=file_digest(survey),
        measurements=body,provenance=provenance,overrides=overrides,body_fit_verified=False))
    generate(repository,output/'patterns',['tshirt'],output/'body_measurements.yaml',overrides)
    pattern=output/'patterns/tshirt/pattern.json'
    names=json.loads(pattern.read_text())['pattern']['panels']
    if any(not name.startswith(('left_','right_')) for name in names):
        raise ValueError('this bilateral engineering placement requires explicit left/right roles')
    # Clear the coincident centre seams; raise the paper shoulder lines above
    # the native shoulders before sewing. Only rigid panel translations.
    shifts={name:[.004 if name.startswith('left_') else -.004,.04,0.] for name in names}
    immutable_json(output/'initial_placement.json',shifts)
    mesh(repository,pattern,output/'mesh',1.,placement_path=output/'initial_placement.json')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--survey',required=True)
    p.add_argument('--repository',required=True);p.add_argument('--output',required=True)
    a=p.parse_args();prepare(a.survey,a.repository,a.output)
