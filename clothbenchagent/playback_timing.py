"""Actual sample clocks -> explicit sample-and-hold playback, no new states."""
from fractions import Fraction
from functools import reduce
from math import gcd

from .contracts.scene_package import number


def times(info):
    n=info['steps']
    if type(n) is not int or n<0 or n==0 and info.get('diagnostic_only') is not True:
        raise ValueError('complete positive native step count required; initial-only display is diagnostic')
    result=info.get('native_times')
    if result is None:result=[i*number(info['dt']) for i in range(n+1)]
    if not isinstance(result,list) or len(result)!=n+1 or result[0]!=0:raise ValueError('complete initial-to-final native clock required')
    for a,b in zip(result,result[1:]):
        if number(b)<=number(a):raise ValueError('native playback clock must strictly increase')
    if abs(result[-1]-number(info['duration']))>1e-8:raise ValueError('native duration differs from sample clock')
    return result


def schedule(info):
    clock=times(info);durations=[b-a for a,b in zip(clock,clock[1:])]+[number(info['dt'])]
    if any(d<=0 for d in durations):raise ValueError('positive display hold required')
    rational=[Fraction(d).limit_denominator(1000000) for d in durations]
    if any(abs(float(q)-d)>1e-9 for q,d in zip(rational,durations)):raise ValueError('playback timebase cannot represent native clock')
    denominator=1
    for q in rational:
        denominator=denominator*q.denominator//gcd(denominator,q.denominator)
        if denominator>1000000:raise ValueError('playback timebase exceeds bounded encoder capability')
    units=[q.numerator*(denominator//q.denominator) for q in rational]
    quantum=reduce(gcd,units);rate=Fraction(denominator,quantum)
    holds=[u//quantum for u in units]
    if rate>1000 or sum(holds)>200000:raise ValueError('exact playback exceeds encoder rate/frame allowance; native data remain retained')
    starts=[];cursor=1
    for hold in holds:starts.append(cursor);cursor+=hold
    return dict(mode='sample_and_hold_no_geometry_interpolation',fps=rate.numerator,fps_base=rate.denominator,
        holds=holds,starts=starts,encoded_frames=sum(holds),native_frames=len(clock),
        video_duration_s=float(Fraction(sum(holds),1)/rate),last_sample_hold_s=durations[-1])
