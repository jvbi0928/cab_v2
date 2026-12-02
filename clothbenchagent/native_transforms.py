"""Axis-angle validation for the exposed native loaders, without rewriting operands.

The registered C-IPC shell/garment loaders pass the raw axis to Eigen.
Exactly zero angle gives identity even for a zero axis. A nonzero angle needs
a unit axis in this port; zero-angle acceptance does not authorize a loader
or change the registered build's capability scope.
"""
from .contracts.scene_package import number


def validate_axis_angle(axis, angle):
    angle = number(angle)
    if len(axis) != 3 or any(abs(number(v)) > 1e6 for v in axis):
        raise ValueError('bounded three-component rotation axis required')
    if abs(angle) > 36000:
        raise ValueError('rotation angle exceeds reviewed safety range')
    if angle != 0 and abs(sum(v*v for v in axis)-1) > 1e-8:
        raise ValueError('nonzero rotation requires a unit native rotation axis')
