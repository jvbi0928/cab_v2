"""Declared seam quality, separate from physical springs and collision adjacency.

These are engineering acceptance policies, not paper-certified universal limits.
Constraint statistics retain duplicates and are NOT seam-arclength weighted.
"""
import math

DEFAULT_SEAM_QUALITY = 'strict-2mm-v1'
SEAM_QUALITY_POLICIES = (DEFAULT_SEAM_QUALITY, 'dynamic-3mm-v1')


def seam_quality_policy(name=DEFAULT_SEAM_QUALITY):
    if name not in SEAM_QUALITY_POLICIES:
        raise ValueError('unregistered seam quality policy')
    return dict(name=name, initialization_max_m=.002, static_max_m=.002,
                motion_target_m=.002, motion_max_m=.003 if name=='dynamic-3mm-v1' else .002,
                geometry_closure_m=.002,
                basis='engineering candidate for nominal 10 mm cloth mesh; not a universal physical constant')


def validate_seam_quality(value, initialization_policy=None):
    if not isinstance(value,dict) or value!=seam_quality_policy(value.get('name')):
        raise ValueError('seam quality thresholds differ from declared policy')
    if initialization_policy is not None and initialization_policy['seam_max_m']!=value['initialization_max_m']:
        raise ValueError('seam quality policy must preserve the 2 mm initialization gate')
    return value


def geometry_tolerance(request):
    """Legacy requests retain their original geometry tolerance, not a new default."""
    original=request['policy']['seam_max_m']
    declared=request.get('geometry_seam_tolerance_m',original)
    quality=(request.get('dynamics') or {}).get('seam_quality_policy')
    if quality is not None:
        validate_seam_quality(quality,request['policy'])
        if declared!=quality['geometry_closure_m']:
            raise ValueError('seam quality must not relax collision classification')
    if type(declared) not in (int,float) or not math.isfinite(declared) or declared<=0 or declared!=original:
        raise ValueError('geometry closure differs from original initialization tolerance')
    return declared


def seam_limit(phase,initialization_policy,quality=None):
    if quality is None:return initialization_policy['seam_max_m']
    validate_seam_quality(quality,initialization_policy)
    return quality['motion_max_m'] if phase=='body_motion' else quality['static_max_m']


def quality_evidence(maximum,phase,initialization_policy,quality):
    validate_seam_quality(quality,initialization_policy)
    limit=seam_limit(phase,initialization_policy,quality)
    target=quality['motion_target_m'] if phase=='body_motion' else limit
    if type(maximum) not in (int,float) or not math.isfinite(maximum) or maximum<0:
        state='invalid'
    elif maximum>limit:state='exceeds_limit'
    elif maximum>target:state='warning'
    else:state='within_target'
    return dict(policy=quality['name'],phase=phase,target_m=target,limit_m=limit,
                maximum_m=maximum,state=state)


def seam_groups(panel_mesh,stitches):
    """Bind human-readable seam locations to the exact native constraint order."""
    expected=[[a,b,c,t] for (a,b,c),t in stitches]
    if panel_mesh.get('constraints')!=expected:
        raise ValueError('panel seam constraints differ from native stage')
    groups=[];covered=[]
    for item in panel_mesh['seams']:
        start=item['constraint_start'];count=item['constraint_count']
        if type(start) is not int or type(count) is not int or start<0 or count<1 or start+count>len(expected):
            raise ValueError('invalid seam constraint range')
        covered.extend(range(start,start+count))
        groups.append({k:item[k] for k in ('id','panels','edges','constraint_start','constraint_count')})
    if sorted(covered)!=list(range(len(expected))) or len({g['id'] for g in groups})!=len(groups):
        raise ValueError('seam groups must cover each native constraint exactly once')
    return groups


def statistics(gaps):
    values=sorted(gaps);n=len(values)
    if not n or any(type(x) not in (int,float) or not math.isfinite(x) or x<0 for x in values):
        raise ValueError('finite nonempty seam gap samples required')
    def percentile(q):
        x=(n-1)*q;low=int(x);high=min(low+1,n-1)
        return values[low]+(values[high]-values[low])*(x-low)
    return dict(count=n,maximum_m=values[-1],rms_m=math.sqrt(sum(x*x for x in values)/n),
                p50_m=percentile(.5),p90_m=percentile(.9),p95_m=percentile(.95),p99_m=percentile(.99),
                above_2mm=sum(x>.002 for x in values),above_3mm=sum(x>.003 for x in values))


def diagnostics(points,stitches,groups=()):
    gaps=[]
    for (a,b,c),t in stitches:
        if any(type(i) is not int or i<0 or i>=len(points) for i in (a,b,c)) or not 0<=t<=1:
            raise ValueError('invalid native seam constraint')
        gaps.append(math.sqrt(sum((points[a][j]-(1-t)*points[b][j]-t*points[c][j])**2 for j in range(3))))
    result=statistics(gaps)
    maximum_index=max(range(len(gaps)),key=lambda i:gaps[i])
    (a,b,c),t=stitches[maximum_index]
    result.update(metric='euclidean_weighted_stitch_gap',weighting='native constraint count; duplicates retained',
                  gaps_m=gaps,maximum_constraint_index=maximum_index,
                  maximum_constraint=[a,b,c,t],maximum_source_position_m=list(points[a]),
                  maximum_target_position_m=[(1-t)*points[b][j]+t*points[c][j] for j in range(3)],groups=[])
    for group in groups:
        start=group['constraint_start'];end=start+group['constraint_count']
        result['groups'].append(dict(group,statistics=statistics(gaps[start:end])))
    return result


def quality_history(rows,dt):
    """Report warning duration/consecutive streaks without turning them into passes."""
    warnings=[r for r in rows if r['seam_quality']['state']=='warning']
    longest=current=0;last=None
    for row in rows:
        if row['seam_quality']['state']=='warning':
            current=current+1 if last is not None and row['step']==last+1 else 1
            longest=max(longest,current);last=row['step']
        else:current=0;last=None
    result=dict(warning_steps=[r['step'] for r in warnings],warning_duration_s=len(warnings)*dt,
                longest_warning_streak_steps=longest,longest_warning_streak_s=longest*dt,
                maximum_warning_gap_m=max((r['seam_max_m'] for r in warnings),default=0.),
                failed_steps=[r['step'] for r in rows if r['seam_quality']['state'] in ('invalid','exceeds_limit')])
    by_group={}
    for row in rows:
        for group in row.get('seam_diagnostics',{}).get('groups',[]):
            maximum=group['statistics']['maximum_m'];q=row['seam_quality']
            state='exceeds_limit' if maximum>q['limit_m'] else 'warning' if maximum>q['target_m'] else 'within_target'
            entry=by_group.setdefault(group['id'],dict(
                id=group['id'],panels=group['panels'],edges=group['edges'],rows=[]))
            entry['rows'].append(dict(step=row['step'],seam_max_m=maximum,seam_quality=dict(state=state)))
    result['per_seam']=[]
    for key in sorted(by_group):
        entry=by_group[key];samples=entry.pop('rows')
        history=quality_history(samples,dt);history.pop('per_seam')
        result['per_seam'].append(dict(entry,history=history))
    return result
