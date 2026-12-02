"""Separately pinned observation-only build for fixed tetrahedral obstacles.

This does not change the legacy shell build identity. It adds an integrator
entry witness for common shell/mass/force inputs when every volume node is
constrained. No claim of consumed dynamic-volume rest-basis observation.
"""
BINARY='7924b2d7b37729c7bf4c660c2ffa95aa21678f64c7d7263d14da7df69f4fc786'
IMPLICIT_OVERLAY='0b8db6b97eebff82926efad74a8b84abb3b175b730b67f585985ddb066c98cf9'


def identity():
    from .cipc_state_port import identity as shell_identity
    value=shell_identity()
    value.update(port_id='cipc-ie-fixed-volume-state-v1',binary_sha256=BINARY,
        fixed_volume_input_witness=True,
        scope='fresh shells and fully stationary tetrahedral obstacles; not dynamic-volume consumed rest-basis proof')
    value['overlay_hashes']['FEM/Shell/IMPLICIT_EULER.h']=IMPLICIT_OVERLAY
    return value
