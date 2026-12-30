"""Offline descriptor boundary checks using only a synthetic partition and model labels."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from autoresearchlab.slurm_preview import render_preview


def example(**updates):
    return {'start_at': 1_000, 'save_at': 1_542, 'release_at': 1_606,
            'model': 'RTX3090', 'count': 2, 'partition': 'demo_gpu', **updates}


def test_typed_single_node_request_floors_walltime_and_preserves_save_interval():
    slot = example()
    preview = json.loads(render_preview(slot, 'example-17'))
    assert preview['relative_options'] == ['--job-name=example-17', '--nodes=1', '--partition=demo_gpu',
                                           '--gres=gpu:rtx3090:2', '--time=10', '--signal=USR1@64']
    bounds = preview['admission']
    assert bounds['gpu_seconds'] == 1200 <= 2 * (slot['release_at'] - slot['start_at'])
    assert bounds['min_work_seconds'] == 1
    for start in (bounds['start_at'], bounds['latest_start_at']):
        end = start + bounds['wall_seconds']
        assert end <= slot['release_at']
        assert start < end - bounds['save_lead_seconds'] - 60
        assert end - bounds['save_lead_seconds'] <= slot['save_at']
    assert slot == example()


def test_explicit_alias_and_extra_metadata():
    rendered = render_preview(example(model='A6000', gres_type='synthetic_ampere', metadata='PRIVATE-VALUE'), 'demo')
    preview = json.loads(rendered)
    assert '--gres=gpu:synthetic_ampere:2' in preview['relative_options']
    assert preview['gpu']['verify_type_at_site']
    assert 'PRIVATE-VALUE' not in rendered
    assert '#SBATCH' not in rendered and '#!' not in rendered


def test_rounded_slot_must_cover_one_whole_work_unit():
    # 606 authorised seconds become 600, with 64 for saving and 60 for signal jitter.
    bounds = json.loads(render_preview(example(min_work_seconds=476), 'demo'))['admission']
    assert bounds['min_work_seconds'] == bounds['seconds_before_earliest_signal'] == 476
    with pytest.raises(ValueError, match='complete work unit'):
        render_preview(example(min_work_seconds=477), 'demo')


@pytest.mark.parametrize('seconds,lead,valid', [
    (59, 1, False), (60, 1, False), (119, 5, False), (120, 59, True),
    (120, 60, False), (179, 119, False), (180, 119, True),
    (70_000, 65_535, True), (70_000, 65_536, False),
])
def test_minute_rounding_and_early_signal_boundaries(seconds, lead, valid):
    slot = example(start_at=0, release_at=seconds, save_at=seconds - lead)
    if valid:
        request = json.loads(render_preview(slot, 'demo'))
        assert request['admission']['wall_seconds'] == seconds // 60 * 60
        assert f'--signal=USR1@{lead}' in request['relative_options']
    else:
        with pytest.raises(ValueError):
            render_preview(slot, 'demo')


@pytest.mark.parametrize('updates', [
    {'release_at': 2**63 - 1}, {'start_at': 1000.0}, {'start_at': True}, {'save_at': None}, {'save_at': 1000},
    {'release_at': 1542}, {'count': 0}, {'count': True}, {'count': 1.5},
    {'model': 'RTX\n#SBATCH'}, {'partition': 'one,two'}, {'partition': '-group'},
    {'gres_type': 'a:2'}, {'gres_type': ''}, {'model': '全角'},
    {'min_work_seconds': 0}, {'min_work_seconds': True}, {'min_work_seconds': 1.5},
])
def test_rejects_invalid_fields(updates):
    with pytest.raises(ValueError):
        render_preview(example(**updates), 'demo')


@pytest.mark.parametrize('job_id', [None, '', '-bad', 'has space', 'bad\n', 'a' * 65])
def test_rejects_invalid_job_id(job_id):
    with pytest.raises(ValueError):
        render_preview(example(), job_id)
