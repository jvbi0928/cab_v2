"""Bounded data-only transport. No code evaluation, pickle or open-file RPC."""
import json
import math

MAX_MESSAGE = 65536


class RequestRejected(ValueError):
    """Request rejected before entering native code or observation I/O."""


def encode(value):
    data = json.dumps(value, allow_nan=False, separators=(',', ':')).encode('utf-8') + b'\n'
    if len(data) > MAX_MESSAGE:
        raise ValueError('native RPC message exceeds 64 KiB')
    return data


def receive(stream):
    data = stream.readline(MAX_MESSAGE + 1)
    if not data:
        raise EOFError('native channel closed without a terminal response')
    if len(data) > MAX_MESSAGE or not data.endswith(b'\n'):
        raise ValueError('oversized or incomplete native RPC message')
    def pairs(rows):
        out = {}
        for key, value in rows:
            if key in out:
                raise ValueError('duplicate RPC key')
            out[key] = value
        return out
    def constant(value):
        raise ValueError('nonfinite RPC literal')
    value = json.loads(data, object_pairs_hook=pairs, parse_constant=constant)
    def bounded(node, depth=0):
        if depth > 12:
            raise ValueError('RPC nesting limit')
        if isinstance(node, dict):
            for child in node.values(): bounded(child, depth+1)
        elif isinstance(node, list):
            if len(node) > 32: raise ValueError('RPC arrays are operands, not geometry')
            for child in node: bounded(child, depth+1)
        elif isinstance(node, float) and not math.isfinite(node):
            raise ValueError('nonfinite RPC number')
    bounded(value)
    return value
