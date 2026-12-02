"""Stdlib child-only resource bootstrap; avoids preexec_fn in threaded owners."""
import json
import os
import resource
import sys


if __name__ == '__main__':
    limits=json.loads(sys.argv[1]);argv=sys.argv[2:]
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    for key,kind in [('max_address_space_bytes',resource.RLIMIT_AS),('max_file_bytes',resource.RLIMIT_FSIZE),
                     ('max_cpu_seconds',resource.RLIMIT_CPU)]:
        value=limits[key]
        if type(value) is not int or value<=0: raise ValueError('positive child resource limit required')
        resource.setrlimit(kind,(value,value))
    os.execvpe(argv[0],argv,os.environ)
