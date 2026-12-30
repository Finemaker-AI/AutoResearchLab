"""Render an offline, single-node Slurm resource request for an already admitted slot.

The absolute bounds are epoch seconds. A future site adapter must convert them to
site-local --begin and --deadline values and recheck admission at actual start.
See https://slurm.schedmd.com/sbatch.html and https://slurm.schedmd.com/gres.html.
"""
import json
import re


# Four-digit Gregorian dates supported by the documented date-time syntax.
_MIN_EPOCH = -62_135_596_800  # 0001-01-01T00:00:00Z
_MAX_EPOCH = 253_402_300_799  # 9999-12-31T23:59:59Z
_IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}')


def _identifier(value, field):
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError(f'{field} must be a single ASCII identifier of at most 64 characters')
    return value


def _integer(value, field, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'{field} must be an integer in [{minimum}, {maximum}]')
    return value


def render_preview(slot: dict, job_id: str) -> str:
    """Return reviewable JSON. Raise ValueError if timing or identifiers are unrepresentable."""
    if type(slot) is not dict:
        raise ValueError('slot must be an object')
    job_id = _identifier(job_id, 'job_id')
    partition = _identifier(slot.get('partition'), 'partition')
    model = _identifier(slot.get('model'), 'model')
    gres_type = _identifier(slot.get('gres_type', model.lower()), 'gres_type')
    count = _integer(slot.get('count'), 'count', 1, 2**31 - 1)
    start, save, release = (
        _integer(slot.get(k), k, _MIN_EPOCH, _MAX_EPOCH) for k in ('start_at', 'save_at', 'release_at')
    )
    if not start < save < release:
        raise ValueError('expected start_at < save_at < release_at')

    # --time rounds supplied seconds UP to a minute; 0 would request unlimited time.
    minutes = (release - start) // 60
    if not 1 <= minutes < 2**31:
        raise ValueError('slot cannot be represented as a positive finite wall time in minutes')
    wall_seconds = minutes * 60
    lead = release - save
    if lead > 65535:
        raise ValueError('checkpoint lead exceeds the Slurm signal limit of 65535 seconds')
    # Without B:, the signal target is job steps. It may arrive 60 seconds early.
    # Preserve the full original checkpoint interval, even when rounding down.
    min_work = _integer(slot.get('min_work_seconds', 1), 'min_work_seconds', 1, 2**63 - 1)
    work_seconds = wall_seconds - lead - 60
    if work_seconds < min_work:
        raise ValueError('rounded slot cannot fit a complete work unit before the earliest signal')

    latest_start = release - wall_seconds
    preview = {
        'kind': 'offline_slurm_preview',
        'job_id': job_id,
        'gpu': {'model': model, 'gres_type': gres_type, 'count': count, 'verify_type_at_site': True},
        'relative_options': [
            f'--job-name={job_id}', '--nodes=1', f'--partition={partition}',
            f'--gres=gpu:{gres_type}:{count}', f'--time={minutes}', f'--signal=USR1@{lead}',
        ],
        'admission': {
            'start_at': start, 'latest_start_at': latest_start, 'save_at': save, 'release_at': release,
            'wall_seconds': wall_seconds, 'gpu_seconds': count * wall_seconds,
            'save_lead_seconds': lead, 'min_work_seconds': min_work,
            'seconds_before_earliest_signal': work_seconds,
        },
        'site_integration': [
            'Verify the partition and GPU type against site policy and configuration.',
            'Translate start_at and release_at to site-local --begin and --deadline; admission depends on the actual start.',
            'If the actual start falls outside [start_at, latest_start_at], discard this request and replan.',
            'Install a USR1 checkpoint handler in the training job step. Slurm may signal up to 60 seconds early.',
            'The application must checkpoint and exit by release_at. Site OverTimeLimit and KillWait can delay termination.',
        ],
    }
    return json.dumps(preview, indent=2, allow_nan=False) + '\n'
