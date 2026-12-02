"""Optional transport helper for generated adapters; contains NO solver logic.

Available in the candidate sandbox as /source/adaptation/adapter_session_api.py.
Native calls, input interpretation and state export belong to the generated
handler. Responses remain candidate claims, not trusted native observations.
"""
import argparse
import json
import socket

MAX_MESSAGE = 65536


def encode(value):
    data = json.dumps(value, allow_nan=False, separators=(',', ':')).encode() + b'\n'
    if len(data) > MAX_MESSAGE:
        raise ValueError('control messages are bounded metadata, not geometry')
    return data


def receive(stream):
    data = stream.readline(MAX_MESSAGE + 1)
    if not data:
        raise EOFError('adapter control channel closed')
    if len(data) > MAX_MESSAGE or not data.endswith(b'\n'):
        raise ValueError('oversized or incomplete adapter message')
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('duplicate control key')
            result[key] = value
        return result
    def constant(value):
        raise ValueError('nonfinite control value')
    return json.loads(data, object_pairs_hook=pairs, parse_constant=constant)


def serve(handler):
    """handler(op, arguments, task, output_directory) -> JSON metadata.

    Called sequentially in ONE candidate process. initialize/advance must
    return only after the native operation and export have actually completed.
    No background stepping while waiting for the next request. Exceptions are
    explicit errors, never successful empty states. No restart is attempted.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument('--control', required=True)
    parser.add_argument('--input', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    with open(args.input) as stream:
        task = json.load(stream)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.connect(args.control)
        with connection.makefile('rb') as stream:
            expected = 0
            while True:
                request = receive(stream)
                if set(request) != {'seq', 'op', 'arguments'} or request['seq'] != expected:
                    raise ValueError('out-of-order adapter request')
                try:
                    result = handler(request['op'], request['arguments'], task, args.output)
                    response = dict(seq=expected, ok=True, result=result)
                except Exception as exc:
                    response = dict(seq=expected, ok=False,
                                    error=type(exc).__name__ + ': ' + str(exc)[:2000])
                connection.sendall(encode(response))
                if not response['ok'] or request['op'] == 'close':
                    return
                expected += 1
