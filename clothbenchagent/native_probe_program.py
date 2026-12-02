"""Data-only native call programs. No eval, imports, shell or acceptance API.

The owner supplies a thin port's safety allowlist, not a scene implementation.
The proposing agent supplies ordering, bindings and expressions. This language
is deliberately bounded; an unavailable operation is a scope gap, not proof
that the solver lacks the underlying capability.
"""
import copy
import re

from .contracts.scene_package import number
from .contracts.strict_io import canonical, exact_fields


def validate(program, policy):
    exact_fields(program, {'schema_version', 'setup', 'advance'})
    if program['schema_version'] != 'native-probe-program-v1':
        raise ValueError('unknown native probe program')
    if len(canonical(program)) > 32768:
        raise ValueError('native probe program exceeds byte limit')
    rows = program['setup']
    if not isinstance(rows, list) or not 1 <= len(rows) <= 64:
        raise ValueError('bounded nonempty setup required')
    names, counts = {'fixture'}, {}

    def expression(value, depth=0):
        if depth > 12:
            raise ValueError('expression depth exceeded')
        if isinstance(value, dict):
            if set(value) == {'ref'}:
                parts = value['ref'].split('.')
                if parts[0] not in names or any(not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_]*|[0-9]+', p) for p in parts):
                    raise ValueError('unknown or unsafe reference')
                if parts[0] != 'fixture' and len(parts) != 1:
                    raise ValueError('native object introspection is not permitted')
            elif set(value) == {'call', 'args'}:
                if value['call'] not in policy['constructors']:
                    raise ValueError('unapproved value constructor')
                arguments(value['args'], depth)
            elif set(value) == {'calc', 'args'}:
                if value['calc'] not in ('add', 'sub', 'mul', 'div') or len(value['args']) != 2:
                    raise ValueError('binary arithmetic expression required')
                arguments(value['args'], depth)
            else:
                raise ValueError('unknown expression fields')
        elif isinstance(value, list):
            arguments(value, depth)
        elif type(value) in (int, float):
            if abs(number(value)) > 1e9:
                raise ValueError('numeric literal exceeds probe scope')
        elif type(value) is str:
            if len(value) > 128 or '/' in value or '\\' in value:
                raise ValueError('paths must come from the owner fixture')
        elif type(value) is not bool:
            raise ValueError('unsupported expression')

    def arguments(values, depth=0):
        if not isinstance(values, list) or len(values) > 16:
            raise ValueError('bounded argument list required')
        for value in values:
            expression(value, depth + 1)

    for row in rows:
        op = row.get('op')
        if op == 'create':
            exact_fields(row, {'op', 'factory', 'args'})
            if 'sim' in names or row['factory'] not in policy['factories']:
                raise ValueError('one approved simulator factory required')
            arguments(row['args']); names.add('sim')
        elif op == 'set':
            exact_fields(row, {'op', 'field', 'value'})
            if 'sim' not in names or row['field'] not in policy['fields']:
                raise ValueError('unapproved native field assignment')
            expression(row['value'])
        elif op == 'call':
            exact_fields(row, {'op', 'method', 'args', 'save_as'})
            method = row['method']
            if 'sim' not in names or method not in policy['methods']:
                raise ValueError('unapproved native setup method')
            counts[method] = counts.get(method, 0) + 1
            if counts[method] > policy['methods'][method]:
                raise ValueError('native call count exceeds safety limit')
            arguments(row['args'])
            name = row['save_as']
            if name:
                if not re.fullmatch(r'[a-z][a-z0-9_]{0,31}', name) or name in names:
                    raise ValueError('unique nonreserved return binding required')
                names.add(name)
        else:
            raise ValueError('unapproved native operation')
    if 'sim' not in names:
        raise ValueError('missing simulator')
    exact_fields(program['advance'], {'method', 'args'})
    if program['advance']['method'] not in policy['advance_methods']:
        raise ValueError('unapproved advancement method')
    arguments(program['advance']['args'])
    return copy.deepcopy(program)


class Program:
    """Only bound, owner-selected callables are executable, never dotted eval."""
    def __init__(self, program, policy, factories, constructors, fixture, before_call=None, after_call=None):
        self.program = validate(program, policy)
        self.values = {'fixture': copy.deepcopy(fixture)}
        self.factories, self.constructors = factories, constructors
        self.before_call = before_call
        self.after_call = after_call

    def value(self, value):
        if isinstance(value, list):
            return [self.value(v) for v in value]
        if not isinstance(value, dict):
            return value
        if 'ref' in value:
            parts = value['ref'].split('.')
            result = self.values[parts[0]]
            for part in parts[1:]:
                result = result[int(part)] if isinstance(result, list) else result[part]
            return copy.deepcopy(result) if parts[0] == 'fixture' else result
        args = [self.value(v) for v in value['args']]
        if 'call' in value:
            return self.constructors[value['call']](*args)
        a, b = map(number, args)
        op = value['calc']
        return number(a+b if op == 'add' else a-b if op == 'sub' else a*b if op == 'mul' else a/b)

    def setup(self):
        for row in self.program['setup']:
            if row['op'] == 'create':
                args = [self.value(v) for v in row['args']]
                if self.before_call:
                    self.before_call('create', row['factory'], args)
                self.values['sim'] = self.factories[row['factory']](*args)
                if self.after_call:self.after_call('create',row['factory'])
            elif row['op'] == 'set':
                value = self.value(row['value'])
                if self.before_call:
                    self.before_call('set', row['field'], value)
                setattr(self.values['sim'], row['field'], value)
                if self.after_call:self.after_call('set',row['field'])
            else:
                args = [self.value(v) for v in row['args']]
                if self.before_call:
                    self.before_call('call', row['method'], args)
                result = getattr(self.values['sim'], row['method'])(*args)
                if self.after_call:self.after_call('call',row['method'])
                if row['save_as']:
                    self.values[row['save_as']] = result
        return self.values['sim']

    def advance(self):
        row = self.program['advance']; args = [self.value(v) for v in row['args']]
        if self.before_call:
            self.before_call('advance', row['method'], args)
        result=getattr(self.values['sim'], row['method'])(*args)
        if self.after_call:self.after_call('advance',row['method'])
        return result
