"""Read-only historical evidence, never a way to resume an obsolete owner."""
import hashlib
import zipfile

from pathlib import Path
from .agent_workspace import Workspace, inventory, ROOT
from .contracts.scene_package import file_digest
from .contracts.strict_io import load


def verify_implementation(archive_path, expected):
    if archive_path.is_symlink():raise ValueError('redirected implementation archive')
    with zipfile.ZipFile(str(archive_path)) as archive:
        names=archive.namelist()
        if len(names)!=len(set(names)) or set(names)!=set(expected):
            raise ValueError('archived implementation inventory mismatch')
        for name,sha in expected.items():
            if archive.getinfo(name).file_size>8*1024**2 or hashlib.sha256(archive.read(name)).hexdigest()!=sha:
                raise ValueError('archived implementation hash mismatch: '+name)


class ArchivedReadOnlyWorkspace(Workspace):
    def verify(self):
        if load(self.owner/'authority.json')!=self.authority:raise ValueError('archive authority changed')
        verify_implementation(self.owner/'frozen_implementation.zip',self.authority['implementation'])
        actual=inventory(self.root/'source',dict(self.limits,max_file_bytes=2*1024**2,
            max_work_bytes=64*1024**2,max_work_files=4096))
        if {k:v['sha256'] for k,v in actual.items()}!={k:v['sha256'] for k,v in self.authority['source_inventory'].items()}:
            raise ValueError('archived source snapshot changed')
        if self.authority.get('knowledge_snapshot'):
            from .contracts.scene_package import file_digest
            if file_digest(self.owner/'knowledge_snapshot.json')!=self.authority['knowledge_snapshot']['sha256']:
                raise ValueError('archived knowledge snapshot changed')

    def verify_component_observations(self):
        """Verify historical producers without pretending to execute them.

        Archived framework bytes must match BOTH the component registration
        and the verified implementation archive. Dependencies absent from that
        archive (external code/data/runtime and old tool scripts) still require
        their original live hash. Current observation code replays old data;
        this is not permission to run components or resume a historical owner.
        """
        self.verify()
        config=self.authority['components']
        if config.get('schema_version')!='workspace-components-v1':raise ValueError('unknown component registration')
        implementation=self.authority['implementation']
        for path,sha in config['files'].items():
            p=Path(path)
            relative=p.relative_to(ROOT).as_posix() if ROOT in p.parents else None
            if relative in implementation:
                if implementation[relative]!=sha:
                    raise ValueError('archived component and implementation identities disagree: '+path)
            elif file_digest(path)!=sha:
                raise ValueError('unarchived component dependency changed: '+path)

    def _readonly(self,*args,**kwargs):
        raise ValueError('historical workspace is read-only; no authoring, dispatch or simulation execution')

    dispatch=_readonly
    _perform=_readonly
    start_job=_readonly
