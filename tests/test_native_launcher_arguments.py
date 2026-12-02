import pytest

from tools.launch_cipc_native import driver_arguments
from tests.test_scene_package_pipeline import tmp_path


def files(root):
    driver, config = root/'driver.py', root/'config.json'
    driver.write_text('# fixture')
    config.write_text('{}')
    return driver, config


def test_preserves_positional_default_and_inventory_absolute(tmp_path):
    driver, config = files(tmp_path)
    assert driver_arguments(tmp_path, 'driver.py', config) == (driver, [str(driver), str(config)])
    assert driver_arguments(tmp_path, str(driver), config)[0] == driver


def test_explicit_args_require_exact_config(tmp_path):
    driver, config = files(tmp_path)
    args = ['--config', str(config), '--formal-steps', '60']
    assert driver_arguments(tmp_path, str(driver), config, args)[1] == [str(driver)]+args
    for invalid in (['--config','other'], ['--config'], ['--config='+str(config)],
                    ['--config',str(config),'--config',str(config)], ['--formal-steps','60']):
        with pytest.raises(ValueError, match='config'):
            driver_arguments(tmp_path, str(driver), config, invalid)


def test_confined_paths_and_symlinks_still_rejected(tmp_path):
    driver, config = files(tmp_path)
    with pytest.raises(ValueError):
        driver_arguments(tmp_path, str(tmp_path.parent/'other.py'), config)
    with pytest.raises(ValueError):
        driver_arguments(tmp_path, '../driver.py', config)
    link = tmp_path/'link.py'; link.symlink_to(driver)
    with pytest.raises(ValueError, match='symlink'):
        driver_arguments(tmp_path, str(link), config)
    link_config = tmp_path/'config_link.json'; link_config.symlink_to(config)
    with pytest.raises(ValueError, match='redirected'):
        driver_arguments(tmp_path, str(driver), link_config)
