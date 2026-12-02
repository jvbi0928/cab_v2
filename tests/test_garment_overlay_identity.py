"""The configuration preflight must not accept an old or changed overlay."""
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import file_digest
from tools import prepare_cipc_garment_overlay as overlay


def inventory(tmpdir, monkeypatch):
    root = Path(str(tmpdir))
    repo = root / 'native'; repo.mkdir()
    patch = root / 'overlay'; patch.mkdir()
    headers = {name: 'expected ' + name for name in (
        'IMPLICIT_EULER.h', 'DISCRETE_SHELL.h', 'CBA_SHELL_STATE.h',
        'CBA_GARMENT_TRACE.h', 'CBA_STITCH_COLLISION.h')}
    monkeypatch.setattr(overlay, 'reviewed_headers', lambda _: headers)
    for name, content in headers.items():
        (patch / name).write_text(content)
    return repo, patch, {str(p): file_digest(p) for p in patch.iterdir()}


def test_exact_reviewed_build_allowed(tmpdir, monkeypatch):
    repo, _, hashes = inventory(tmpdir, monkeypatch)
    overlay.verify_reviewed_overlay(repo, hashes)


@pytest.mark.parametrize('fault', ['missing', 'content', 'digest', 'duplicate', 'inside_repository'])
def test_wrong_or_unreviewed_build_rejected_before_model_work(tmpdir, monkeypatch, fault):
    repo, patch, hashes = inventory(tmpdir, monkeypatch)
    path = patch / 'CBA_STITCH_COLLISION.h'
    if fault == 'missing':
        hashes.pop(str(path))
    elif fault == 'content':
        path.write_text('old or different collision exclusions')
        hashes[str(path)] = file_digest(path)
    elif fault == 'digest':
        hashes[str(path)] = '0' * 64
    elif fault == 'duplicate':
        other = patch / 'other'; other.mkdir()
        duplicate = other / path.name; duplicate.write_text(path.read_text())
        hashes[str(duplicate)] = file_digest(duplicate)
    else:
        inside = repo / path.name; inside.write_text(path.read_text())
        hashes[str(inside)] = hashes.pop(str(path))
    with pytest.raises(ValueError, match='current reviewed seam policy'):
        overlay.verify_reviewed_overlay(repo, hashes)
