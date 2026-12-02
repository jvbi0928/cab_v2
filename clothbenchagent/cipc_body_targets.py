"""Full prescribed contact-surface driver; free cloth nodes are never targets.

Input is a frozen, explicit world-space numeric vertex sequence generated or
adapted by the owner. The native C++ extension binds only existing DBC entries.
Capture independently cross-checks those entries against JGSL's runtime state.
"""
import json
from pathlib import Path
import sys

from .contracts.scene_package import digest,file_digest,number
from .contracts.strict_io import exact_fields,load


def validate_sequence(sequence,steps,dt):
    exact_fields(sequence,{'schema','dt','steps','objects','frames'})
    if (type(steps) is not int or not 0<=steps<=400 or number(dt)<=0 or
            sequence['schema']!='world-prescribed-surface-sequence-v1' or sequence['dt']!=dt or sequence['steps']!=steps):
        raise ValueError('body sequence must match the frozen native time grid')
    objects=sequence['objects']
    if not objects or len({o['object_id'] for o in objects})!=len(objects): raise ValueError('unique prescribed objects required')
    for obj in objects:
        exact_fields(obj,{'object_id','vertex_count','asset_sha256'})
        if type(obj['vertex_count']) is not int or obj['vertex_count']<=0: raise ValueError('positive fixed vertex count required')
    if len(sequence['frames'])!=steps+1: raise ValueError('body sequence must include every completed native step')
    for step,frame in enumerate(sequence['frames']):
        exact_fields(frame,{'step','positions'})
        if type(frame['step']) is not int or frame['step']!=step or set(frame['positions'])!={o['object_id'] for o in objects}:
            raise ValueError('body sequence has a missing identity or frame')
        for obj in objects:
            points=frame['positions'][obj['object_id']]
            if len(points)!=obj['vertex_count']: raise ValueError('prescribed vertex identity/count changed')
            for point in points:
                if len(point)!=3: raise ValueError('XYZ target required')
                for value in point: number(value)


class FullSurfaceTargets:
    def __init__(self,sim,backend,config,sequence_path,sequence_sha,extension,steps,output):
        sequence_path=Path(sequence_path); extension=Path(extension)
        if file_digest(sequence_path)!=sequence_sha: raise ValueError('frozen body sequence changed')
        self.sequence=load(sequence_path); validate_sequence(self.sequence,steps,config['dt'])
        build=load(extension/'build_result.json'); manifest=load(extension/'build_manifest.json')
        if build['status']!='BUILT' or file_digest(build['binary'])!=build['sha256']:
            raise ValueError('native boundary extension binary differs')
        if any(file_digest(path)!=sha for path,sha in manifest['source_hashes'].items()):
            raise ValueError('native boundary extension sources differ from compiled snapshot')
        sys.path.insert(0,str(extension)); import CBA_TARGETS
        if Path(CBA_TARGETS.__file__).resolve()!=Path(build['binary']).resolve(): raise ValueError('wrong native boundary extension loaded')
        self.sim,self.backend,self.output=sim,backend,Path(output)
        self.output.mkdir(parents=True,exist_ok=False)
        before=self.snapshot(); constrained={int(row[1]) for row in before['constraints']}
        vertices=[]; self.groups=[]
        objects={o['object_id']:o for o in config['objects']}
        expected={o['object_id'] for o in config['objects'] if o['mode']=='prescribed'}
        if expected!={o['object_id'] for o in self.sequence['objects']}: raise ValueError('sequence does not exactly cover prescribed contact bodies')
        for item in self.sequence['objects']:
            obj=objects[item['object_id']]
            if obj['representation'] not in ('rigid_surface','kinematic_surface') or obj['sha256']!=item['asset_sha256']:
                raise ValueError('full target driver cannot substitute a free cloth/volume body')
            comp=next(c for c in sim.cba_recorder.components if c['object_id']==item['object_id'])
            a,_,b,_=comp['range']
            if b-a!=item['vertex_count'] or not set(range(a,b))<=constrained:
                raise ValueError('full body driver requires all actual body DBC vertices')
            initial=self.sequence['frames'][0]['positions'][item['object_id']]
            if any(abs(x-y)>1e-6 for node,point in zip(before['nodes'][a:b],initial) for x,y in zip(node['position'],point)):
                raise ValueError('prescribed sequence initial shape differs from actual loaded body')
            vertices.extend(range(a,b)); self.groups.append(item['object_id'])
        if any(any(v!=0 for v in motion[2:]) for motion in before['constraint_motions']):
            raise ValueError('two simultaneous boundary motion owners are forbidden')
        self.driver=CBA_TARGETS.TargetDriver(sim.DBC,vertices)
        self.controlled_ids=set(vertices)
        sim.cba_recorder.target_driver=self.driver; sim.MDBC_tmax=-1

    def snapshot(self):
        s=self.sim
        return self.backend.CBA_Runtime_Snapshot(s.X,s.nodeAttr,s.DBC,s.DBCMotion,s.Elem,s.tet,
            s.elasticity,s.tetElasticity,s.bodyForce)

    def apply(self,step):
        frame=self.sequence['frames'][step]
        targets=[p for oid in self.groups for p in frame['positions'][oid]]
        before=self.snapshot(); self.driver.apply(self.sequence['dt'],targets); after=self.snapshot()
        if (any(value!=after[k] for k,value in before.items() if k!='constraints') or
                [r[:2] for r in before['constraints']]!=[r[:2] for r in after['constraints']]):
            raise ValueError('native target extension modified non-target state')
        if any(a!=b for a,b in zip(before['constraints'],after['constraints']) if int(a[1]) not in self.controlled_ids):
            raise ValueError('native target extension changed another component constraint')
        actual=self.driver.snapshot()
        if actual['sequence']!=step or any(list(row[2:])!=p for row,p in zip(actual['constraints'],targets)):
            raise ValueError('native full-body targets differ from frozen frame')
        event={'step':step,'api':'CBA_TARGETS.TargetDriver.apply','native_target_state':actual,
            'before_constraint_sha256':digest(before['constraints']),'after_constraint_sha256':digest(after['constraints']),
            'unchanged_nodes_sha256':digest(before['nodes']),'free_node_geometry_unchanged':True}
        with (self.output/'events.jsonl').open('a',encoding='utf-8') as stream:
            stream.write(json.dumps(event,sort_keys=True)+'\n')
