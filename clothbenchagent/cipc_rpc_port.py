"""Thin C-IPC native object port in a separate trusted worker.

Not a target driver. Candidate Python supplies every call, operand and loop.
Reviewed domain: fresh double/3D triangle shells, uniform isotropic material,
stationary constraints, gravity, OIPC and ordinary implicit-Euler stepping.
Fully fixed tetrahedral obstacles may accompany shells; dynamic volumes are
not covered. Object binding is captured from actual loader returns.
Other native methods need a reviewed port extension, not a hidden scene route.
"""
from pathlib import Path
from .contracts.scene_package import number
from .cipc_interface_probe import bounded_components, _normalize
from .native_target_observation import StateWriter
from .native_rpc import RequestRejected
from .native_transforms import validate_axis_angle

VECTORS = {'JGSL.Vector2d': 2, 'JGSL.Vector3d': 3, 'JGSL.Vector4i': 4}
FIELDS = ['gravity', 'dt', 'frame_dt', 'frame_num', 'withCollision', 'mu',
          'bendingStiffMult', 'PNTol', 's', 'kappa_s']
METHODS = ['add_shell_3D', 'add_shell_with_scale_3D', 'set_DBC', 'set_DBC_with_range',
           'add_object_3D', 'initialize_added_objects', 'initialize', 'initialize_OIPC', 'advance_one_time_step']
READABLE = FIELDS + ['t', 'PNIterCount', 'cloth_density', 'cloth_thickness', 'cloth_Ebase',
    'cloth_density_iso', 'cloth_thickness_iso', 'cloth_Ebase_iso', 'cloth_membEMult_iso',
    'cloth_nubase_iso', 'cloth_SL_iso']

FACTORY='Drivers.FEMDiscreteShellBase'
FACTORY_ARGUMENTS=['double',3]


def status_contract():
    return dict(required=dict(created='boolean: native instance exists',
        initialized='boolean: material initialization was called; not task acceptance',
        steps='integer: completed native integration calls',time='number seconds or null before creation',
        vertices='integer or null: observed snapshot node count',
        fixed_vertices='integer or null: observed snapshot constrained-vertex count',
        inventory_available='boolean: initialized native snapshot is available',
        scene_accepted='false',source='separate_native_worker_readback'),optional={},
        scope='Read-only status, not a readiness or physics certificate. Missing fields are unavailable, never false or zero by inference.')


def interface_contract(config):
    """The same declared interface for pre-execution help and live describe.

    These are port type/capability constraints, not material defaults or a
    target driver. No native library is loaded to obtain this contract.
    """
    return dict(port='cipc-fresh-shell-rpc-v1',factories=[FACTORY],
        constructors={FACTORY:dict(argument_names=['precision','dimension'],required_arguments=FACTORY_ARGUMENTS[:],
            maximum_instances=1,defaults_accepted=False)},vectors=dict(VECTORS),fields=list(FIELDS),readable=list(READABLE),
        methods=[m for m in METHODS if config.get('fixed_volume_input_witness') or m not in ('add_object_3D','initialize_added_objects')],
        assets=sorted(config.get('assets',{})),max_steps=config['limits']['max_steps'],
        status_response=status_contract(),
        admitted_capabilities=dict(fresh_triangle_shell=True,
            fully_stationary_tetrahedral_obstacles=bool(config.get('fixed_volume_input_witness'))),
        observation='owner snapshots before first step and after every actual step; candidate cannot submit observations',
        scope=__doc__.split('Reviewed domain:')[1].strip() if config.get('fixed_volume_input_witness') else
            'Fresh double/3D triangle shells, uniform isotropic material, stationary supports, gravity and OIPC/ordinary IE. This registered build does NOT admit fixed/dynamic volume obstacles, moving supports or garments.')


