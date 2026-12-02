"""Fail-closed verification of an externally provisioned cgroup envelope.

This module does not create privileged cgroups or pretend polling is a quota.
The owner must launch the harness in a dedicated controlled group beforehand.
v1's memory+swap ceiling is NOT v2's independent swap ceiling. Backends and
their different contracts are explicit; an unavailable backend never falls back.
"""
import os
import re
from pathlib import Path

from .contracts.strict_io import MAX_INTEGER, exact_fields


V2 = 'inherited-cgroup-v2-v1'
V1 = 'inherited-cgroup-v1-v1'
_V2_FILES = {'max_memory_bytes': 'memory.max', 'max_swap_bytes': 'memory.swap.max',
             'max_tasks': 'pids.max'}
_V1_FILES = {'max_memory_bytes': 'memory.limit_in_bytes',
             'max_memory_plus_swap_bytes': 'memory.memsw.limit_in_bytes', 'max_tasks': 'pids.max'}
_SCOPE = ('inherited controller groups and descendants, possibly including other owner processes; '
          'kernel-accounted memory, not per-operation RSS or a security sandbox; '
          'limits must remain in force and processes must not migrate out')


def validate_envelope(spec):
    if not isinstance(spec, dict) or spec.get('backend') not in (V1, V2):
        raise ValueError('unsupported required resource enforcement backend')
    if spec['backend'] == V1 and 'max_swap_bytes' in spec:
        raise ValueError('cgroup-v1 cannot verify an independent max_swap_bytes; '
                         'explicit max_memory_plus_swap_bytes contract required; no fallback')
    fields = _V1_FILES if spec['backend'] == V1 else _V2_FILES
    exact_fields(spec, {'backend'} | set(fields))
    for key in fields:
        if (type(spec[key]) is not int or spec[key] < (0 if key == 'max_swap_bytes' else 1)
                or spec[key] > MAX_INTEGER):
            raise ValueError('explicit finite kernel resource limits required')
    if spec['backend'] == V1 and spec['max_memory_plus_swap_bytes'] < spec['max_memory_bytes']:
        raise ValueError('memory+swap ceiling must be at least the memory ceiling')


def _mount_path(value):
    # mountinfo escapes spaces, tabs, newlines and backslashes using octal.
    if re.search(r'\\(?!040|011|012|134)', value):
        raise RuntimeError('unsupported cgroup mount escape; no fallback')
    return _absolute_path(re.sub(r'\\(040|011|012|134)', lambda m: chr(int(m.group(1), 8)), value))


def _absolute_path(value):
    path = Path(value)
    if not path.is_absolute() or '..' in path.parts or '\x00' in value:
        raise RuntimeError('unsafe or invisible cgroup path; no fallback')
    return path


def _discover_group(controller, membership_text=None, mountinfo_text=None):
    """Resolve this process's actual controller, never a conventional guessed path.

    None means the unified hierarchy. Optional text arguments are parser unit
    test inputs only; public callers always use the kernel's /proc records.
    """
    if membership_text is None:
        membership_text = Path('/proc/self/cgroup').read_text()
    if mountinfo_text is None:
        mountinfo_text = Path('/proc/self/mountinfo').read_text()
    memberships = []
    for line in membership_text.splitlines():
        parts = line.split(':', 2)
        if len(parts) != 3:
            raise RuntimeError('malformed cgroup membership; no fallback')
        number, controllers, member = parts
        if ((controller is None and number == '0' and not controllers) or
                (controller is not None and controller in controllers.split(','))):
            memberships.append(_absolute_path(member))
    if len(memberships) != 1:
        raise RuntimeError('required cgroup membership unavailable or ambiguous: ' + str(controller) + '; no fallback')
    membership = memberships[0]
    candidates = []
    for line in mountinfo_text.splitlines():
        parts = line.split(' - ', 1)
        if len(parts) != 2:
            raise RuntimeError('malformed cgroup mountinfo; no fallback')
        before, after = parts[0].split(), parts[1].split()
        if len(before) < 6 or len(after) < 3:
            raise RuntimeError('malformed cgroup mountinfo; no fallback')
        if controller is None:
            matches = after[0] == 'cgroup2'
        else:
            matches = after[0] == 'cgroup' and controller in after[2].split(',')
        if not matches:
            continue
        mount_root, mount_point = _mount_path(before[3]), _mount_path(before[4])
        try:
            relative = membership.relative_to(mount_root)
        except ValueError:
            continue
        if membership == mount_root == Path('/'):
            raise RuntimeError('root cgroup has no task hard-limit contract; no fallback')
        candidates.append((len(mount_root.parts), mount_point / relative))
    if not candidates:
        raise RuntimeError('required cgroup mount unavailable: ' + str(controller) + '; no fallback')
    return sorted(candidates, key=lambda item: item[0], reverse=True)[0][1]


