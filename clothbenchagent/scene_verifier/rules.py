def _rule(check_id, category, description, blocking=True, evidence_keys=None):
    return {
        "check_id": check_id,
        "category": category,
        "description": description,
        "blocking": blocking,
        "evidence_keys": evidence_keys or [],
    }


RULES = {
    "creep_test": [
        _rule("CREEP-OBJ-CLOTH", "object_presence", "cloth patch evidence exists"),
        _rule("CREEP-OBJ-SUPPORT", "object_presence", "inclined support / ramp / plane evidence exists"),
        _rule("CREEP-FRICTION-CONFIG", "friction_contact_config", "nonzero or configured friction field evidence exists"),
        _rule("CREEP-INIT-PLACEMENT", "relative_placement", "cloth starts above support with plausible projected overlap"),
        _rule("CREEP-CONTACT-WINDOW", "contact_window", "contact evidence appears after settling window"),
        _rule("CREEP-NO-FREEFALL", "freefall_or_missed_support", "no unsupported freefall or missed support"),
    ],
    "sharp_edge_drag": [
        _rule("SHARP-OBJ-CLOTH", "object_presence", "cloth object evidence exists"),
        _rule("SHARP-OBJ-WEDGE", "object_presence", "clean_wedge or equivalent sharp-edge obstacle exists"),
        _rule("SHARP-WEDGE-ORIENTATION", "orientation", "wedge orientation / tip-up evidence exists"),
        _rule("SHARP-HOLD-PHASE", "motion", "hold/settle phase is represented"),
        _rule("SHARP-DRAG-MOTION", "motion", "wedge or sharp body moves during drag phase"),
        _rule("SHARP-CONTACT-WINDOW", "contact_window", "contact evidence during hold/settle or drag window"),
        _rule("SHARP-NO-FREEFALL", "freefall_or_missed_support", "cloth does not simply miss obstacle and fall freely"),
    ],
    "multilayer_sphere_contact": [
        _rule("MULTI-SUPPORT-CENTERED", "relative_placement", "fixed central support exists and is not tiny/off-center/full coverage"),
        _rule("MULTI-FIVE-LAYERS", "layer_structure", "five physically distinguishable free layers exist"),
        _rule("MULTI-LAYER-HEIGHTS", "relative_placement", "base and five free-layer heights preserve canonical 0.1 spacing along the mapped up axis"),
        _rule("MULTI-LAYER-ROTATIONS", "layer_structure", "non-identical free-layer rotations evidence exists"),
        _rule("MULTI-SHARED-CENTER", "relative_placement", "base/free layers/sphere share projected center axis"),
        _rule("MULTI-OVERHANG", "relative_placement", "rotated free-layer corners protrude beyond support footprint", blocking=False),
        _rule("MULTI-SPHERE-OUTPUT", "object_presence", "sphere/loading body output exists"),
        _rule("MULTI-SPHERE-INITIAL-HEIGHT", "relative_placement", "sphere initial translated center height and scale/clearance are recorded and match the declared loading row"),
        _rule("MULTI-SPHERE-DOWNWARD-MOTION", "motion", "sphere moves downward or has equivalent loading trace"),
        _rule("MULTI-CONTACT-WINDOW", "contact_window", "sphere-stack or cloth-cloth contact evidence in loading window"),
        _rule("MULTI-NO-FREEFALL", "freefall_or_missed_support", "stack does not unsupportedly freefall"),
    ],
    "gpu_contact_scalability": [
        _rule("GPU-TRACKC-DENSE-SCENE-SELECTED", "object_presence", "native or source-supported Track C dense cloth-cube pile scene selected"),
        _rule("GPU-TRACKC-NATIVE-ASSET-EVIDENCE", "object_presence", "Track C square cloth and dense-contact body assets recorded"),
        _rule("GPU-TRACKC-DENSE-BODY-COUNT", "object_presence", "dense cube/body stack count is native-scale or source-equivalent"),
        _rule("GPU-TRACKC-DENSE-SPACING", "relative_placement", "dense cube/body stack spacing preserves native pile density"),
        _rule("GPU-TRACKC-PLACEMENT-COVERAGE", "relative_placement", "cloth/contact projected centers align and cloth footprint covers the dense body footprint"),
        _rule("GPU-TRACKC-FIXED-BOUNDARY", "boundary_condition", "nonzero fixed/support boundary evidence exists for the square cloth"),
        _rule("GPU-TRACKC-CLOTH-PARAMS", "friction_contact_config", "Track C cloth material, stiffness, thickness, density, and timestep parameters are source-evidenced and preserved"),
        _rule("GPU-TRACKC-CONTACT-WINDOW", "contact_window", "cloth interacts with the dense contact body during the measured/probe window"),
        _rule("GPU-EXECUTION-OR-LIMITED-STATUS", "telemetry_evidence", "execution records or execution-limited status exists"),
        _rule("GPU-TELEMETRY-EVIDENCE", "telemetry_evidence", "timing/iteration/contact/progress/status telemetry exists or is explicitly unavailable"),
    ],
}


def get_rules(case_slug):
    return list(RULES.get(case_slug, []))
