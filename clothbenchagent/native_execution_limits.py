"""Owner-only bounded schedules, shared by NL dispatch and native delegates.

Longer time windows are resource grants, never relaxed physical checks.
"""
import math

MAX_STEPS = 400
OUTPUT_LIMIT_MIB = (256, 512, 1024, 2048, 4096)


def schedule(duration, dt, probe_seconds):
    for value in (duration, dt, probe_seconds):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError('positive finite native schedule values required')
    formal = duration / dt
    probe = min(duration, probe_seconds) / dt
    if any(abs(v-round(v)) > 1e-8 for v in (formal, probe)):
        raise ValueError('native schedule must align with the output clock')
    if not 1 <= round(probe) <= round(formal) <= MAX_STEPS:
        raise ValueError('native schedule exceeds the registered 400-step resource boundary')
    return dict(probe=int(round(probe)), formal=int(round(formal)))


def output_bytes(value):
    if type(value) is not int or value not in tuple(m*1024**2 for m in OUTPUT_LIMIT_MIB):
        raise ValueError('registered owner output ceiling required')
    return value
