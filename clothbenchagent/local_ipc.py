"""Private local transport, independent of the experiment data filesystem.

exFAT/network data volumes need not support Unix sockets. Keep only the tiny
live channel on local /tmp; retain data and channel receipts in the run folder.
"""
import contextlib
import os
from pathlib import Path
import socket
import stat
import tempfile

from .contracts.scene_package import immutable_json


class InfrastructureUnavailable(RuntimeError):
    def __init__(self,message,code='infrastructure_unspecified',before_execution=False,os_errno=None):
        super().__init__(message)
        self.code=code
        self.before_execution=before_execution
        self.os_errno=os_errno


@contextlib.contextmanager
def channel(receipt):
    receipt=Path(receipt)
    try:root=Path(tempfile.mkdtemp(prefix='cba-native-ipc-',dir='/tmp'))
    except OSError as exc:
        raise InfrastructureUnavailable('local transport allocation failed: '+str(exc),'local_transport_allocation_failed',True,exc.errno)
    initial=root.lstat();identity=(initial.st_dev,initial.st_ino,initial.st_uid)
    immutable_json(receipt,dict(path=str(root),device=identity[0],inode=identity[1],uid=identity[2],
        origin='owner_local_ephemeral_transport',data_location='native output remains in experiment directory'))
    try:
        if root!=root.resolve() or initial.st_uid!=os.getuid() or stat.S_IMODE(initial.st_mode)!=0o700:
            raise InfrastructureUnavailable('private local transport directory is not secure','transport_directory_insecure',True)
        # Check transport availability before spending a model call or starting
        # the solver. No network service or credential is opened.
        probe=root/'probe.sock'
        try:
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:listener.bind(str(probe))
        except OSError as exc:raise InfrastructureUnavailable('local Unix socket unavailable: '+str(exc),'local_socket_unavailable',True,exc.errno)
        finally:
            if probe.exists() and stat.S_ISSOCK(probe.lstat().st_mode):probe.unlink()
        yield root
    finally:
        current=root.lstat()
        if root!=root.resolve() or (current.st_dev,current.st_ino,current.st_uid)!=identity:
            raise InfrastructureUnavailable('transport directory identity changed; refusing cleanup','transport_identity_changed')
        endpoint=root/'rpc.sock'
        if endpoint.exists():
            if not stat.S_ISSOCK(endpoint.lstat().st_mode):raise InfrastructureUnavailable('unexpected transport object retained','transport_cleanup_obstruction')
            endpoint.unlink()
        # Never recurse: unexpected files are retained for diagnosis.
        root.rmdir()
        immutable_json(receipt.with_name(receipt.stem+'_cleanup.json'),dict(status='REMOVED_OWN_EPHEMERAL_CHANNEL',path=str(root)))
