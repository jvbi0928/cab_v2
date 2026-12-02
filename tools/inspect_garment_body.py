"""Read-only geometric section survey; landmarks are supplied, never inferred."""
import argparse
import json
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from clothbenchagent.cipc_garment_assets import read_native_obj
from clothbenchagent.garment_geometry import plane_loops, section_summary
from clothbenchagent.contracts.scene_package import immutable_json, file_digest


def survey(body, output):
    import numpy as np
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    output = Path(output).absolute()
    if output.exists() or output != output.resolve():
        raise ValueError('fresh output required')
    mesh = read_native_obj(body)
    # Native Z-up -> GarmentCode Y-up, +Z front, feet at zero.
    raw = np.asarray(mesh['vertices']); v = raw[:, [0, 2, 1]].copy(); v[:, 2] *= -1; v[:, 1] += .75
    f = np.asarray(mesh['faces'])
    # Avoid coplanar vertices in the source's four-decimal coordinate grid.
    levels = dict(hips=.795314159, waist=.975314159, bust=1.145314159, neck=1.295314159)
    rows = {}
    output.mkdir(parents=True)
    fig, axes = plt.subplots(1, 3, figsize=(12, 7), constrained_layout=True)
    for ax, (a, b), title in zip(axes, [(0, 1), (2, 1), (0, 2)], ['front (+Z)', 'side', 'top']):
        ax.triplot(v[:, a], v[:, b], f, color='gray', linewidth=.12)
        ax.set_aspect('equal'); ax.set_title(title); ax.set_xlabel('m')
    for name, y in levels.items():
        loops = plane_loops(v, f, 1, y)
        if len(loops) != 1:
            raise ValueError('ambiguous declared torso section '+name)
        loop = loops[0]; rows[name] = dict(level_m=y, **section_summary(loop))
        axes[0].plot(loop[:, 0], loop[:, 1], label=name)
        axes[1].plot(loop[:, 2], loop[:, 1], label=name)
    axes[0].legend()
    fig.savefig(str(output/'body_survey.png'), dpi=140); plt.close(fig)
    result = dict(schema='declared-body-section-survey-v1', body=str(Path(body).resolve()),
        body_sha256=file_digest(body), vertices=len(v), triangles=len(f),
        transform='GarmentCode frame metres = [native_x, native_z+0.75, -native_y]; +Z is front',
        minimum_m=v.min(0).tolist(), maximum_m=v.max(0).tolist(),
        sections=rows, landmark_method='engineering-declared planes, not anatomical detector',
        body_fit_verified=False)
    immutable_json(output/'survey.json', result)
    print(json.dumps(result))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('--body', required=True)
    p.add_argument('--output', required=True); a = p.parse_args(); survey(a.body, a.output)