class Port:
    def __init__(self, jgsl, drivers, config):
        self.jgsl, self.drivers, self.config = jgsl, drivers, config
        self.backend = jgsl.FEM.DiscreteShell
        self.sim = None; self.initialized = False; self.started = False; self.steps = 0
        self.loads = 0; self.constraints = 0; self.initial = None; self.last = None
        self.oipc = False; self.closed = False; self.loaded_assets = set()
        self.node_count = 0
        self.native_entries = 0
        self.writer = None
        self.components=[];self.volume_initialized=False;self.volume_loads=0
        jgsl.Set_Parameter('CBA.observe', True)
        jgsl.Set_Parameter('CBA.observe_fixed_volumes',config.get('fixed_volume_input_witness',False))
        self.backend.CBA_Reset_Observation()

    def describe(self):
        return interface_contract(self.config)

    def decode(self, value):
        if isinstance(value, dict):
            if set(value) == {'vector', 'values'}:
                name, values = value['vector'], value['values']
                if name not in VECTORS or not isinstance(values, list) or len(values) != VECTORS[name]:
                    raise ValueError('approved vector type and exact dimension required')
                if any(abs(number(v)) > 1e6 or (name.endswith('i') and type(v) is not int) for v in values):
                    raise ValueError('bounded native vector components required')
                return getattr(self.jgsl, name.split('.')[-1])(*values)
            raise ValueError('unknown native operand; asset references are allowed only as loader filenames')
        if isinstance(value, list): raise ValueError('explicit native vector required, not an untyped array')
        if type(value) in (int, float): number(value)
        if value is not None and type(value) not in (int, float, str, bool): raise ValueError('scalar operand required')
        return value

    def vec(self, value, name='JGSL.Vector3d'):
        return bounded_components(value, getattr(self.jgsl, name.split('.')[-1]), VECTORS[name])

    def status(self):
        if self.sim is not None:self.native_entries += 1
        current = self.last
        if self.initialized and not self.started and (not self.volume_loads or self.volume_initialized):
            # Query actual initialized memory without consuming a step,
            # freezing setup, resetting counters or appending stream frames.
            # Setup may still change until the first integration request.
            current, _, _ = self.normalize(None,0)
        return dict(created=self.sim is not None, initialized=self.initialized, steps=self.steps,
            time=number(self.sim.t) if self.sim is not None else None,
            vertices=len(current['positions']) if current else None,
            fixed_vertices=len(current['constraints']) if current else None,
            inventory_available=current is not None,
            scene_accepted=False, source='separate_native_worker_readback')

    def normalize(self,initial,index):
        if self.volume_loads or self.config.get('objects'):
            return _normalize(self.sim,self.backend,True,initial,index,components=self.components)
        return _normalize(self.sim,self.backend,True,initial,index)

    def snapshot(self, index):
        self.native_entries += 1
        row, raw, initial = self.normalize(self.initial,index)
        if index == 0:
            if row['sequence'] != 0 or row['process_integrator_calls'] != 0 or row['time'] != 0:
                raise ValueError('native worker is not a fresh process')
            self.initial = initial
            self.writer = StateWriter(self.config['output'], self.config['identity'],
                checkpointed=self.config.get('observation_protocol')=='native-step-checkpoints-v1')
        if row['sequence'] != index or row['process_integrator_calls'] != index:
            raise ValueError('native integration counter differs from observed calls')
        self.writer.append(row, raw); self.last = row
        if index == 0:
            from .workspace_admission import inspect_initial
            inspect_initial(self.config,row,raw,self.components)

    def request(self, row):
        before=self.native_entries
        try:return self._request(row)
        except (ValueError,TypeError,KeyError,IndexError) as exc:
            if self.native_entries==before:
                raise RequestRejected(str(exc)) from exc
            raise

    def _request(self, row):
        op = row.get('op')
        fields = {'describe':set(), 'status':set(), 'close':set(), 'create':{'name','args'},
                  'get':{'handle','name'}, 'set':{'handle','name','value'}, 'call':{'handle','name','args'}}
        if op not in fields or set(row) != fields[op] | {'id','op'}: raise ValueError('unknown native operation or fields')
        if self.closed: raise ValueError('native session already closed')
        if op == 'describe': return self.describe()
        if op == 'status': return self.status()
        if op == 'close':
            self.native_entries += 1
            if self.writer: self.writer.finish(consumed=self.steps > 0)
            self.closed = True
            return self.status()
        if op == 'create':
            if self.sim is not None:raise ValueError('one fresh native object per job; an object already exists')
            if row['name']!=FACTORY:raise ValueError('unknown native factory '+str(row['name'])+'; expected '+FACTORY+' from describe().factories')
            if row['args']!=FACTORY_ARGUMENTS:raise ValueError('constructor requires explicit positional arguments ["double", 3]; received '+str(row['args'])+'; see describe().constructors')
            self.native_entries += 1
            if self.config.get('output'):
                from .native_driver_io import construct
                self.sim = construct(self.drivers.FEMDiscreteShellBase,row['args'],Path(self.config['output'])/'native')
            else:
                self.sim = self.drivers.FEMDiscreteShellBase(*row['args'])
            return {'handle':'sim'}
        if self.sim is None or row['handle'] != 'sim': raise ValueError('unknown native handle')
        name = row['name']
        if op == 'get':
            if name not in READABLE: raise ValueError('native field is not exposed for reading')
            self.native_entries += 1
            value = getattr(self.sim, name)
            if name in ('gravity','s','kappa_s'):
                kind = 'JGSL.Vector3d' if name == 'gravity' else 'JGSL.Vector2d'
                return dict(vector=kind, values=self.vec(value,kind))
            if isinstance(value, list):
                if len(value) > 16: raise ValueError('native field exceeds scalar-read scope')
                return [number(v) for v in value]
            if type(value) in (int,float): number(value)
            if type(value) not in (int,float,bool): raise ValueError('native field is not a scalar')
            return value
        if op == 'set':
            if name not in FIELDS or self.started: raise ValueError('field is not editable here; use a fresh job for a changed setup')
            value = self.decode(row['value'])
            if name in ('dt','frame_dt') and not 1e-6 <= number(value) <= .1: raise ValueError('unsafe time interval')
            if name == 'frame_num' and (type(value) is not int or not 0 <= value <= self.config['limits']['max_steps']): raise ValueError('unsafe frame count')
            if name == 'withCollision' and type(value) is not bool: raise ValueError('boolean collision flag required')
            if name in ('mu','bendingStiffMult') and not 0 <= number(value) <= 1000: raise ValueError('unsafe coefficient')
            if name == 'PNTol' and not 1e-8 <= number(value) <= 1e-3: raise ValueError('unsafe or loosened native numerical tolerance')
            if name == 'gravity': self.vec(value)
            if name in ('s','kappa_s'):
                if any(not 0 <= v <= 1e5 for v in self.vec(value,'JGSL.Vector2d')): raise ValueError('unsafe barrier vector')
            self.native_entries += 1
            setattr(self.sim, name, value)
            return None
        if name not in METHODS or not isinstance(row['args'], list): raise ValueError('native method is outside reviewed port')
        args = row['args']
        if name.startswith('add_shell') or name=='add_object_3D':
            if self.initialized or self.loads >= 8 or len(args) != (5 if name=='add_shell_3D' else 6): raise ValueError('loader phase/arity limit')
            asset = args[0]
            if not isinstance(asset,dict) or set(asset) != {'asset'} or asset['asset'] not in self.config['assets']:
                raise ValueError('loader must use a frozen job asset reference')
            if asset['asset'] in self.loaded_assets: raise ValueError('duplicate asset load requires an explicitly separate mesh input')
            entry = self.config['assets'][asset['asset']]
            kind='fixed_volume' if name=='add_object_3D' else 'shell'
            if kind=='fixed_volume' and not self.config.get('fixed_volume_input_witness'):
                raise ValueError('PORT_SCOPE_GAP: registered build lacks fixed-volume integrator input witness')
            if entry.get('kind','shell')!=kind:raise ValueError('native loader and frozen asset representation disagree')
            decoded = [entry['path']] + [self.decode(v) for v in args[1:]]
            angle=decoded[4] if kind=='fixed_volume' else decoded[-1]
            for vector in (decoded[1:4]+decoded[5:] if kind=='fixed_volume' else decoded[1:-1]): self.vec(vector)
            if name == 'add_shell_with_scale_3D' and any(v <= 0 for v in self.vec(decoded[2])):
                raise ValueError('positive nondegenerate scale required')
            if kind=='fixed_volume' and any(v<=0 for v in self.vec(decoded[5])):raise ValueError('positive volume scale required')
            axis = self.vec(decoded[3] if kind=='fixed_volume' else decoded[-2])
            validate_axis_angle(axis,angle)
            self.native_entries += 1
            result = getattr(self.sim,name)(*decoded)
            self.loads += 1; self.loaded_assets.add(asset['asset'])
            self.node_count += entry['vertices']
            ranges=[int(v) for v in self.vec(result,'JGSL.Vector4i')]
            self.components.append(dict(asset=asset['asset'],kind=kind,range=ranges,
                object_id=next((k for k,v in (self.config.get('objects') or {}).items() if v==asset['asset']),asset['asset']),
                loader=name,operands=args[1:]))
            if kind=='fixed_volume':self.volume_loads+=1
            return dict(vector='JGSL.Vector4i',values=self.vec(result,'JGSL.Vector4i'))
        decoded = [self.decode(v) for v in args]
        if name.startswith('set_DBC'):
            if self.started or not self.loads or self.constraints >= 16 or len(args) != (6 if name=='set_DBC' else 7): raise ValueError('constraint phase/arity limit')
            for v in decoded[:5]: self.vec(v)
            if any(a>b for a,b in zip(self.vec(decoded[0]),self.vec(decoded[1]))):
                raise ValueError('constraint box minimum exceeds maximum')
            if self.vec(decoded[2]) != [0.,0.,0.] or number(decoded[5]) != 0:
                raise ValueError('PORT_SCOPE_GAP: moving constraints need a reviewed extension')
            if len(decoded)==7:
                indices=self.vec(decoded[6],'JGSL.Vector4i')
                # Init_Dirichlet initializes its bounding box only when it
                # visits start. An absent start leaves native memory undefined.
                if not 0 <= indices[0] < indices[2] <= self.node_count:
                    raise ValueError('constraint range must address existing native vertices')
            self.constraints += 1
        elif name == 'initialize':
            if self.initialized or not self.loads or len(args)!=5: raise ValueError('one material initialization after geometry')
            if not (0<number(decoded[0])<=1e5 and 0<number(decoded[1])<=1e9 and -.9<number(decoded[2])<.5 and
                    0<number(decoded[3])<=.1 and decoded[4]==0): raise ValueError('unsafe material initialization or unsupported initial load case')
        elif name == 'initialize_added_objects':
            if not self.initialized or self.started or not self.volume_loads or self.volume_initialized or self.oipc or len(args)!=4:
                raise ValueError('volume initialization once after shell initialization and before OIPC')
            if self.vec(decoded[0])!=[0.,0.,0.] or not (0<number(decoded[1])<=1e5 and 0<number(decoded[2])<=1e9 and -.9<number(decoded[3])<.5):
                raise ValueError('stationary volume velocity and safe material required')
        elif name == 'initialize_OIPC':
            if self.volume_loads and not self.volume_initialized:raise ValueError('initialize volume mass before OIPC')
            if not self.initialized or self.started or self.oipc or not 2<=len(args)<=3: raise ValueError('OIPC phase/arity limit')
            if not 0<number(decoded[0])<=.1 or not 0<=number(decoded[1])<=.1 or len(args)==3 and not 0<number(decoded[2])<=1000:
                raise ValueError('unsafe OIPC values')
        elif name == 'advance_one_time_step':
            if self.volume_loads and not self.volume_initialized:raise ValueError('fixed volume initialization missing')
            if not self.initialized or len(args)!=1 or not 1e-6<=number(decoded[0])<=.1: raise ValueError('initialized object and one safe dt required')
            if decoded[0] != self.sim.dt: raise ValueError('native integration dt and requested clock increment must agree')
            if self.steps >= self.config['limits']['max_steps']: raise ValueError('native step budget exhausted')
            if not self.started: self.snapshot(0); self.started=True
        self.native_entries += 1
        result = getattr(self.sim,name)(*decoded)
        if name == 'initialize': self.initialized=True
        elif name == 'initialize_added_objects':self.volume_initialized=True
        elif name == 'initialize_OIPC': self.oipc=True
        elif name == 'advance_one_time_step':
            self.steps += 1; self.snapshot(self.steps)
        return self.status() if name == 'advance_one_time_step' else None
