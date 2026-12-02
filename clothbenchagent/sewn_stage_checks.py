"""Solver-independent metrics and bounded garment phase acceptance.

This evaluates retained observations; it does not choose stiffness, generate motion,
construct a driver, or reset a physical state. Initial open seams are pending,
not a fabricated successful closure or an automatic physical-phase failure.
"""
import numpy as np
from .stability_window import StabilityWindow,continuous_window_policy


def measurements(state,previous,cloth,body,mesh):
    points=np.asarray(state['positions'],dtype=float);a,_,b,_=cloth['range'];ba,_,bb,_=body['range']
    faces=np.asarray(mesh['faces'],dtype=int)
    vertices=points[a:b];uv=np.asarray(mesh['uv'],dtype=float)[faces]
    tri=vertices[faces]
    dm=np.stack((uv[:,1]-uv[:,0],uv[:,2]-uv[:,0]),axis=2)
    ds=np.stack((tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=2)
    stretches=np.linalg.svd(ds@np.linalg.inv(dm),compute_uv=False)
    gaps=[np.linalg.norm(vertices[i]-(1-t)*vertices[j]-t*vertices[k]) for (i,j,k),t in mesh['stitches']]
    targets={c['vertex']:c['target'] for c in state['constraints']}
    target=np.asarray([targets[i] for i in range(ba,bb)])
    errors=points[ba:bb]-target
    prior=np.asarray(previous['positions']) if previous is not None else points
    requested=target-prior[ba:bb]
    return dict(seam_max_m=float(max(gaps)),maximum_stretch=float(stretches.max()),
        minimum_stretch=float(stretches.min()),
        cloth_max_speed_m_s=float(np.linalg.norm(np.asarray(state['velocities'])[a:b],axis=1).max()),
        displacement_max_m=float(np.linalg.norm(vertices-prior[a:b],axis=1).max()),
        body_max_coordinate_error_m=float(np.abs(errors).max()),
        body_max_euclidean_error_m=float(np.linalg.norm(errors,axis=1).max()),
        body_error_squared_m2=float(np.sum(errors*errors)),
        requested_body_displacement_squared_m2=float(np.sum(requested*requested)))


class PhaseChecks:
    def __init__(self,policy,motion_count,initialization_plan=None,maximum_initialization_steps=None):
        self.policy=policy;self.motion_count=motion_count;self.count=0
        self.window=StabilityWindow(continuous_window_policy(policy['dt'],policy['static_seconds'],policy['maximum_settling_seconds']))
        self.issues=[];self.missing=[];self.last=None;self.initialized=False;self.motion_first=None
        self.phase_steps=dict(initialization=0,static=0,motion=0)
        self.maxima=dict(seam_max_m=0.,body_max_coordinate_error_m=0.,maximum_stretch=0.)
        from .initialization_relaxation import RelaxationAudit
        self.relaxation=(RelaxationAudit(initialization_plan,maximum_initialization_steps)
                         if initialization_plan is not None else None)

    def consume(self,state,metrics,geometry,full_controls):
        index=state['sequence'];phase=state['phase'];step=state['phase_step'];p=self.policy
        if index!=self.count:raise ValueError('noncontiguous phase observations')
        if not all(np.isfinite(v) for v in metrics.values()):raise ValueError('nonfinite physical measurement')
        if self.relaxation:self.relaxation.consume(state)
        self.count+=1
        if index:self.phase_steps[phase]+=1
        violations=[];available=geometry is not None and geometry.get('status')=='MEASURED'
        if available:
            g=geometry['geometry']
            for name in ('body_triangle_intersections','nonadjacent_cloth_intersections'):
                if type(g.get(name)) is not int or g[name]<0:raise ValueError('invalid independent surface count')
                if g[name]:violations.append(name)
        else:self.missing.append(dict(step=index,evidence='surface_intersections'))
        # Check geometry throughout initialization, but open seams may still
        # close. Large seam gap or transient stretch alone is not a hard stop.
        if index and phase!='initialization':
            if not self.initialized:raise ValueError('physical phase before verified initialization endpoint')
            if metrics['seam_max_m']>p['static_seam_max_m' if phase=='static' else 'motion_seam_max_m']:
                violations.append('seam_gap')
            if metrics['maximum_stretch']>p['stretch_max']:violations.append('material_stretch')
            if phase=='static':
                if metrics['body_max_coordinate_error_m']>p['body_static_error_m']:violations.append('static_body_error')
                if metrics['displacement_max_m']>p['motion_spike_m'] or metrics['cloth_max_speed_m_s']>p['motion_spike_m']/p['dt']:
                    violations.append('static_motion_spike')
                quiet=metrics['cloth_max_speed_m_s']<=p['speed_max_m_s'] and metrics['displacement_max_m']<=p['displacement_max_m']
                if self.window.phase not in ('ready','failed'):
                    self.window.observe(quiet=bool(quiet),safe=bool(available and not violations))
            else:
                if not self.window.summary()['ready']:raise ValueError('motion before continuous static window')
                if metrics['body_max_coordinate_error_m']>p['body_motion_error_m']:violations.append('motion_body_error')
                d2=metrics['requested_body_displacement_squared_m2'];e2=metrics['body_error_squared_m2']
                if e2>(1e-20 if d2<=1e-20 else d2*p['body_relative_l2_error']**2+1e-20):
                    violations.append('aggregate_body_progress')
                if d2>1e-20 and self.motion_first is None:self.motion_first=step
        if violations:self.issues.append(dict(step=index,phase=phase,violations=violations))
        self.last=dict(phase=phase,step=step,metrics=metrics,geometry_available=available,
            violations=violations,full_controls=bool(full_controls))
        for key in self.maxima:self.maxima[key]=max(self.maxima[key],metrics[key])

    def stage_ready(self,phase,step):
        if self.last is None or (phase,step)!=(self.last['phase'],self.last['step']):
            raise ValueError('stage readiness requires the current completed interval')
        if phase=='initialization':
            m=self.last['metrics'];p=self.policy
            ready=(not self.issues and not self.missing and self.last['full_controls'] and
                m['seam_max_m']<=p['static_seam_max_m'] and m['maximum_stretch']<=p['stretch_max'] and
                m['body_max_coordinate_error_m']<=p['body_static_error_m'])
            if self.relaxation:
                ready=ready and self.relaxation.released_endpoint() and (
                    m['cloth_max_speed_m_s']<=p['speed_max_m_s'] and
                    m['displacement_max_m']<=p['displacement_max_m'])
            self.initialized=bool(ready)
            return self.initialized
        if phase=='static':return bool(self.window.summary()['ready'] and not self.issues and not self.missing)
        raise ValueError('motion uses exact source pose count, not conditional readiness')

    def stage_outcome(self,phase,step):
        """Classify retained requirements, not suspicions or optional residuals.

        Open seams during initialization remain pending. In contrast, the
        existing all-interval geometry policy cannot erase a verified violation
        by waiting for a later clean frame. Missing required geometry is an
        evidence gap, never a claim that the solver physics failed.
        """
        from .adapter_schedule import outcome
        if self.last is None or (phase,step)!=(self.last['phase'],self.last['step']):
            raise ValueError('stage outcome requires the current completed observation')
        if self.issues:
            return outcome('VERIFIED_FAILURE','A retained mandatory requirement violation prevents stage acceptance.',
                dict(first_violation=self.issues[0],violation_samples=len(self.issues)))
        if self.missing:
            return outcome('EVIDENCE_UNAVAILABLE','Required surface evidence is unavailable; retain the prefix for checker review.',
                dict(first_missing=self.missing[0],missing_samples=len(self.missing)))
        ready=self.stage_ready(phase,step)
        pending=[]
        if not ready and phase=='initialization':
            m=self.last['metrics'];p=self.policy
            if not self.last['full_controls']:pending.append('target_controls_not_restored')
            if m['seam_max_m']>p['static_seam_max_m']:pending.append('open_seams')
            if m['maximum_stretch']>p['stretch_max']:pending.append('material_stretch')
            if m['body_max_coordinate_error_m']>p['body_static_error_m']:pending.append('body_target_error')
            if self.relaxation:
                if not self.relaxation.released_endpoint():pending.append('assistance_not_released')
                if m['cloth_max_speed_m_s']>p['speed_max_m_s'] or m['displacement_max_m']>p['displacement_max_m']:
                    pending.append('closed_but_unquiet' if m['seam_max_m']<=p['static_seam_max_m'] else 'assembly_still_moving')
        return outcome('READY' if ready else 'PENDING',
            'Observed stage conditions satisfied.' if ready else 'Recoverable readiness conditions not yet satisfied.',
            dict(pending_conditions=pending,scope='Observed readiness only; no heuristic cancellation or relaxed acceptance.'))

    def short_ready(self,minimum):
        n=self.phase_steps['motion']
        # Prefix count is motion frames, never total initialization steps.
        return n>=minimum and ((self.motion_first is not None and n>self.motion_first) or n==self.motion_count)

    def summary(self,expected):
        issues=list(self.issues)
        if self.count!=expected:issues.append(dict(error='incomplete state count'))
        if not self.initialized or not self.window.summary()['ready']:issues.append(dict(error='missing initialization or continuous stability window'))
        if self.motion_first is None or self.phase_steps['motion']<=self.motion_first:
            issues.append(dict(error='short prefix lacks an actual body motion and subsequent interval'))
        return dict(status='BINDING_REJECTED' if issues or self.missing else 'TARGET_BINDING_VERIFIED',
            states=self.count,expected_states=expected,phase_steps=dict(self.phase_steps),issues=issues,
            missing_evidence=list(self.missing),stability_window=self.window.summary(),maxima=dict(self.maxima),
            initialization_relaxation=self.relaxation.summary() if self.relaxation else None,
            scene_accepted=False,physics_certified=False)