def _current_group():
    return _discover_group(None)


def _current_v1_groups():
    membership = Path('/proc/self/cgroup').read_text()
    mounts = Path('/proc/self/mountinfo').read_text()
    return {key: _discover_group(key, membership, mounts) for key in ('memory', 'pids')}


def _groups(spec):
    if spec['backend'] == V1:
        return _current_v1_groups()
    root = _current_group()
    return {'memory': root, 'pids': root}


def _read(path):
    try:
        return path.read_text().strip()
    except OSError as exc:
        raise RuntimeError('required kernel controller unavailable: ' + path.name + '; ' + str(exc) + '; no fallback')


def _verify(spec, groups):
    actual = {}
    fields = _V1_FILES if spec['backend'] == V1 else _V2_FILES
    for requested, filename in fields.items():
        root = groups['pids' if requested == 'max_tasks' else 'memory']
        value = _read(root / filename)
        # v1's numeric unlimited sentinel is above every permitted finite
        # contract value; v2's 'max', negatives and malformed values fail here.
        if not re.fullmatch(r'[0-9]+', value) or int(value) > spec[requested]:
            raise RuntimeError('required kernel limit not enforced: ' + filename + '; no fallback')
        actual[filename] = int(value)
    if spec['backend'] == V1:
        if actual['memory.memsw.limit_in_bytes'] < actual['memory.limit_in_bytes']:
            raise RuntimeError('inconsistent kernel memory+swap limits; no fallback')
        if _read(groups['memory'] / 'memory.use_hierarchy') != '1':
            raise RuntimeError('memory descendant accounting not enabled; no fallback')
        oom = [line.split() for line in _read(groups['memory'] / 'memory.oom_control').splitlines()]
        if [row for row in oom if row and row[0] == 'oom_kill_disable'] != [['oom_kill_disable', '0']]:
            raise RuntimeError('memory OOM kill handling disabled or unknown; no fallback')
        actual.update({'memory.use_hierarchy': 1, 'oom_kill_disable': 0})
    result = {'backend': spec['backend'], 'cgroups': {key: str(value) for key, value in groups.items()},
              'verified_limits': actual, 'scope': _SCOPE, 'disk_hard_quota': False,
              'independent_swap_limit_verified': spec['backend'] == V2,
              'fallback_used': False, 'provisioned_by_framework': False}
    if spec['backend'] == V2:
        result['cgroup'] = str(groups['memory'])  # retain the original v2 result field
    return result


def require_envelope(spec):
    validate_envelope(spec)
    return _verify(spec, _groups(spec))


def inspect_envelope(spec):
    """Read-only preflight. VERIFIED is not an allocation/OOM experiment.

    Raw controller values remain strings (v1 unlimited exceeds JSON's exact
    integer interchange range). Permissions are diagnostics, not delegation
    promises, and are never used to silently set or relax a limit.
    """
    validate_envelope(spec)
    report = {'schema_version': 'resource-envelope-inspection-v1', 'requested': dict(spec),
              'status': 'UNAVAILABLE', 'fallback_used': False, 'kernel_settings_changed': False,
              'tool_or_solver_launched': False, 'stress_test_performed': False, 'controllers': {},
              'process_uid': os.geteuid()}
    try:
        groups = _groups(spec)
        fields = _V1_FILES if spec['backend'] == V1 else _V2_FILES
        for controller, root in groups.items():
            names = [filename for key, filename in fields.items()
                     if ('pids' if key == 'max_tasks' else 'memory') == controller]
            if controller == 'memory' and spec['backend'] == V1:
                names.extend(['memory.use_hierarchy', 'memory.oom_control', 'memory.swappiness'])
            detail = {'path': str(root), 'directory_writable': os.access(str(root), os.W_OK),
                      'membership_writable': os.access(str(root / 'cgroup.procs'), os.W_OK), 'files': {}}
            report['controllers'][controller] = detail
            if root.is_dir():
                detail['directory_owner_uid'] = root.stat().st_uid
            for name in names:
                path = root / name
                item = {'exists': path.is_file(), 'writable': os.access(str(path), os.W_OK)}
                detail['files'][name] = item
                try:
                    item['raw_value'] = _read(path)
                except RuntimeError as exc:
                    item['error'] = str(exc)
        report['verification'] = _verify(spec, groups)
        report['status'] = 'VERIFIED'
        report['reason'] = 'current inherited kernel limits meet the explicitly selected contract'
    except (RuntimeError, OSError) as exc:
        report['reason'] = str(exc)
    return report
