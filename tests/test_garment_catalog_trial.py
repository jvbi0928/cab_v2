from pathlib import Path
import pytest

from tools.run_garment_catalog_trial import parameters, preliminary_translations, native_command, argument_parser, main
from clothbenchagent.garment_dynamics import DEFAULT_MOTION_ACCURACY, MOTION_ACCURACY_POLICIES
from clothbenchagent.sewn_garment_plan import BODY_PROFILE


def test_dress_parameters_are_explicit_and_do_not_mutate_input():
    overrides = {'skirt.length': .4, 'sleeve.length': .3}
    result = parameters('dress', .01, overrides)
    assert result['garment_style'] == 'dress'
    assert result['nominal_spacing_m'] == .01
    assert result['design_overrides'] == overrides
    result['design_overrides']['skirt.length'] = .5
    assert overrides['skirt.length'] == .4


@pytest.mark.parametrize('style', ['tshirt', 'hooded_shirt', 'skirt', 'dress', 'straight_pants'])
def test_catalog_styles_share_trial_interface(style):
    assert parameters(style, .005, {})['garment_style'] == style


@pytest.mark.parametrize('spacing', [True, 0, .001, .011, float('nan'), float('inf')])
def test_reject_invalid_spacing(spacing):
    with pytest.raises(ValueError):
        parameters('dress', spacing, {})


@pytest.mark.parametrize('overrides', [[], {'meta.upper': 1}, {'shirt.width': '1.1'},
                                      {'skirt.length': float('nan')}, {'skirt.length': float('inf')}])
def test_reject_unsafe_override(overrides):
    with pytest.raises(ValueError):
        parameters('dress', .01, overrides)


def test_reject_uncatalogued_component():
    with pytest.raises(ValueError):
        parameters('arbitrary_python_class', .01, {})


def test_mixed_dress_panels_do_not_invent_bilateral_roles():
    names = ['left_front', 'right_back', 'left_sleeve_f', 'skirt_front', 'wb_back']
    shifts = preliminary_translations(names)
    p = BODY_PROFILE['preliminary_panel_translation_m']
    assert shifts['left_front'] == [p['bilateral_separation'], p['raise_y'], 0.]
    assert shifts['right_back'][0] == -p['bilateral_separation']
    assert shifts['left_sleeve_f'][0] == p['bilateral_separation']
    assert shifts['skirt_front'] == [0., p['raise_y'], 0.]
    assert shifts['wb_back'] == [0., p['raise_y'], 0.]


def test_catalog_parser_and_native_command_share_new_default():
    args=argument_parser().parse_args(['--style','dress','--output','unused'])
    command=native_command('reference','unused')
    assert args.motion_accuracy_policy==DEFAULT_MOTION_ACCURACY=='absolute-5mm-v3'
    assert command[command.index('--motion-accuracy-policy')+1]==args.motion_accuracy_policy


@pytest.mark.parametrize('accuracy',MOTION_ACCURACY_POLICIES)
def test_catalog_forwards_explicit_policy_without_changing_physical_conditions(accuracy):
    args=argument_parser().parse_args(['--style','dress','--output','unused','--motion-accuracy-policy',accuracy])
    command=native_command('reference','unused',args.motion_accuracy_policy)
    assert command[command.index('--motion-accuracy-policy')+1]==accuracy
    assert command[command.index('--motion-frames')+1]=='80'
    assert command[command.index('--mode')+1]=='fixed'
    assert command[command.index('--static-seconds')+1]=='5'
    assert command[command.index('--stability-policy')+1]=='bounded-v1'


def test_unknown_policy_rejected_before_any_output_is_created(tmpdir):
    out=Path(str(tmpdir))/'never_created'
    with pytest.raises(ValueError,match='accuracy policy'):
        main(str(out),parameters('dress',.01,{}),'unregistered')
    assert not out.exists()


def test_export_precision_profile_requires_reviewed_source(tmpdir):
    from tools.run_garment_catalog_trial import initial_export_profile
    from clothbenchagent.contracts.scene_package import file_digest
    root=Path(str(tmpdir));source=root/'Library/Utils/MESHIO.h';source.parent.mkdir(parents=True)
    source.write_text('void Write_TriMesh_Obj() {\n'
        'fprintf(file, "v %le %le %le\\n", x(0), x(1), x(2));\n}\nvoid Write_TriMesh_Tex_Obj() {}')
    assert initial_export_profile(root)==dict(float_format='.6e',source=str(source),sha256=file_digest(source))
    source.write_text(source.read_text().replace('%le','%.16le'))
    with pytest.raises(ValueError,match='unreviewed'):initial_export_profile(root)


@pytest.mark.parametrize('mode',['fixed','ramp'])
def test_explicit_initialization_mode_changes_only_requested_native_argument(mode):
    args=argument_parser().parse_args(['--style','tshirt','--output','unused','--initialization-mode',mode])
    actual=native_command('reference','unused',initialization_mode=args.initialization_mode)
    original=native_command('reference','unused');index=original.index('--mode')+1
    assert actual[index]==mode
    actual[index]='fixed';assert actual==original


def test_unknown_initialization_mode_rejected_before_output(tmpdir):
    out=Path(str(tmpdir))/'never_created'
    with pytest.raises(ValueError,match='initialization policy'):
        main(str(out),parameters('tshirt',.01,{}),initialization_mode='unchecked')
    assert not out.exists()
