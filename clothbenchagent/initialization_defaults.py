"""Historical experimental settings, not defaults for autonomous task authors.

Kept separately for reproducible legacy campaigns. New method components
require explicit task parameters and do not import this module.
"""


def legacy_policy(mode='ramp', target='gravity'):
    return dict(mode=mode, target=target, dt=.04, min_dt=.005,
        initial_stiffness=1. if mode == 'ramp' else 100., maximum_stiffness=100.,
        stiffness_factor=10., seam_max_m=.002, speed_max_m_s=.05,
        displacement_max_m=.002, body_error_max_m=1e-6,
        stretch_max=1.134*1.005, stable_steps=3, free_window_s=.20,
        gravity_m_s2=[0., -9.81, 0.], gravity_increment=.25,
        motion_spike_m=.03, stall_relative_progress=.02)
