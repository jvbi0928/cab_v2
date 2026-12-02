"""Recompute actual clamp membership, targets, and positions from raw state."""
import math
from clothbenchagent.cipc_shell_driver import selected_regions
from clothbenchagent.cipc_target_motion import displacement


def audit_frame(config,spec,rest,snapshot,components,step,tolerance=1e-6,previous_snapshot=None):
    tracks={(t['object_id'],t['region_index']):t for t in (spec.get('clamp_motion') or {}).get('trajectories',[])}
    profile=spec.get('clamp_acceptance')
    if profile:
        if (profile['profile']!='cipc-moving-dbc-l2-v1' or profile['relative_position_residual']!=.01 or
                not 0<profile['absolute_vertex_cap_m']<=.01 or profile['target_tolerance_m']!=1e-6 or
                profile['absolute_l2_floor_m']!=1e-6): raise ValueError('unregistered native clamp acceptance profile')
        if step and previous_snapshot is None: raise ValueError('native MDBC progress requires the actual preceding frame')
    constraints={int(row[1]):row[2:] for row in snapshot['constraints']}
    if len(constraints)!=len(snapshot['constraints']): raise ValueError('duplicate native constraints')
    findings=[]; ok=True
    for obj in config['objects']:
        if obj['mode']!='dynamic_constraint': continue
        oid=obj['object_id']; component=next(c for c in components if c['object_id']==oid)
        a,_,b,_=component['range']; points=rest[oid]['vertices']
        regions=selected_regions(points,obj['constraint_boxes'])
        expected={a+v for region in regions for v in region}
        actual={v for v in constraints if a<=v<b}
        membership=actual==expected; ok &= membership
        for index,region in enumerate(regions):
            key=(oid,index); delta=displacement(tracks[key],step) if key in tracks else [0,0,0]
            target_error=position_error=0.; mean=[0.,0.,0.]
            for vertex in region:
                global_id=a+vertex; goal=[x+d for x,d in zip(points[vertex],delta)]
                position=snapshot['nodes'][global_id]['position']
                for k in range(3): mean[k]+=(position[k]-points[vertex][k])/len(region)
                if global_id not in constraints:
                    target_error=None; break
                target_error=max(target_error,math.sqrt(sum((x-y)**2 for x,y in zip(goal,constraints[global_id]))))
                position_error=max(position_error,math.sqrt(sum((x-y)**2 for x,y in zip(goal,position))))
            position_limit=profile['absolute_vertex_cap_m'] if profile and key in tracks else tolerance
            valid=membership and target_error is not None and target_error<=tolerance and position_error<=position_limit
            ok &= valid
            findings.append({'object_id':oid,'region_index':index,'step':step,'vertex_count':len(region),
                'exact_membership':membership,'expected_displacement_m':delta,'actual_mean_displacement_m':mean,
                'max_native_target_error_m':target_error,'max_actual_position_error_m':position_error,
                'absolute_vertex_cap_m':position_limit,'valid':valid})
    if profile:
        # This is the same unweighted all-DBC L2 norm used by native code.
        current2=initial2=0.
        for vertex,target in constraints.items():
            current=snapshot['nodes'][vertex]['position']
            prior=previous_snapshot['nodes'][vertex]['position'] if step else current
            current2+=sum((x-y)**2 for x,y in zip(current,target))
            initial2+=sum((x-y)**2 for x,y in zip(prior,target))
        residual=math.sqrt(current2); allowance=.01*math.sqrt(initial2)+profile['absolute_l2_floor_m']
        valid=residual<=allowance; ok &= valid
        findings.append({'scope':'all_native_DBCs','step':step,'actual_position_residual_l2_m':residual,
            'initial_target_gap_l2_m':math.sqrt(initial2),'allowed_position_residual_l2_m':allowance,'valid':valid})
    if spec.get('clamp_motion') and not findings: raise ValueError('motion without actual partial-clamp evidence')
    return bool(ok),findings
