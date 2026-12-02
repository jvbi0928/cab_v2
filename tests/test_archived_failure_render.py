"""Archive display boundaries; synthetic fixtures are not solver evidence."""
import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import immutable_json
from tools.render_archived_failure import prepare


@pytest.mark.parametrize('seconds',[0,-1,3601,True])
def test_archive_render_rejects_unbounded_time_before_any_output(tmp_path,seconds):
    out=tmp_path/'output'
    with pytest.raises(ValueError,match='bounded diagnostic'):
        prepare(tmp_path/'missing','job_0001',out,seconds)
    assert not out.exists()


@pytest.mark.parametrize('location',['workspace','child','ancestor','existing'])
def test_archive_render_never_writes_into_or_over_original_records(tmp_path,location):
    w=create(tmp_path/'w','Synthetic archive boundary')
    out=dict(workspace=w.root,child=w.owner/'new',ancestor=tmp_path,existing=tmp_path/'existing')[location]
    if location=='existing':out.mkdir()
    with pytest.raises(ValueError,match='outside original workspace'):
        prepare(w.root,'job_0001',out,10)
    assert not (w.owner/'new').exists()


@pytest.mark.parametrize('running',['job','postprocess'])
def test_archive_render_refuses_unresolved_work_before_preparation(tmp_path,running):
    w=create(tmp_path/'w','Synthetic archive boundary');out=tmp_path/'view'
    if running=='job':
        job=w.owner/'jobs/job_0001';job.mkdir()
        immutable_json(job/'spec.json',dict(kind='native'))
    else:(w.owner/'postprocess/diagnostic_job_0001/attempt_0001').mkdir(parents=True)
    with pytest.raises(ValueError,match='no unresolved'):
        prepare(w.root,'job_0001',out,10)
    assert not out.exists()


def test_archive_integrity_remains_required_after_display_code_revisions(tmp_path):
    w=create(tmp_path/'w','Synthetic corrupt archive');out=tmp_path/'view'
    (w.owner/'frozen_implementation.zip').write_bytes(b'NOT A ZIP: explicit corrupt fixture')
    import zipfile
    with pytest.raises(zipfile.BadZipFile):prepare(w.root,'job_0001',out,10)
    assert not out.exists()
