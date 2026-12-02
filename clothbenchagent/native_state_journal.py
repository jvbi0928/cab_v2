"""Committed byte ranges of paired native records, independent of solver physics.

The native worker alone writes this journal. A seal is not a solver restart
checkpoint or a task pass. Bytes beyond the atomic head are never observations.
"""
import hashlib
import math
import os
from pathlib import Path

from .contracts.strict_io import canonical,exact_fields,load,loads
from .contracts.scene_package import digest,file_digest

PROTOCOL='native-step-checkpoints-v1'
HEAD='checkpoint_head.json'
JOURNAL='checkpoint_journal.jsonl'
DATA=('states.jsonl','raw_states.jsonl')
MAX_RECORD=64*1024**2
MAX_SEAL=128*1024
MAX_STATES=10001


def regular(root,name):
    p=Path(root)/name
    if any(q.is_symlink() for q in (p,)+tuple(p.parents)) or not p.is_file():
        raise ValueError('missing or redirected checkpoint file')
    return p


def state_header(state,index,last_time):
    if not isinstance(state,dict) or type(state.get('sequence')) is not int or state['sequence']!=index:
        raise ValueError('checkpoint requires contiguous actual state sequence')
    t=state.get('time')
    if type(t) not in (int,float) or not math.isfinite(t) or t<0 or last_time is not None and t<=last_time:
        raise ValueError('checkpoint requires finite increasing actual times')
    if state.get('terminated') is not False or index>0 and state.get('completed') is not True:
        raise ValueError('incomplete/terminated native step cannot be committed')
    return t


