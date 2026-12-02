"""Optional candidate-side methods. No solver calls, physical defaults or assets.

Declarations describe the author's intended observation/control mapping. They
are NOT native evidence; final physics checking remains in the owner process.
This module also works as a standalone import in the native candidate sandbox.
"""
import copy
import math

if __package__:
    from .garment_initialization import InitializationController,validate_policy
    from .stability_window import StabilityWindow,validate_window
    from .seam_loading import SeamLoading,validate as validate_loading,contract as loading_contract
    from .relaxed_seam_loading import RelaxedSeamLoading,validate_parameters as validate_relaxed,contract as relaxed_contract
    from .coordinated_seam_loading import CoordinatedSeamLoading,validate_parameters as validate_coordinated,contract as coordinated_contract
else:
    from garment_initialization import InitializationController,validate_policy
    from stability_window import StabilityWindow,validate_window
    from seam_loading import SeamLoading,validate as validate_loading,contract as loading_contract
    from relaxed_seam_loading import RelaxedSeamLoading,validate_parameters as validate_relaxed,contract as relaxed_contract
    from coordinated_seam_loading import CoordinatedSeamLoading,validate_parameters as validate_coordinated,contract as coordinated_contract

SCHEMA='optional-initialization-methods-v1'
CLIENT_FILES=('initialization_methods.py','garment_initialization.py','stability_window.py','seam_loading.py','relaxed_seam_loading.py','coordinated_seam_loading.py')
METHODS={
    'coordinated-seam-loading-v2':dict(
        call_contract=coordinated_contract(),
        observations=list(coordinated_contract()['observation_fields']),
        controls=['seam_stiffness','effective_gravity','initialization_only_velocity_reset'],
        phases=['closing','loading','settling','release','ready','owner_pending'],
        applicability='Restore load using explicit safe assembly bounds while assistance remains available; withdraw at observed full-load settling, with bounded re-assistance after rebound. Requires real pre-next-reset state/control bindings and v2 relaxation plan for early release.',
        limitations='Optional advice, no native calls or numerical defaults. Assembly loading limits never replace final acceptance. READY describes the latest endpoint and is revocable; if the owner continues initialization, hold full load without resets and re-observe within the same budget. Classifies open seams, unloaded state and closed-but-unquiet exhaustion. No solver convergence or contact guarantee; use the existing owner static window.'),
    'assisted-seam-loading-v1':dict(
        call_contract=relaxed_contract(),
        observations=list(relaxed_contract()['observation_fields']),
        controls=['seam_stiffness','effective_gravity','initialization_only_velocity_reset'],
        phases=['closing','loading','release'],
        applicability='Requires actual completed pre-next-reset motion and explicit native reset binding. Zero reset_until_step selects natural decay. No native residual is synthesized. A reset-assisted endpoint cannot count as an unassisted interval.',
        limitations='Advice only, not a driver. All numerical values explicit; author may choose another source-supported controller. READY_FOR_STATIC still requires the existing owner static window; no second qualification window. No contact guarantee.'),
    'observed-seam-loading-v1':dict(
        call_contract=loading_contract(),
        observations=['sequence','actual_dt','pre_reset_speed','displacement','seam_gap',
            'effective_stiffness','effective_gravity_fraction','safe_predicate'],
        controls=['seam_stiffness','effective_gravity'],phases=['closing','loading'],
        applicability='Explicit native-unit stiffness bounds and actual observations required. Safe is independently measured required geometry/body/material conditions, not an adapter self-assigned true. No velocity resets. Optional residuals are not fabricated or required by this loading advice.',
        limitations='Not a convergence checker, native adapter, sewing guarantee or stage acceptance. Caller supplies all numbers and maps native controls. Owner gates still check required evidence. Use an independently authored controller if bindings or target control contracts differ.'),
    'progressive-seam-initialization-v1':dict(
        observations=['step_clock','pre_reset_speed','displacement','seam_gap','body_target_error',
            'material_stretch','effective_force_and_gravity','native_convergence','surface_intersections'],
        controls=['timestep','seam_stiffness','effective_gravity','initialization_only_velocity_reset'],
        phases=['closing','free_sewn','gravity_ramp','free_gravity'],
        applicability='Requires actual pre-reset observations, effective forces, meaningful native convergence residual/tolerance, and per-step surface audit. Missing measurements make this method inapplicable; do not synthesize zero values.',
        limitations='Seam closing with fixed body targets, not arbitrary contact initialization or certified garment fit. Residual/tolerance are compared only within one solver definition, never across solvers.'),
    'continuous-stability-window-v1':dict(observations=['quiet_predicate','safe_predicate'],controls=[],
        phases=['settling','static_validation'],
        applicability='Caller supplies explicit boolean predicates derived from actual measurements and frozen thresholds. Invalidating a window never resets the underlying physical trajectory.',
        limitations='The window establishes consecutive predicate satisfaction only, not correctness of the predicates or native provenance.'),
}


