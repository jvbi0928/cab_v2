"""Installer guards; not GPU numerical validation."""
from pathlib import Path

import pytest

from tools.prepare_stiffgipc_observer import instrument, REPLACEMENTS, prepare
from tests.test_scene_package_pipeline import tmp_path


def test_exact_hook_sites_only():
    original = '\n'.join(before for before, _ in REPLACEMENTS)
    assert instrument(original) == '\n'.join(after for _, after in REPLACEMENTS)
    with pytest.raises(ValueError):
        instrument(instrument(original))
    with pytest.raises(ValueError):
        instrument(original + REPLACEMENTS[1][0])


def test_unreviewed_revision_cannot_be_instrumented(tmp_path):
    source = tmp_path/'repo'
    (source/'StiffGIPC').mkdir(parents=True)
    (source/'StiffGIPC/gl_main.cu').write_text('not the reviewed revision')
    with pytest.raises(ValueError, match='unreviewed'):
        prepare(source, tmp_path/'new')
    assert not (tmp_path/'new').exists()


def test_never_modify_or_overwrite_upstream(tmp_path):
    with pytest.raises(ValueError, match='fresh separate'):
        prepare(tmp_path, tmp_path/'child')
