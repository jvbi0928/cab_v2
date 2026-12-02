from setuptools import setup, find_packages


setup(
    name="clothbenchagent",
    version="0.3.22",
    description="Human-in-the-loop agentic benchmark construction framework for cloth simulation",
    python_requires=">=3.7",
    packages=find_packages(),
    package_data={
        "clothbenchagent": [
            "canonical_scenes/*.yaml",
            "canonical_scenes/packages/*.json",
            "asset_library/*.yaml",
            "schemas/*.json",
            "repository_profiles/*.json",
            "native_ports/*.hpp",
            "skills/scene-mapping/*.md",
            "skills/scene-mapping/*.json",
            "skills/scene-mapping/agents/*.yaml",
            "skills/scene-mapping/references/*.md",
            "skills/scene-mapping/references/procedures/*.md",
            "assets/README.md",
            "assets/canonical/*.csv",
            "assets/canonical/*.obj",
            "assets/canonical/*.vtk",
            "assets/solver_reference/stiffgipc/*.csv",
            "assets/solver_reference/stiffgipc/Assets/sorted_mesh/*.obj",
            "assets/solver_reference/stiffgipc/Assets/sorted_mesh/*.msh",
            "assets/solver_reference/stiffgipc/Assets/sorted_mesh/*.part",
            "registered_adapters/data/argus_sharp_edge_drag/*.obj",
        ],
    },
    entry_points={
        "console_scripts": [
            "clothbenchagent=clothbenchagent.cli:main",
        ]
    },
)
