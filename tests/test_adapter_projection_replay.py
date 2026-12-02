"""Replay semantics tests; synthetic data are not native simulation evidence."""
import datetime

import pytest

from clothbenchagent import adapter_target as target
from clothbenchagent.contracts.scene_package import immutable_json
from tests.test_adapter_target_workflow import gate_fixture, answer, ToyInspector
from tests.test_scene_package_pipeline import tmp_path


def test_rechecking_a_sealed_stream_at_a_later_wall_clock_time(tmp_path, monkeypatch):
    ticks = [0]
    original = ToyInspector.consume

    def stamped(self, row):
        state, raw, metric = original(self, row)
        ticks[0] += 1
        metric['observed_at_utc'] = datetime.datetime.fromtimestamp(
            ticks[0], datetime.timezone.utc).isoformat()
        return state, raw, metric

    monkeypatch.setattr(ToyInspector, 'consume', stamped)
    w, folder, gate, broker, sock = gate_fixture(tmp_path, monkeypatch)
    try:
        for i in range(5):
            answer(broker, i)
        immutable_json(folder/'job_result.json', gate.finish(dict(returncode=0), True, None, {}))
        assert len(list(target.observations(w, folder.name))) == 5
        assert len(list(target.observations(w, folder.name))) == 5
        # Ignoring wall-clock metadata must not ignore a physical metric change.
        def changed(self, row):
            state, raw, metric = stamped(self, row)
            metric['toy_metric'] += 1
            return state, raw, metric
        monkeypatch.setattr(ToyInspector, 'consume', changed)
        with pytest.raises(ValueError, match='metric|projection|normalized'):
            list(target.observations(w, folder.name))
    finally:
        gate.close()
        sock.close()


@pytest.mark.parametrize('stamp',[None,0,'bad','2026-01-01T00:00:00','2026-01-01T00:00:00+01:00'])
def test_invalid_observation_metadata_is_not_silently_dropped(stamp):
    from clothbenchagent.motion_diagnostics import replay_metric
    with pytest.raises(ValueError,match='timestamp'):
        replay_metric(dict(observed_at_utc=stamp,physical_time_s=1))


def test_only_named_wall_clock_metadata_is_excluded():
    from clothbenchagent.motion_diagnostics import replay_metric
    row=dict(observed_at_utc='2026-01-01T00:00:00+00:00',time_s=1,native_time=2,
        numerical={'residual':3},unknown_extra='must be retained')
    value=replay_metric(row)
    assert value=={k:v for k,v in row.items() if k!='observed_at_utc'}
    assert 'observed_at_utc' in row  # Original evidence is never mutated.
