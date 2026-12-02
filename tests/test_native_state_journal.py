"""Synthetic persistence/fault fixtures. No native or autonomous success claims."""
import copy
import json
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import digest,file_digest
from clothbenchagent.native_target_observation import StateWriter,verified_stream
from clothbenchagent.native_state_journal import HEAD,JOURNAL,checkpoint,verified_prefix


def sample(i):
    return dict(sequence=i,time=i*.01,completed=i>0,terminated=False,positions=[[i,0,0]],constraints=[]),dict(actual_fixture=i)


def write(root,count=3,finish=False):
    root.mkdir();identity=dict(run_id='synthetic',binary='not-a-solver');writer=StateWriter(root,identity,checkpointed=True)
    for i in range(count):writer.append(*sample(i))
    if finish:writer.finish(True)
    return writer,identity


def close(writer):
    writer.states.close();writer.raw.close();writer.checkpoints.close()


def test_complete_new_stream_and_checkpoint_ranges_agree(tmp_path):
    root=tmp_path/'new';writer,identity=write(root,finish=True)
    rows=list(verified_stream(root,identity));assert len(rows)==3
    head,binding=checkpoint(root,identity)
    assert head['completed_steps']==2 and head['state_count']==3
    assert not any(binding['source_coverage']['uncommitted_tail_bytes'].values())
    assert list(verified_prefix(root,identity))==rows
    manifest=load(root/'stream_manifest.json')
    assert manifest['schema_version']=='native-target-state-stream-v2'
    assert set(manifest['files'])=={'states.jsonl','raw_states.jsonl',HEAD,JOURNAL}


@pytest.mark.parametrize('fault',['before_data','after_state','after_raw','after_index','partial_index','partial_head'])
def test_crash_at_each_publication_boundary_preserves_only_committed_steps(tmp_path,monkeypatch,fault):
    root=tmp_path/'new';writer,identity=write(root)
    if fault in ('after_state','after_raw','partial_index','partial_head'):
        writer.states.write(b'{"sequence":3');writer.states.flush()
    if fault=='after_raw':writer.raw.write(b'{"unfinished":');writer.raw.flush()
    if fault=='partial_index':writer.checkpoints.index.write(b'{"unfinished_seal":');writer.checkpoints.index.flush()
    if fault=='partial_head':(root/'checkpoint_head.pending').write_text('{"unfinished":')
    if fault=='after_index':
        def crash(*a):raise OSError('injected publication failure')
        monkeypatch.setattr('clothbenchagent.native_state_journal.atomic_head',crash)
        with pytest.raises(OSError):writer.append(*sample(3))
        with pytest.raises(ValueError,match='failed append'):writer.finish(True)
        with pytest.raises(ValueError,match='cannot be resumed'):writer.append(*sample(3))
    close(writer)
    rows=list(verified_prefix(root,identity));assert [s['sequence'] for s,r in rows]==[0,1,2]
    assert [s['time'] for s,r in rows]==[0,.01,.02]
    head,binding=checkpoint(root,identity)
    tails=binding['source_coverage']['uncommitted_tail_bytes']
    if fault in ('after_state','after_raw','partial_index','partial_head','after_index'):assert tails['states.jsonl']>0
    with pytest.raises((ValueError,OSError)):list(verified_stream(root,identity))


@pytest.mark.parametrize('name',['states.jsonl','raw_states.jsonl',JOURNAL,HEAD])
def test_committed_damage_is_rejected_not_skipped(tmp_path,name):
    root=tmp_path/'new';writer,identity=write(root);close(writer)
    p=root/name;data=p.read_bytes();p.write_bytes(data[:-2])
    with pytest.raises((ValueError,OSError,UnicodeError)):list(verified_prefix(root,identity))


def test_seals_cannot_be_reordered_or_rebound(tmp_path):
    root=tmp_path/'new';writer,identity=write(root);close(writer)
    with pytest.raises(ValueError,match='provenance'):list(verified_prefix(root,dict(run_id='other')))
    path=root/JOURNAL;lines=path.read_bytes().splitlines(True);path.write_bytes(b''.join([lines[0],lines[2],lines[1]]))
    with pytest.raises(ValueError,match='chain'):list(verified_prefix(root,identity))


@pytest.mark.parametrize('change',[
    dict(sequence=3),dict(time=0),dict(time=float('nan')),dict(completed=False),dict(terminated=True),
])
def test_incomplete_or_nonmonotonic_state_never_advances_head(tmp_path,change):
    root=tmp_path/'new';writer,identity=write(root,count=1);before=file_digest(root/HEAD)
    state,raw=sample(1);state.update(change)
    with pytest.raises(ValueError):writer.append(state,raw)
    close(writer);assert file_digest(root/HEAD)==before
    assert len(list(verified_prefix(root,identity)))==1


def test_success_manifest_cannot_hide_an_uncommitted_tail(tmp_path):
    root=tmp_path/'new';writer,identity=write(root,finish=True)
    with (root/'states.jsonl').open('ab') as out:out.write(b'{}\n')
    # Even recomputing the complete-file digest cannot make extra data committed.
    p=root/'stream_manifest.json';m=load(p);m['files']['states.jsonl']=dict(bytes=(root/'states.jsonl').stat().st_size,sha256=file_digest(root/'states.jsonl'))
    p.write_text(json.dumps(m))
    with pytest.raises(ValueError,match='uncommitted'):list(verified_stream(root,identity))


def test_no_journal_is_invented_for_legacy_unsealed_rows(tmp_path):
    root=tmp_path/'old';root.mkdir();writer=StateWriter(root,{'run':'legacy'})
    writer.append(*sample(0));writer.states.close();writer.raw.close()
    with pytest.raises(ValueError,match='missing'):list(verified_prefix(root,{'run':'legacy'}))


@pytest.mark.parametrize('change',[
    dict(completed_steps=False),dict(last_time=False),dict(last_time=-1),
    dict(last_seal_sha256='x'*64),dict(state_count=True),dict(journal_bytes=True),
])
def test_head_types_are_strict_even_when_python_equality_would_match(tmp_path,change):
    root=tmp_path/'new';writer,identity=write(root,count=1);close(writer)
    value=load(root/HEAD);value.update(change);(root/HEAD).write_text(json.dumps(value))
    with pytest.raises(ValueError):list(verified_prefix(root,identity))