def atomic_head(root,value):
    root=Path(root);temp=root/'checkpoint_head.pending'
    with temp.open('xb') as out:
        out.write(canonical(value));out.flush();os.fsync(out.fileno())
    temp.replace(root/HEAD)
    # Persist the rename as well as file contents on the supporting local FS.
    fd=os.open(str(root),os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


class CheckpointIndex:
    def __init__(self,root,identity):
        self.root=Path(root);self.identity=identity;self.count=0;self.previous=None;self.time=None
        self.index=(self.root/JOURNAL).open('xb')
        self.ends={name:0 for name in DATA}

    def prepare(self,state,raw):
        if self.count>=MAX_STATES:raise ValueError('checkpoint state allowance exhausted')
        state_header(state,self.count,self.time)
        if not isinstance(raw,dict) or any(len(v)>256 for v in (state,raw)):
            raise ValueError('bounded explicit native record fields required')

    def commit(self,state,raw,encoded,streams):
        # Both data records become durable before the journal references them.
        for stream in streams:stream.flush();os.fsync(stream.fileno())
        ranges={name:dict(offset=self.ends[name],bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
            for name,data in zip(DATA,encoded)}
        seal=dict(schema_version='native-step-seal-v1',identity_digest=digest(self.identity),
            sequence=self.count,time=state['time'],kind='initial' if self.count==0 else 'completed_step',
            previous_sha256=self.previous,records=ranges,
            available_fields=dict(normalized=sorted(state),raw=sorted(raw)))
        line=canonical(seal)+b'\n'
        if len(line)>MAX_SEAL:raise ValueError('checkpoint seal exceeds allowance')
        self.index.write(line);self.index.flush();os.fsync(self.index.fileno())
        ends={name:ranges[name]['offset']+ranges[name]['bytes'] for name in DATA}
        value=dict(schema_version=PROTOCOL,identity=self.identity,observer_origin='owner_native_readback',
            state_count=self.count+1,completed_steps=self.count,last_time=state['time'],
            last_seal_sha256=digest(seal),journal_bytes=self.index.tell(),data_bytes=ends)
        atomic_head(self.root,value)
        self.count+=1;self.time=state['time'];self.ends=ends;self.previous=digest(seal)

    def close(self):self.index.close()


def checkpoint(root,identity):
    root=Path(root);head=load(regular(root,HEAD),max_bytes=MAX_SEAL)
    return head,_validate_head(root,identity,head)


def _validate_head(root,identity,head):
    root=Path(root)
    exact_fields(head,{'schema_version','identity','observer_origin','state_count','completed_steps',
        'last_time','last_seal_sha256','journal_bytes','data_bytes'})
    if head['schema_version']!=PROTOCOL or head['identity']!=identity or head['observer_origin']!='owner_native_readback':
        raise ValueError('wrong checkpoint provenance')
    if (type(head['state_count']) is not int or not 1<=head['state_count']<=MAX_STATES or
            type(head['completed_steps']) is not int or head['completed_steps']!=head['state_count']-1):
        raise ValueError('invalid committed state count')
    if (type(head['last_time']) not in (int,float) or not math.isfinite(head['last_time']) or head['last_time']<0 or
            not isinstance(head['last_seal_sha256'],str) or len(head['last_seal_sha256'])!=64 or
            any(c not in '0123456789abcdef' for c in head['last_seal_sha256'])):
        raise ValueError('invalid committed time or seal digest')
    if type(head['journal_bytes']) is not int or not 0<head['journal_bytes']<=head['state_count']*MAX_SEAL:
        raise ValueError('invalid committed journal size')
    exact_fields(head['data_bytes'],set(DATA))
    sizes={name:regular(root,name).stat().st_size for name in DATA+(JOURNAL,)}
    limits=dict(head['data_bytes'],**{JOURNAL:head['journal_bytes']})
    if any(type(v) is not int or v<=0 or v>sizes[k] for k,v in limits.items()) or any(
            v>head['state_count']*MAX_RECORD for v in head['data_bytes'].values()):
        raise ValueError('checkpoint committed bytes are missing')
    return dict(source_manifest_sha256=file_digest(root/HEAD),source_manifest_kind=PROTOCOL,
        source_identity=identity,source_coverage=dict(committed_states=head['state_count'],
            completed_steps=head['completed_steps'],last_committed_time=head['last_time'],
            uncommitted_tail_bytes={k:sizes[k]-v for k,v in limits.items()},
            extent='committed_diagnostic_prefix',whole_task_verified=False,
            scope='Tail bytes are retained but excluded; this is not a solver restart checkpoint'))


def verified_prefix(root,identity,expected_head=None):
    """Exhaust to verify the complete committed prefix. Never salvage torn rows."""
    root=Path(root);head,binding=checkpoint(root,identity)
    if expected_head is not None and head!=expected_head:raise ValueError('checkpoint changed before read')
    for row in _verified_range(root,identity,head):yield row
    if file_digest(root/HEAD)!=binding['source_manifest_sha256']:raise ValueError('checkpoint head changed')


def verified_retained_prefix(root,identity,head):
    """Read an owner-pinned old head after a permitted live continuation.

    Caller must bind this head to an independently retained admission receipt.
    This never validates a terminal/full trajectory or a restart checkpoint.
    """
    _validate_head(root,identity,head)
    for row in _verified_range(Path(root),identity,head):yield row


def _verified_range(root,identity,head):
    offsets={name:0 for name in DATA};previous=None;last_time=None;index_bytes=0
    with regular(root,JOURNAL).open('rb') as journal,regular(root,DATA[0]).open('rb') as states,regular(root,DATA[1]).open('rb') as raw:
        streams=(states,raw)
        for index in range(head['state_count']):
            line=journal.readline(min(MAX_SEAL,head['journal_bytes']-index_bytes)+1)
            index_bytes+=len(line)
            if len(line)>MAX_SEAL or index_bytes>head['journal_bytes'] or not line.endswith(b'\n'):
                raise ValueError('truncated committed checkpoint seal')
            seal=loads(line.decode('utf-8'))
            exact_fields(seal,{'schema_version','identity_digest','sequence','time','kind','previous_sha256','records','available_fields'})
            if (seal['schema_version']!='native-step-seal-v1' or seal['identity_digest']!=digest(identity) or
                    seal['sequence']!=index or type(seal['sequence']) is not int or seal['previous_sha256']!=previous or
                    seal['kind']!=('initial' if index==0 else 'completed_step')):
                raise ValueError('checkpoint chain identity/order changed')
            exact_fields(seal['records'],set(DATA));values=[]
            for name,stream in zip(DATA,streams):
                r=seal['records'][name];exact_fields(r,{'offset','bytes','sha256'})
                if (type(r['offset']) is not int or r['offset']!=offsets[name] or type(r['bytes']) is not int or
                        not 0<r['bytes']<=MAX_RECORD or r['offset']+r['bytes']>head['data_bytes'][name]):
                    raise ValueError('checkpoint ranges are noncontiguous or outside committed data')
                data=stream.read(r['bytes'])
                if len(data)!=r['bytes'] or not data.endswith(b'\n') or hashlib.sha256(data).hexdigest()!=r['sha256']:
                    raise ValueError('committed native record changed or truncated')
                values.append(loads(data.decode('utf-8')));offsets[name]+=len(data)
            state,record=values
            last_time=state_header(state,index,last_time)
            if (not isinstance(record,dict) or type(seal['time']) not in (int,float) or last_time!=seal['time'] or
                    seal['available_fields']!=dict(normalized=sorted(state),raw=sorted(record))):
                raise ValueError('checkpoint fields/time differ from actual records')
            previous=digest(seal)
            yield state,record
    if (index_bytes!=head['journal_bytes'] or offsets!=head['data_bytes'] or previous!=head['last_seal_sha256'] or
            last_time!=head['last_time']):
        raise ValueError('checkpoint head/coverage changed')
