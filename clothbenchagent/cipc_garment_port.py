"""Pinned existing sewn-shell build, separate from the fresh-shell witness.

This build includes an explicit seam collision policy as well as observers.
It is NOT an untouched upstream binary or an observation-only numerical change.
"""
from pathlib import Path
from .contracts.strict_io import load
from .contracts.scene_package import file_digest,digest

PORT='cipc-sewn-shell-rpc-v1'
BINARY='bc25e52df8adfe32514739661219622de1c8df2a8a00fd1ec9474cacf78a54cd'
SEAMS='961fdea660db4ceeebdf97c5af70da535fdad86d0daa17411c69ed242ccb12e5'


def verify(repository,build,seam_reader):
    from tools.prepare_cipc_garment_overlay import verify_reviewed_overlay
    build=Path(build);seam_reader=Path(seam_reader)
    manifest=load(build/'build_manifest.json');result=load(build/'build_result.json')
    binaries=list(build.glob('JGSL*.so'))
    if len(binaries)!=1 or file_digest(binaries[0])!=BINARY:raise ValueError('unreviewed sewn-shell native binary')
    if result.get('status')!='BUILT' or result.get('sha256')!=BINARY or result.get('sources_unchanged_during_build') is not True:
        raise ValueError('sewn-shell build provenance invalid')
    for p,sha in manifest['source_hashes'].items():
        if file_digest(p)!=sha:raise ValueError('compiled sewn-shell source changed: '+p)
    verify_reviewed_overlay(repository,manifest['source_hashes'])
    sr=load(seam_reader/'build_result.json');sb=list(seam_reader.glob('CBA_SEAMS*.so'))
    if len(sb)!=1 or sr.get('status')!='BUILT' or sr.get('sha256')!=SEAMS or file_digest(sb[0])!=SEAMS or Path(sr['binary']).resolve()!=sb[0].resolve():
        raise ValueError('unreviewed native seam reader')
    return dict(port_id=PORT,binary_sha256=BINARY,seam_reader_sha256=SEAMS,
        source_digest=digest(manifest['source_hashes']),
        seam_collision_policy='weighted-seam-endpoints-v1',
        scope='Sewn shells and prescribed body targets; actual entry/completion witness. No dynamic volume or physical correctness certification.',
        numerical_provenance='Existing reviewed seam collision changes plus native damping. Not pristine upstream or merely observation-only.')
