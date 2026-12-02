from .fields import CLAIM_TYPES


PATTERNS = [
    (
        "C_AUTONOMOUS_VALIDATION",
        [
            "agent validates",
            "agent proves",
            "autonomous physical validation",
            "fully autonomous scientific discovery",
            "agent autonomously validates",
        ],
    ),
    (
        "C_STRICT_NONPENETRATION",
        [
            "strict penetration",
            "penetration-free",
            "strict non-penetration",
            "geometric validity",
            "intersection-free guarantee",
            "intersection-free",
            "strict penetration-free",
        ],
    ),
    (
        "C_PHYSICAL_CORRECTNESS",
        [
            "physically correct",
            "physical correctness",
            "validates physical correctness",
            "physical validation",
            "strict physical validity",
            "fully validated",
            "exact physics validation",
        ],
    ),
    (
        "C_EXACT_FRICTION_VALIDATION",
        [
            "exact friction",
            "coulomb friction validation",
            "friction law is validated",
            "exact friction validation",
        ],
    ),
    (
        "C_GENERAL_SOLVER_RANKING",
        [
            "better than",
            "worse than",
            "outperforms",
            "fastest",
            "superior",
            "ranked",
            "best solver",
            "method fails",
            "method failed",
            "solver method failure",
            "production-scale proof",
        ],
    ),
    (
        "C_EXECUTION_LIMITATION",
        [
            "timeout",
            "failed",
            "not completed",
            "manual_setup_required",
            "execution_limited",
            "fail_after_repair",
            "did not complete",
        ],
    ),
    (
        "C_DIAGNOSTIC_PROXY",
        [
            "proxy",
            "contact_proxy",
            "geometry_proxy",
            "vertex-sampled",
            "sampled diagnostic",
        ],
    ),
    (
        "C_SCENE_ACTION_EVIDENCED",
        [
            "scene/action",
            "scene action",
            "intended scene",
            "benchmark action was evidenced",
            "verifier",
            "probe artifacts",
        ],
    ),
    (
        "C_EXECUTION_COMPLETION",
        [
            "completed",
            "returncode 0",
            "run completed",
            "execution completed",
            "benchmark horizon",
            "executed under",
        ],
    ),
    (
        "C_SCALABILITY_LIMITED",
        [
            "scalability",
            "high-contact-load",
            "high contact load",
            "tested environment",
        ],
    ),
    (
        "C_TELEMETRY_COVERAGE",
        [
            "telemetry coverage",
            "telemetry fields",
            "normalized telemetry",
            "timing",
            "iterations",
        ],
    ),
    (
        "C_AGENT_ACTION_BOUNDARY",
        [
            "agent orchestrated",
            "agent does not",
            "allowed agent actions",
            "forbidden physical modifications",
            "repository-to-artifact",
        ],
    ),
    (
        "C_REPOSITORY_CAPABILITY",
        [
            "repository capability",
            "capability graph",
            "source-code-supported",
            "unsupported capability",
        ],
    ),
    (
        "C_NATIVE_DRIVER_DISCOVERY",
        [
            "native driver",
            "runner discovery",
            "entry point",
        ],
    ),
    (
        "C_TASK_BOUNDARY",
        [
            "task contract",
            "task boundary",
            "human-defined protocol",
            "contract defines",
        ],
    ),
]


def classify_claim_text(text):
    lowered = str(text or "").lower()
    for claim_type, patterns in PATTERNS:
        if any(pattern in lowered for pattern in patterns):
            return claim_type
    return "C_UNKNOWN"


def validate_claim_type(value):
    return value if value in CLAIM_TYPES else "C_UNKNOWN"
