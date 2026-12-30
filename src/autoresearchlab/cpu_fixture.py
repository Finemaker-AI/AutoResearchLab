"""Reviewed, checkpointable full-batch momentum regression on fixed synthetic CPU data.

The worker owns the wall-clock deadline. A call to advance performs one epoch.
Rows have balanced x = +/-1. This makes the two coordinates independent and
allows verification of a restored model and its momentum without replaying epochs.
"""
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import random
import sys


_RATE = 1.0 / 256.0
_MOMENTUM = 0.5
_SOURCE_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _digest(obj):
    encoded = json.dumps(obj, sort_keys=True, allow_nan=False, separators=(',', ':')).encode('ascii')
    return hashlib.sha256(encoded).hexdigest()


def _integer(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{name} must be an integer in [{low}, {high}]')


@lru_cache(maxsize=16)
def _dataset(seed):
    rng = random.Random(seed)
    rows = []
    for i in range(192):
        x = (-1, 1)[i % 2]
        y = 1 + 2 * x + rng.randint(-24, 24) / 128
        rows.append((x, y))
    train, test = tuple(rows[:128]), tuple(rows[128:])
    # For balanced x=+/-1 the least-squares solution is (mean(y), mean(x*y)).
    optimum = (sum(y for _, y in train) / len(train), sum(x * y for x, y in train) / len(train))
    return train, test, optimum, _digest({'train': train, 'test': test})


def make_spec(seed: int, steps: int, max_seconds: int) -> dict:
    _integer(seed, 'seed', 0, 2**32 - 1)
    _integer(steps, 'steps', 1, 10_000)
    _integer(max_seconds, 'max_seconds', 1, 2**31 - 1)
    return {
        'protocol_version': 1, 'workload': 'synthetic_linear_momentum', 'resource': 'cpu',
        'seed': seed, 'steps': steps, 'max_seconds': max_seconds,
        'code_sha256': _SOURCE_SHA256, 'data_sha256': _dataset(seed)[3],
        'train_rows': 128, 'test_rows': 64, 'learning_rate': _RATE, 'momentum': _MOMENTUM,
        'runtime': f'{sys.implementation.name} {sys.version.split()[0]}, float mantissa {sys.float_info.mant_dig} bits',
    }


def validate_spec(spec) -> None:
    if type(spec) is not dict:
        raise ValueError('expected a JSON object for spec')
    expected = make_spec(spec.get('seed'), spec.get('steps'), spec.get('max_seconds'))
    if spec.keys() != expected.keys() or any(
        type(spec[k]) is not type(v) or spec[k] != v for k, v in expected.items()
    ):
        raise ValueError('spec does not match the reviewed workload, runtime or inputs')


@lru_cache(maxsize=64)
def _spec_digest(seed, steps, max_seconds):
    return _digest(make_spec(seed, steps, max_seconds))


def _pack(spec, step, intercept, slope, v_intercept, v_slope):
    state = {
        'spec_sha256': _spec_digest(spec['seed'], spec['steps'], spec['max_seconds']), 'step': step,
        'model': {'intercept': intercept, 'slope': slope},
        'optimizer': {'velocity_intercept': v_intercept, 'velocity_slope': v_slope},
    }
    return {**state, 'state_sha256': _digest(state)}


def initial_state(spec) -> dict:
    validate_spec(spec)
    return _pack(spec, 0, 0.0, 0.0, 0.0, 0.0)


# Exact-arithmetic residual satisfies r[0]=1, r[1]=1-rate, and
# r[t+1]=(1+momentum-rate)*r[t]-momentum*r[t-1]. The two real roots
# allow a constant-time check of both parameters and velocities at any epoch.
_TRACE = 1.0 + _MOMENTUM - _RATE
_GAP = math.sqrt(_TRACE**2 - 4 * _MOMENTUM)
_ROOT1 = (_TRACE + _GAP) / 2
_ROOT2 = (_TRACE - _GAP) / 2
_WEIGHT = (1 - _RATE - _ROOT2) / _GAP


def _residual(step):
    return _WEIGHT * _ROOT1**step + (1 - _WEIGHT) * _ROOT2**step


def validate_state(spec, state) -> None:
    validate_spec(spec)
    fields = {'step', 'spec_sha256', 'model', 'optimizer', 'state_sha256'}
    if type(state) is not dict or state.keys() != fields:
        raise ValueError('invalid checkpoint fields')
    step = state['step']
    _integer(step, 'step', 0, spec['steps'])
    if state['spec_sha256'] != _spec_digest(spec['seed'], spec['steps'], spec['max_seconds']):
        raise ValueError('checkpoint belongs to a different job spec')
    model, optimizer = state['model'], state['optimizer']
    if type(model) is not dict or model.keys() != {'intercept', 'slope'}:
        raise ValueError('invalid checkpoint model')
    if type(optimizer) is not dict or optimizer.keys() != {'velocity_intercept', 'velocity_slope'}:
        raise ValueError('invalid checkpoint optimizer')
    expected_residual = _residual(step)
    velocity_fraction = _residual(step - 1) - expected_residual if step else 0.0
    for key, target in zip(('intercept', 'slope'), _dataset(spec['seed'])[2]):
        values = [(model[key], target * (1 - expected_residual)),
                  (optimizer['velocity_' + key], target * velocity_fraction)]
        for value, expected in values:
            if type(value) is not float or not math.isclose(value, expected, rel_tol=0.0, abs_tol=1e-12):
                raise ValueError('model or momentum inconsistent with the checkpoint epoch')
    if state['state_sha256'] != _digest({k: state[k] for k in fields if k != 'state_sha256'}):
        raise ValueError('checkpoint content digest mismatch')


def advance(spec, state) -> dict:
    validate_state(spec, state)
    if state['step'] == spec['steps']:
        raise ValueError('training already completed')
    intercept, slope = state['model']['intercept'], state['model']['slope']
    target_intercept, target_slope = _dataset(spec['seed'])[2]
    # These are the negative full-batch gradients of one half the mean squared error.
    vi = _MOMENTUM * state['optimizer']['velocity_intercept'] + _RATE * (target_intercept - intercept)
    vs = _MOMENTUM * state['optimizer']['velocity_slope'] + _RATE * (target_slope - slope)
    return _pack(spec, state['step'] + 1, intercept + vi, slope + vs, vi, vs)


def result(spec, state) -> dict:
    validate_state(spec, state)
    if state['step'] != spec['steps']:
        raise ValueError('results require a completed checkpoint')
    train, test, optimum, _ = _dataset(spec['seed'])
    intercept, slope = state['model']['intercept'], state['model']['slope']

    def mse(rows):
        return sum((intercept + slope * x - y)**2 for x, y in rows) / len(rows)

    return {
        'spec_sha256': state['spec_sha256'], 'checkpoint_sha256': state['state_sha256'],
        'seed': spec['seed'], 'step': state['step'], 'model': dict(state['model']),
        'train_mse': mse(train), 'heldout_mse': mse(test),
        'baseline_heldout_mse': sum((optimum[0] - y)**2 for _, y in test) / len(test),
    }
