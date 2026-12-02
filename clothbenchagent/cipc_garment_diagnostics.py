"""Sewn-shell diagnostic binding; initialization flags are not physics verdicts."""
from .cipc_diagnostic_adapter import CipcDiagnostics


class GarmentDiagnostics(CipcDiagnostics):
    def __init__(self,binding=None):
        super().__init__(binding)
        for descriptor in self.catalog.values():
            descriptor['scope']='reviewed sewn-shell dynamic integration; initialization may deliberately change forces/velocities'
            descriptor['source']='pinned sewn-shell overlay CBA_GARMENT_TRACE.h and IMPLICIT_EULER.h; common CBA_OBSERVATION.h'

    def capabilities(self):
        row=super().capabilities()
        row.update(adapter='cipc-sewn-shell-diagnostics-v1',
            scope='Actual sewn-shell states with explicit initialization/static/motion phases. Phase labels alone do not prove readiness.',
            parameter_probes=dict(scope='not registered for this sewn-shell adapter; no silent use of fresh-shell probe controls'),
            garment_observations=dict(seam_gap='weighted native stitch distance in metres',
                body_error='maximum absolute coordinate error, not Euclidean distance or penetration',
                controls='recorded gravity ramps and velocity resets; initialization only',
                intersections='not provided by this numerical adapter; independent geometry audit required'))
        return row

    @staticmethod
    def parameters(state,raw):
        return dict(raw['input']['parameters'],seam_stiffness=raw['command']['seam_stiffness'],
            effective_gravity=raw['command']['gravity'],phase=raw['phase'])

    @staticmethod
    def probe_contract(state,raw):
        raise ValueError('sewn-shell controlled probe contract is not registered')

    def adapt(self,state,raw,job):
        self.current_phase=raw['phase'];self.current_controls=raw['control_events']
        self.garment_metrics=state['garment_metrics']
        return super().adapt(state,raw,job)

    def decorate(self,row,flags,previous):
        super().decorate(row,flags,previous)
        row.update(phase=self.current_phase,garment_observations=self.garment_metrics,
            control_operations=[e['operation'] for e in self.current_controls])
        for flag in flags:
            flag['phase']=self.current_phase
            if self.current_phase=='initialization':
                flag['interpretation']='Initialization actuator history must be inspected; this flag alone is not evidence of frozen physical motion.'
        return row
