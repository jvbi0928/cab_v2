"""Audited use of C-IPC's original FEM.Load_Dirichlet for partial clamps.

Whole merged target meshes are necessary: the native loader indexes every DBC
by global vertex ID (not just the moving object). Free coordinates in this file
are ignored by the native API. We verify that no state except DBC targets was
modified. This does not replace free cloth dynamics with vertex playback.
"""
import json
from pathlib import Path

from .contracts.scene_package import digest,file_digest,number
from .contracts.strict_io import exact_fields


def validate_schedule(schedule, objects, steps):
    exact_fields(schedule, {'schema','trajectories'})
    if schedule['schema']!='partial-clamp-linear-keyframes-v1' or not schedule['trajectories']:
        raise ValueError('explicit partial-clamp keyframes required')
    objects={o['object_id']:o for o in objects}; used=set()
    for track in schedule['trajectories']:
        exact_fields(track, {'object_id','region_index','steps','displacements'})
        key=(track['object_id'],track['region_index']); obj=objects.get(track['object_id'])
        if (obj is None or obj['representation']!='cloth' or obj['mode']!='dynamic_constraint' or
                type(track['region_index']) is not int or not 0<=track['region_index']<len(obj['constraint_boxes']) or key in used):
            raise ValueError('each trajectory must identify a unique partial cloth clamp')
        used.add(key); times=track['steps']; points=track['displacements']
        if (not isinstance(times,list) or len(times)<2 or times[0]!=0 or times[-1]!=steps or
                any(type(t) is not int for t in times) or any(a>=b for a,b in zip(times,times[1:])) or len(points)!=len(times)):
            raise ValueError('strict integer-step timeline spanning the entire run required')
        for point in points:
            if not isinstance(point,list) or len(point)!=3: raise ValueError('XYZ displacement required')
            for value in point: number(value)
        if points[0]!=[0,0,0]: raise ValueError('motion must start at the actual loaded rest clamp')


def displacement(track,step):
    times=track['steps']; points=track['displacements']
    if type(step) is not int or not times[0]<=step<=times[-1]: raise ValueError('step outside frozen motion')
    for i,end in enumerate(times[1:]):
        if step<=end:
            fraction=(step-times[i])/(end-times[i])
            return [a+fraction*(b-a) for a,b in zip(points[i],points[i+1])]
    raise ValueError('incomplete trajectory')


class PartialClampTargets:
    def __init__(self,sim,fem,vec,config,schedule,steps,output):
        from .asset_formats import read_mesh
        from .cipc_shell_driver import selected_regions
        validate_schedule(schedule,config['objects'],steps)
        self.sim,self.fem,self.vec=sim,fem,vec
        self.output=Path(output)/'clamp_targets'; self.output.mkdir()
        self.initial=self.snapshot(); self.tracks={}
        offsets={}; offset=0
        for obj in config['objects']:
            mesh=read_mesh(obj['path'],'obj-tri-v1'); offsets[obj['object_id']]=(offset,mesh)
            offset+=len(mesh['vertices'])
        if offset!=len(self.initial['nodes']): raise ValueError('merged native node count differs from assets')
        constrained={int(r[1]) for r in self.initial['constraints']}
        for track in schedule['trajectories']:
            obj=next(o for o in config['objects'] if o['object_id']==track['object_id'])
            start,mesh=offsets[obj['object_id']]
            regions=selected_regions(mesh['vertices'],obj['constraint_boxes'])
            for vertex in regions[track['region_index']]:
                global_id=start+vertex
                if global_id not in constrained or global_id in self.tracks: raise ValueError('native clamp membership differs or overlaps')
                self.tracks[global_id]=track
        # Integer-step absolute targets have a single owner. Disable the
        # repository's floating-time velocity updater to prevent double motion.
        sim.MDBC_tmax=-1
        if any(any(v!=0 for v in motion[2:]) for motion in self.initial['constraint_motions']):
            raise ValueError('absolute targets cannot coexist with a second velocity driver')

    def snapshot(self):
        s=self.sim
        return self.fem.DiscreteShell.CBA_Runtime_Snapshot(s.X,s.nodeAttr,s.DBC,s.DBCMotion,
            s.Elem,s.tet,s.elasticity,s.tetElasticity,s.bodyForce)

    def apply(self,step):
        targets=[list(n['position']) for n in self.initial['nodes']]
        for vertex,track in self.tracks.items():
            targets[vertex]=[a+b for a,b in zip(targets[vertex],displacement(track,step))]
        path=self.output/('target_{:04d}.obj'.format(step))
        with path.open('x',encoding='utf-8') as stream:
            for point in targets: stream.write('v {:.17g} {:.17g} {:.17g}\n'.format(*point))
            for face in self.initial['triangles']: stream.write('f {} {} {}\n'.format(*(v+1 for v in face[1:])))
        before=self.snapshot()
        self.fem.Load_Dirichlet(str(path),0,self.vec([0,0,0]),self.sim.DBC)
        after=self.snapshot()
        if (any(value!=after[k] for k,value in before.items() if k!='constraints') or
                [row[:2] for row in before['constraints']]!=[row[:2] for row in after['constraints']]):
            raise ValueError('target loader changed more than existing Dirichlet targets')
        errors=[abs(a-b) for row in after['constraints'] for a,b in zip(row[2:],targets[int(row[1])])]
        if not errors or max(errors)>1e-10: raise ValueError('native targets differ from frozen trajectory')
        event={'step':step,'target_file':path.name,'target_sha256':file_digest(path),
            'api':'FEM.Load_Dirichlet; global vertex order; offset=0; translate=0',
            'constraint_membership_unchanged':True,'free_nodes_unchanged':True,
            'before_constraint_sha256':digest(before['constraints']),'after_constraint_sha256':digest(after['constraints']),
            'unchanged_nodes_sha256':digest(before['nodes']),'maximum_target_error_m':max(errors),
            'controlled_vertex_count':len(self.tracks)}
        with (self.output/'events.jsonl').open('a',encoding='utf-8') as stream:
            stream.write(json.dumps(event,sort_keys=True)+'\n')
