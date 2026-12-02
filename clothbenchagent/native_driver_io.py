"""Isolate native driver CLI/log paths without editing its numerical methods.

Upstream SimulationBase derives paths from sys.argv, which belongs to the RPC
worker, not to a scene. The sole override is log-directory selection. Original
initialization, material tables, timestep, integrator and writing methods remain
inherited unchanged. No environment-driven frame caps or solver defaults.
"""
from pathlib import Path
import sys


def construct(factory, arguments, output):
    output=Path(output).absolute()
    if output!=output.resolve():raise ValueError('native output must not be redirected')
    output.mkdir(parents=True,exist_ok=True)
    def register_logger(self):
        self.output_folder=str(output)+'/'
        return factory.register_logger(self)
    isolated=type('CBAOutputIsolated'+factory.__name__,(factory,),{'register_logger':register_logger})
    old_argv=sys.argv
    try:
        # Native constructor uses these only to name output. Do not leak the
        # worker's --config/path arguments into its scene CLI interpretation.
        sys.argv=['cba_native']
        return isolated(*arguments)
    finally:
        sys.argv=old_argv
