"""Conservative engineering sewing gates, separate from formal scene acceptance."""
import math


def sewing_checks(records, requested_steps, dt, gates, execution_complete, initial_binding_passed):
    def bounded(value, upper):
        return type(value) in (int,float) and math.isfinite(value) and 0 <= value <= upper
    last=records[-1] if records else None
    checks={k:bool(last and bounded(last.get(k),gates[k]))
            for k in ('seam_max_m','body_max_error_m','maximum_stretch','cloth_max_speed_m_s')}
    checks.update({k:bool(last and last.get('geometry') and bounded(last['geometry'].get(k),gates[k]))
                   for k in ('body_triangle_intersections','nonadjacent_cloth_intersections')})
    checks['execution_complete']=bool(execution_complete and len(records)==requested_steps+1)
    checks['initial_native_binding']=initial_binding_passed is True
    checks['ordered_native_clock']=bool(records and all(r.get('step')==i and bounded(abs(r.get('time_s',float('inf'))-i*dt),1e-9)
        for i,r in enumerate(records)))
    checks['all_steps_converged_with_collision']=bool(len(records)>1 and all(
        r.get('native_step',{}).get('available') is True and r['native_step'].get('sequence')==i
        and r['native_step'].get('converged') is True and r['native_step'].get('collision_enabled') is True
        and r['native_step'].get('h')==dt
        and bounded(r['native_step'].get('residual'),r['native_step'].get('tolerance',-1))
        for i,r in enumerate(records) if i))
    checks['all_exported_stretches_within_limit']=bool(records and all(bounded(r.get('maximum_stretch'),gates['maximum_stretch']) for r in records))
    checks['all_body_targets_held']=bool(records and all(bounded(r.get('body_max_error_m'),gates['body_max_error_m']) for r in records))
    checks['initial_geometry_clear']=bool(records and records[0].get('geometry') and all(
        records[0]['geometry'].get(k)==0 for k in ('body_triangle_intersections','nonadjacent_cloth_intersections')))
    return checks
