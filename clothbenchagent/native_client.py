"""Candidate-side data-only client; mounted without owner files or credentials.

Client() connects to the job's one native worker. create(type, *args) returns a
remote object; public attributes/methods use that worker's advertised API.
vector(type, *values) and asset('work/name.obj') encode explicit native operands.
The client does not author a scene, choose parameters, advance time or observe
native memory itself. Use describe() for capabilities, status() for progress.
"""
import socket
import math
if __package__:
    from .native_rpc import encode, receive
else:
    from native_rpc import encode, receive


class NativeCallError(RuntimeError):
    def __init__(self,message,recoverable=False):
        super().__init__(message)
        self.recoverable=recoverable


class Vector:
    def __init__(self, name, values):
        self.name, self.values = name, list(values)
    def __getitem__(self, index): return self.values[index]
    def __iter__(self): return iter(self.values)


def to_plain(value, max_items=100000, max_depth=32):
    """Convert returned data to JSON-safe Python values without native calls.

    Exact supported types only: never probe .values on arbitrary containers or
    enumerate remote native memory. This is formatting, not native evidence.
    Vector type names are retained alongside their numeric values.
    """
    if type(max_items) is not int or not 1<=max_items<=1000000 or type(max_depth) is not int or not 1<=max_depth<=64:
        raise ValueError('bounded conversion limits required')
    remaining=[max_items]
    def convert(item,depth):
        remaining[0]-=1
        if remaining[0]<0 or depth>max_depth:raise ValueError('native data conversion limit exceeded')
        if item is None or type(item) in (bool,int,str):return item
        if type(item) is float:
            if not math.isfinite(item):raise ValueError('nonfinite native data cannot be serialized')
            return item
        if isinstance(item,Vector):
            return dict(vector=convert(item.name,depth+1),values=convert(item.values,depth+1))
        if type(item) in (tuple,list):return [convert(v,depth+1) for v in item]
        if type(item) is dict:
            if any(type(k) is not str for k in item):raise TypeError('JSON object keys must be strings')
            return {k:convert(v,depth+1) for k,v in item.items()}
        raise TypeError('unsupported native data type: '+type(item).__name__)
    return convert(value,0)


class Remote:
    def __init__(self, client, handle):
        object.__setattr__(self, '_client', client)
        object.__setattr__(self, '_handle', handle)
    def __getattr__(self, name):
        if name in self._client.describe()['methods']:
            return lambda *args: self._client.request('call', handle=self._handle, name=name, args=list(args))
        return self._client.request('get', handle=self._handle, name=name)
    def __setattr__(self, name, value):
        self._client.request('set', handle=self._handle, name=name, value=value)


class Client:
    to_plain = staticmethod(to_plain)
    def __init__(self, path='/native.sock'):
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.connect(path)
        self.stream = self.socket.makefile('rwb', buffering=0)
        self.sequence = 0
        self.description = None
        self.closed = False
    @staticmethod
    def vector(name, *values): return Vector(name, values)
    @staticmethod
    def asset(path): return {'asset': path}
    def _encode(self, value):
        if isinstance(value, Vector): return {'vector': value.name, 'values': value.values}
        if isinstance(value, (tuple, list)): return [self._encode(v) for v in value]
        if isinstance(value, dict): return {k:self._encode(v) for k,v in value.items()}
        return value
    def request(self, op, **fields):
        if self.closed: raise ValueError('native client is already closed')
        self.sequence += 1
        self.stream.write(encode(dict(id=self.sequence, op=op, **self._encode(fields))))
        row = receive(self.stream)
        if row.get('id') != self.sequence: raise ValueError('native response identity mismatch')
        if not row.get('ok'): raise NativeCallError(row.get('error', 'native call failed'),row.get('recoverable') is True)
        value = row['value']
        if isinstance(value, dict) and set(value) == {'vector', 'values'}:
            return Vector(value['vector'], value['values'])
        return value
    def describe(self):
        if self.description is None: self.description = self.request('describe')
        return self.description
    def create(self, name, *args):
        return Remote(self, self.request('create', name=name, args=list(args))['handle'])
    def status(self): return self.request('status')
    def geometry(self,seam_tolerance_m=.002,seconds=60):
        return self.request('geometry',seam_tolerance_m=seam_tolerance_m,seconds=seconds)
    def close(self):
        if not self.closed:
            try: return self.request('close')
            finally:
                self.closed = True; self.stream.close(); self.socket.close()
    def __enter__(self): return self
    def __exit__(self, kind, value, traceback):
        if kind is None:
            self.close()
        else:
            # Preserve the original error; a native failure may have terminated
            # the worker. Recoverable errors can be caught inside the context.
            self.closed = True; self.stream.close(); self.socket.close()
