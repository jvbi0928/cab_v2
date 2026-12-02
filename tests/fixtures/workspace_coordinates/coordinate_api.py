"""Synthetic library for coding-tool tests; NOT a cloth solver or target driver.

The input uses a screen-style vertical axis. World vertical increases in the
opposite direction. Scale acts on local points before the world origin offset.
"""
import math


def to_world(points, scale, origin):
    def pair(row):
        if not isinstance(row,list) or len(row)!=2 or any(type(v) not in (int,float) or not math.isfinite(v) for v in row):
            raise ValueError('finite two-dimensional coordinates required')
        return row
    sx,sy=pair(scale);ox,oy=pair(origin)
    if not isinstance(points,list):raise ValueError('point list required')
    return [[ox+sx*pair(p)[0],oy-sy*pair(p)[1]] for p in points]
