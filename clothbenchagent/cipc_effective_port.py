"""Reviewed CIPC implicit-shell quantity mapping, not a universal solver alias.

Admission is restricted to the inspected native sources and compiled binary.
This gravity mapping is valid for the controlled shell bridge's gravity-only
body force path. Wind/extra body-force drivers require a different port.
"""
from pathlib import Path
from .contracts.scene_package import file_digest
from .contracts.strict_io import load

PORT_ID='cipc-ie-gravity-only-v1'
BINARY='29532f60dbf336525334d6403db86cc3f0da4426ae45778219751a4c91610211'
SOURCES={
    'Library/FEM/IPC.h':'6f51601c613bbe4aa8ca8a300fc78aa43860f67cc1584bcbc9edb7e262bbcf3b',
    'Library/FEM/Shell/IMPLICIT_EULER.h':'779bb50ad366ccb9e78c63960ca145362dd8640a66d25110dca2e2edc56684bf',
    'Library/FEM/Shell/DISCRETE_SHELL.h':'811d42556ca38add7500a4f6b24c25d3304a6c35e420dd13d9025683c54da5fd',
    'Library/FEM/Shell/CBA_OBSERVATION.h':'712876190e7307a02d4476140e1363c6be16a538a2fc9f6c0c31e98aca5b1a21',
    'Python/Drivers/FEMDiscreteShellBase.py':'cb55d470a0b102c2b648d63a868ab1bf223b8def8dd14bcf6a69fccb6d8ae364'}


def identity(port_id=PORT_ID):
    if port_id!=PORT_ID:
        from . import cipc_state_port
        if port_id!=cipc_state_port.PORT_ID:raise ValueError('unregistered native effective-quantity port')
        return cipc_state_port.identity()
    return {'port_id':PORT_ID,'binary_sha256':BINARY,'source_hashes':dict(SOURCES)}


def verify(repository,build,port_id=PORT_ID):
    if port_id!=PORT_ID:
        from . import cipc_state_port
        if port_id!=cipc_state_port.PORT_ID:raise ValueError('unregistered native effective-quantity port')
        return cipc_state_port.verify(repository,build)
    repository,build=Path(repository),Path(build)
    binaries=list(build.glob('JGSL*.so'))
    if len(binaries)!=1 or file_digest(binaries[0])!=BINARY:raise ValueError('effective port binary has not been reviewed')
    manifest=load(build/'build_manifest.json');result=load(build/'build_result.json')
    if result['status']!='BUILT' or result['sha256']!=BINARY or manifest.get('include_overlay'):
        raise ValueError('effective port requires the original reviewed source-bound build')
    for name,sha in SOURCES.items():
        p=repository/name
        if p.is_symlink() or file_digest(p)!=sha:raise ValueError('effective port native source changed: '+name)
        if name.startswith('Library/') and manifest['source_hashes'].get(str(p))!=sha:
            raise ValueError('reviewed source was not part of the compiled build')
    return identity()