def catalog():
    return dict(schema_version=SCHEMA,methods=copy.deepcopy(METHODS),
        import_module='initialization_methods',selection='Optional. Agent may instead author its own controller.',
        parameters='No numerical defaults. Supply complete controller policy and maximum_steps, or complete stability window config.',
        effects='Local bookkeeping and suggested controls only; caller owns native call mapping.',
        authority='Never accepts physics or permits forbidden physical-phase resets.',
        cost='Constant memory and arithmetic per observation, excluding caller observation/audit cost.')


def _fields(value,keys):
    if not isinstance(value,dict) or set(value)!=set(keys):raise ValueError('method fields must be exactly '+', '.join(sorted(keys)))


def validate_parameters(method,p):
    if method not in METHODS:raise ValueError('unknown optional initialization method')
    if method=='progressive-seam-initialization-v1':
        _fields(p,('controller','maximum_steps'));validate_policy(p['controller'])
        if type(p['maximum_steps']) is not int or not 1<=p['maximum_steps']<=100000:
            raise ValueError('explicit bounded initialization step budget required')
    elif method=='observed-seam-loading-v1':validate_loading(p)
    elif method=='assisted-seam-loading-v1':validate_relaxed(p)
    elif method=='coordinated-seam-loading-v2':validate_coordinated(p)
    else:validate_window(p)


def validate_plan(plan):
    _fields(plan,('schema_version','methods'))
    if plan['schema_version']!=SCHEMA or not isinstance(plan['methods'],list) or not 1<=len(plan['methods'])<=8:
        raise ValueError('one to eight optional method selections required')
    seen=set()
    for row in plan['methods']:
        _fields(row,('id','method','parameters','observation_bindings','control_bindings'))
        key=row['id']
        if not isinstance(key,str) or not key or len(key)>80 or key in seen:raise ValueError('distinct bounded method selection ID required')
        seen.add(key);validate_parameters(row['method'],row['parameters'])
        for field,kind in (('observation_bindings','observations'),('control_bindings','controls')):
            _fields(row[field],METHODS[row['method']][kind])
            for description in row[field].values():
                if not isinstance(description,str) or not description.strip() or len(description)>2000:
                    raise ValueError('explicit measurement/control binding explanation required; unavailable is not a measurement')
    return copy.deepcopy(plan)


class BoundedInitialization:
    def __init__(self,p):
        validate_parameters('progressive-seam-initialization-v1',p)
        self.controller=InitializationController(p['controller']);self.maximum_steps=p['maximum_steps']

    def command(self):return self.controller.command()

    def observe(self,measurements):
        result=self.controller.observe(measurements)
        if self.controller.phase not in ('ready','failed') and self.controller.steps>=self.maximum_steps:
            self.controller.phase='failed';self.controller.failure='initialization_step_budget_exhausted'
            result.update(phase_after='failed',reason=self.controller.failure,failure=self.controller.failure,next_command=None)
        return result


def make(method,parameters):
    validate_parameters(method,parameters)
    if method=='progressive-seam-initialization-v1':return BoundedInitialization(copy.deepcopy(parameters))
    if method=='observed-seam-loading-v1':return SeamLoading(parameters)
    if method=='assisted-seam-loading-v1':return RelaxedSeamLoading(parameters)
    if method=='coordinated-seam-loading-v2':return CoordinatedSeamLoading(parameters)
    return StabilityWindow(copy.deepcopy(parameters))


def freeze_plan(workspace,path):
    """Owner-side binding to the candidate revision, not attestation of method use."""
    from .contracts.strict_io import load
    from .contracts.scene_package import file_digest
    from pathlib import Path
    if not isinstance(path,str) or not path.startswith('work/'):raise ValueError('method plan must be an explicit work/ JSON file')
    source=workspace.file(path);plan=validate_plan(load(source,max_bytes=128*1024))
    root=Path(__file__).parent
    return dict(path=path,sha256=file_digest(source),plan=plan,
        implementation={name:file_digest(root/name) for name in CLIENT_FILES},
        origin='candidate_declared_optional_method_not_verified_execution',
        scene_accepted=False)
