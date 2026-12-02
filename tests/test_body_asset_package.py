"""Small synthetic geometry tests for package integrity and source independence."""
import json
from pathlib import Path

import pytest

from clothbenchagent import body_asset_package as package
from clothbenchagent import sewn_catalog_plan as catalog
from clothbenchagent import sewn_garment_plan as legacy
from clothbenchagent.cipc_body_variant import create,verify,write_surface
from clothbenchagent.cipc_garment_assets import read_native_obj
from clothbenchagent.contracts.scene_package import file_digest
from tests.test_scene_package_pipeline import tmp_path


def source(tmp_path,monkeypatch):
    from tests.test_cipc_body_variant import bundle
    out,repo,parent=bundle(tmp_path)
    body=read_native_obj(parent)
    for i in range(2,80):
        write_surface(repo/'Projects/FEMShell/input/Rumba_Dancing'/('shell%d.obj'%i),
            dict(vertices=[[x+i*.01,z+.75,-y] for x,y,z in body['vertices']],faces=body['faces']))
    (repo/'LICENSE').write_text('Synthetic test license; not a real third-party license.')
    complete=tmp_path/'full'
    create(repo,parent,file_digest(parent),[3],['Rumba_Dancing'],80,complete)
    monkeypatch.setattr(legacy,'BODY_SHA',file_digest(parent))
    monkeypatch.setattr(catalog,'NO_HAIR_SHA',file_digest(complete/'body.obj'))
    monkeypatch.setattr(package,'SEQUENCE_SHA',package.sequence_identity(
        json.loads((complete/'body_motion_bundle.json').read_text())['sequences']['Rumba_Dancing']))
    return complete,repo,parent


def test_installed_geometry_no_longer_reads_historical_or_solver_assets(tmp_path,monkeypatch):
    original,repo,parent=source(tmp_path,monkeypatch);target=tmp_path/'assets/default_adult_v1'
    before=file_digest(original/'body_motion_bundle.json')
    receipt=package.install(original/'body_motion_bundle.json',repo,target)
    assert receipt['geometry_unchanged'] and receipt['projection_verified']
    assert file_digest(original/'body_motion_bundle.json')==before
    original.rename(tmp_path/'archived_old_run');repo.rename(tmp_path/'detached_solver');parent.rename(tmp_path/'archived_parent.obj')
    installed=package.load_package(target/'manifest.json')
    verified=verify(installed['bundle'],installed['body'],'Rumba_Dancing',80,repo)
    assert verified['mapping_verified'] and len(verified['paths'])==80
    assert all(target in Path(p).parents for p in verified['inputs'])
    from clothbenchagent.sewn_catalog_production import body_resources
    assert body_resources(dict(body_asset_package=str(target/'manifest.json')),repo,catalog.NO_HAIR_BODY)==(
        target/'measurement_body.obj',target/'body.obj',target/'body_motion_bundle.json')
    with pytest.raises(ValueError,match='not provided'):
        body_resources(dict(body_asset_package=str(target/'manifest.json')),repo,legacy.BODY)


@pytest.mark.parametrize('fault',['geometry','frame_hash','frame_path','mapping','inventory','redirect'])
def test_corrupt_or_redirected_installed_assets_fail(tmp_path,monkeypatch,fault):
    original,repo,_=source(tmp_path,monkeypatch);target=tmp_path/'assets'
    package.install(original/'body_motion_bundle.json',repo,target)
    manifest_path=target/'manifest.json';manifest=json.loads(manifest_path.read_text())
    bundle_path=target/'body_motion_bundle.json';record=json.loads(bundle_path.read_text())
    if fault=='geometry':(target/'body.obj').write_text('not a body')
    elif fault=='inventory':manifest['files'].pop('measurement_body.obj')
    elif fault=='redirect':
        body=target/'body.obj';body.rename(tmp_path/'body_copy.obj');body.symlink_to(tmp_path/'body_copy.obj')
    else:
        if fault=='frame_hash':record['sequences']['Rumba_Dancing'][0]['derived']['sha256']='0'*64
        elif fault=='frame_path':record['sequences']['Rumba_Dancing'][0]['derived']['path']=str(original/'Rumba_Dancing/shell0.obj')
        else:record['new_to_source_vertices'][0]=1
        bundle_path.write_text(json.dumps(record));manifest['files']['body_motion_bundle.json']=file_digest(bundle_path)
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError):verify(bundle_path,target/'body.obj','Rumba_Dancing',80,repo)


def test_package_does_not_overwrite_assets_or_accept_unreviewed_identity(tmp_path,monkeypatch):
    original,repo,_=source(tmp_path,monkeypatch);target=tmp_path/'assets';target.mkdir()
    with pytest.raises(ValueError,match='no overwrite'):package.install(original/'body_motion_bundle.json',repo,target)
    monkeypatch.setattr(catalog,'NO_HAIR_SHA','0'*64)
    with pytest.raises(ValueError,match='reviewed'):package.install(original/'body_motion_bundle.json',repo,tmp_path/'unreviewed')
    assert not (tmp_path/'unreviewed').exists()


def test_rehashed_motion_replacement_still_cannot_claim_default_identity(tmp_path,monkeypatch):
    original,repo,_=source(tmp_path,monkeypatch);target=tmp_path/'assets'
    package.install(original/'body_motion_bundle.json',repo,target)
    manifest_path=target/'manifest.json';manifest=json.loads(manifest_path.read_text())
    bundle_path=target/'body_motion_bundle.json';record=json.loads(bundle_path.read_text())
    for key in ('source','derived'):
        item=record['sequences']['Rumba_Dancing'][-1][key];asset=Path(item['path'])
        lines=asset.read_text().splitlines()
        index=next(i for i,line in enumerate(lines) if line.startswith('v '))
        point=lines[index].split();point[1]=str(float(point[1])+.1);lines[index]=' '.join(point)
        asset.write_text('\n'.join(lines)+'\n');sha=file_digest(asset)
        item['sha256']=sha;record['inputs'][str(asset)]=sha
        manifest['files'][asset.relative_to(target).as_posix()]=sha
    bundle_path.write_text(json.dumps(record));manifest['files']['body_motion_bundle.json']=file_digest(bundle_path)
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError,match='motion identity'):package.load_package(manifest_path)
