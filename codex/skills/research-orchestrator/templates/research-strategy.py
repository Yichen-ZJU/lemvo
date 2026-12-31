#!/usr/bin/env python3
"""Research strategy telemetry, intervention-tier tracking, and macro-review gate.

This module provides deterministic multi-source experiment consolidation,
comparable metric-scoped anchor tracking, family saturation analysis,
config duplicate detection, portfolio incubation tracking, failure-taxonomy
persistence, and plateau/incrementalism detection for Lemvo v2.2.
Python 3.6+ stdlib only.
"""
import argparse
import ast
from contextlib import contextmanager
import datetime
try:
    import fcntl
except ImportError:
    fcntl = None
try:
    import msvcrt
except ImportError:
    msvcrt = None
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import uuid


if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import lemvo_common as _lc
_ev = _lc.load_sibling(__file__, 'research-evidence.py')
_delivery = _lc.load_sibling(__file__, 'job-delivery.py')

VERSION = '4.1.15'
STRATEGY_VERSION_INT = 4
LEGACY_SNAPSHOT_SCHEMA_VERSION = 1
STRATEGY_STATE = '.lemvo-strategy-state.json'
STRATEGY_POLICY = '.lemvo-strategy-policy.json'
PORTFOLIO_FILE = '.lemvo-portfolio.json'
DIRECTIONS_FILE = '.lemvo-directions.json'
VALID_DIRECTION_STATUSES = ('queued', 'probing', 'active', 'promoted', 'parked', 'exhausted')
JOBS_HISTORY_FILE = '.lemvo-jobs-history.jsonl'
HYPOTHESIS_LEDGER_FILE = '.lemvo-hypothesis-ledger.json'
PI_VERDICTS_FILE = '.lemvo-pi-verdicts.jsonl'
EMPIRICAL_CARDS_FILE = '.lemvo-cards.jsonl'
ACTIVE_BLUEPRINT_FILE = '.lemvo-active-blueprint.json'
COMMITMENT_STATE_FILE = '.lemvo-commitment-state.json'
SUPERVISOR_STATE_FILE = '.lemvo-supervisor-state.json'
EXPERIMENTS_LOG = 'logs/experiments.jsonl'
RESULTS_TSV = 'results.tsv'
TAXONOMY_LOG = 'logs/failure-taxonomy.jsonl'
VALID_TIERS = ('T0', 'T1', 'T2', 'T3')
VALID_REVIEW_MODES = ('advisory', 'gate')
VALID_IC_MODES = ('auto', 'gate', 'advisory', 'off')
VALID_PI_MODES = ('on_demand', 'off', 'always')
VALID_SUPERVISOR_MODES = ('event_driven', 'off')
VALID_CONSTRAINT_KINDS = (
    'safety_boundary', 'approved_resource_cap', 'availability_snapshot',
    'design_default', 'scientific_assumption', 'confirmation_lock',
)
VALID_CONSTRAINT_AUTHORITIES = (
    'user_explicit', 'safety_inherent', 'approved_envelope',
    'agent_proposed', 'inferred', 'needs_source',
)
PROTECTED_AUTHORITIES = frozenset(('user_explicit', 'safety_inherent', 'approved_envelope'))
REVISABLE_AUTHORITIES = frozenset(('agent_proposed', 'inferred', 'needs_source'))
DEFAULT_POLICY = {
    'enabled': True,
    'macro_review_threshold': 5,
    'macro_review_mode': 'advisory',
    'incubation_budget': 3,
    'family_saturation_runs': 4,
    'shared_hypothesis_budget': 4,
    'pi_arbiter_mode': 'off',
    'max_consecutive_toy_runs': 6,
    'max_consecutive_diagnostic_runs': 8,
    'max_small_model_runs': 5,
    'max_consecutive_smoke_failures': 4,
    'allow_synthetic_campaign': False,
    'allow_small_model_campaign': False,
    'target_min_model_b': None,
    'noise_band': None,
    'direction': 'maximize',
    'idea_cadence_logical_runs': 4,
    'idea_checkpoint_mode': 'advisory',
    'ideation_tournament_enabled': False,
    't1_window_size': 4,
    't1_lock_min_count': 3,
    'tension_anomaly_enabled': True,
    'paper_matrix_enabled': True,
    'min_nontrivial_train_examples': 250,
    'max_turns_without_decision_change': 3,
    'supervisor_mode': 'event_driven',
    'supervisor_periodic_work_turns': 0,
    'default_direction_probe_budget': 3,
    'direction_pivot_threshold': 5,
}

_NON_COMPLETED_STATES = (
    'crash', 'timeout', 'metric-error', 'metric_error', 'eng_failure',
    'failed', 'dispatched', 'trained_unevaluated', 'no-op', 'blocked',
)
_LIFECYCLE_PENDING_STATES = _ev.PENDING_STATES
_NULL_VERDICT_PATTERNS = (
    'discard', 'null', 'below gate', 'below_gate', 'rejected', 'saturating',
    'additive-neutral', 'not confirmed', 'acceptance gate missed',
    'within seed band', 'within +/-', 'null on primary', 'duplicate-of',
    'same-config replicate', 'does not exceed', 'missed by', 'below every component',
)
_SECONDARY_ENDPOINT_MARKERS = (
    'secondary', 'sub-metric', 'submetric', 'auxiliary',
    'invariant subset', 'unchanged subset', 'guard metric',
)
_PRIORITY_METRIC_KEYS = _ev.PRIORITY_METRIC_KEYS
_T0_KEYWORDS = (
    'baseline', 'seedvar', 'seed_var', 'seed2', 'seed_match', 'replicate',
    'budget2x', 'budget3x', 'backbone512', 'accept2x',
)
_T3_KEYWORDS = (
    'architecture', 'architectural', 'paradigm', 'steer_vec', 'activation',
    'representation', 'reformulat', 'multi_stage', 'leap',
)
_T3_BOUNDARY_RE = re.compile(r'(?:^|[^a-z0-9])arch(?:$|[^a-z0-9])')
_T1_KEYWORDS = (
    'lambda', 'sweep', 'doseup', 'weight', 'order', 'midonly', 'bottomfix',
    'intra_top', 'origemphasis', 'soup', 'ens3', 'ensemble', 'margin',
    'invariance_kl', 'suppression', 'antibleed',
)
_T1_BOUNDARY_RE = re.compile(
    r'(?:^|[^a-z0-9])(x2|x3|l00|l01|l03|l10)(?:$|[^a-z0-9])'
)
_T2_KEYWORDS = (
    'new_mechanism', 'counterfactual_gen', 'verifier', 'search',
    'rerank', 'distill', 'dpo', 'grpo', 'escalate', 'incubate', 'bleedrank',
    'selective_logprob', 'selective_v2',
)
_SYNTHETIC_TOY_RE = re.compile(
    r'(?:^|[^a-z0-9])(synthetic(?!_cf)|toy|grid\d+|red[-_ ]?circle|paired[-_]scenes|fake[-_]?policy|mock[-_](?:model|data|eval|policy))(?:$|[^a-z0-9])'
)
_FROZEN_PROBE_RE = re.compile(
    r'(cached[-_](?:spatial[-_]|prefix[-_]|branch[-_])?(?:readout|replay)|frozen[-_](?:feature[-_]|parent[-_])?(?:readout|legend|probe)|linear[-_]probe|program[-_]readout[-_]cv)'
)
_MICRO_SPLIT_RE = re.compile(
    r'(?:^|[^a-z0-9])(?:dev|val|test|train|pilot|limit|first|last)(?:8|12|16|20|24|32|40|42|48|64)(?:$|[^a-z0-9])'
)
_MICRO_STEP_TAG_RE = re.compile(
    r'(?:^|[^a-z0-9])(?:one|two|four|1|2|4|8|10|12|16|20)[-_]?steps?(?:$|[^a-z0-9])'
)
_MICRO_SCOPE_COUNT_RE = re.compile(
    r'(?:^|[^a-z0-9])(\d{1,2})\s*(?:-\s*)?(?:dev[-\s]+|train[-\s]+|fresh[-\s]+|selected[-\s]+|reviewed[-\s]+|visibility[-\s]+selected[-\s]+|scene[-\s]+disjoint[-\s]+|balanced[-\s]+|star[- ]?6k[-\s]+|additional[-\s]+)*(?:scenes?|pairs?|targets?)(?:$|[^a-z0-9])'
)
_DIAGNOSTIC_MARKER_RE = re.compile(
    r'(?:^|[^a-z0-9])(diag|diagnos\w*|factorial|audit|smoke|probe|retention|wording|sensitivity|margin[-_]?dist\w*|outline[-_]?smoke|check)(?:$|[^a-z0-9])'
)
_MODEL_FAMILY_RE = re.compile(
    r'(?:^|[^a-z0-9])(qwen[\d.]*|llama[\d.-]*|gemma[\d.-]*|mistral|mixtral|internvl[\d.-]*|llava|phi[\d.-]*|deepseek|glm[\d.-]*|minicpm|smolvlm|yi|baichuan|molmo|paligemma|pixtral|mllm|vlm|llm|instruct|student|teacher|backbone)(?:$|[^a-z0-9])',
    re.I,
)
_DECIMAL_MODEL_B_RE = re.compile(r'(?<![a-z0-9.])(\d+\.\d+)b(?![a-z0-9])', re.I)
_SHORTHAND_SUB1B_RE = re.compile(r'(?<![a-z0-9.])0([1-9])b(?![a-z0-9])', re.I)
_INT_MODEL_B_RE = re.compile(
    r'(?<![a-z0-9.])(1|2|3|4|7|8|9|10|11|12|13|14|20|24|27|30|32|34|70|72)b(?![a-z0-9])',
    re.I,
)
_FIDELITY_CFG_STR_KEYS = (
    'kind', 'mode', 'data', 'dataset', 'train', 'dev', 'val', 'test', 'split',
    'manifest', 'train_layout', 'eval_layout', 'benchmark', 'eval_contract',
)
_MICRO_SAMPLE_KEYS = (
    'n', 'limit', 'n_eval', 'eval_limit', 'dev_limit', 'n_per_split',
    'n_scenes', 'n_questions', 'n_samples', 'n_train', 'train_limit',
    'scenes', 'train_scenes', 'dev_scenes', 'eval_scenes',
    'pairs', 'n_pairs', 'pair_count', 'train_pairs', 'dev_pairs',
    'reviewed_targets', 'provisional_visual_pass_scenes', 'examples',
)
_MICRO_STEP_KEYS = ('updates', 'max_steps', 'train_steps', 'optimizer_steps', 'steps')
_SEED_TAG_RE = re.compile(r'(?:^|[^a-z0-9])seed[-_ ]?(\d+)(?:$|[^a-z0-9])', re.I)
_SCALING_INTENT_RE = re.compile(
    r'(?:'
    r'\b(?:two|three|four|multi|extra|additional)[-_ ]*seeds?\b|'
    r'\b(?:both|multiple|all)[-_ ]*seeds?\b|'
    r'\bseed[-_ ]?(?:43|44|45|456|789|1011|2|3|4|5|6|7|8|9)\b|'
    r'\bmulti[-_ ]?bench(?:mark)?s?\b|'
    r'\b(?:all[-_ ]*arm|four[-_ ]*arm)[-_ ]*(?:two[-_ ]*seed|eval\w*|sweep\w*)\b|'
    r'\bheld[-_ ]*out[-_ ]+(?:all[-_ ]*arm|two[-_ ]*seed|multi[-_ ]*bench)|'
    r'\b(?:cross[-_ ]?benchmark|ood[-_ ]*sweep|scale[-_ ]*up[-_ ]*seeds?)\b'
    r')',
    re.I,
)
_BASELINE_ONLY_RE = re.compile(
    r'\b(?:baseline|base[-_ ]*model|student[-_ ]*base|teacher[-_ ]*base|control)\b',
    re.I,
)
_BUNDLED_JOB_RE = re.compile(
    r'(?:(?:four|all|multi)[-_ ]*(?:arm|seed)|two[-_ ]?seed|seed\d+[-_ ]\d+|789[-_ ]1011)',
    re.I,
)
_CANDIDATE_SCRIPT_RE = re.compile(
    r'^(?!audit_|score_|test_)(?:.*(?:step|policy|grounded|candidate|verifier)[_-]?eval|.*eval[_-]?(?:step|grounded|policy)|.*_steps?[_-]?(?:policy|eval)\.py$|grounded[_-]stage\d+\.py$)',
    re.I,
)
_LOWER_BETTER_SEC_RE = re.compile(
    r'(?:chair|halluc|err(?:or)?|loss|latency|sec(?:onds)?|ms|cap(?:s|_rate)?|fpr|token|fwd|ppl|perplex|wall)',
    re.I,
)
_COST_TIME_KEY_RE = re.compile(
    r'(?:latency|sec(?:onds)?|ms|fwd|forwards|token|wall|p99|time)',
    re.I,
)
_COST_ENDPOINT_SCAN_RE = re.compile(
    r'(?:^|[._-])(?:latency(?:_ms|_s)?|p99_ms|wall_sec|wall_seconds|mean_seconds|seconds|elapsed_seconds|'
    r'extra_forwards|auxiliary_forwards|blind_forwards|chairs?|chair_i|chair_s|halluc(?:ination)?(?:_rate)?|'
    r'fpr|err(?:or)?_rate|loss|perplex(?:ity)?|ppl)$',
    re.I,
)
_FUTURE_GOAL_PREFIX_RE = re.compile(
    r'(?:future|goal|aim|target|plan(?:ned)?|intended|upcoming|next|towards?|not|no|never|'
    r'fail(?:ed)?|miss(?:ed)?|below|without|unmet|pending|hope|seek|aspir\w*)\s*(?:is|to|for|:|=|the|reach|hit|achieve)?\s*$',
    re.I,
)
_GUARD_FAIL_WORD_RE = re.compile(
    r'\b(?:fail(?:ed)?|violat(?:ed)?|regress(?:ed|ion)?|drop(?:ped)?|collaps(?:ed|e)|broken|false)\b',
    re.I,
)
_GUARD_DELTA_KEY_RE = re.compile(
    r'(?:retention|recall|swap|guard|docvqa|tqa|inv(?:ariant)?|ood|ground(?:ed)?)[_-]?delta$',
    re.I,
)
_TRAIN_DOSE_KEYS = ('train_rows', 'train_examples', 'n_train', 'train_limit', 'train_pairs', 'examples')
_EVAL_DOSE_KEYS = ('infer_rows', 'n_eval', 'eval_limit', 'eval_rows', 'total', 'n')


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def atomic_write(path, value):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.' + p.name + '-', dir=str(p.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            if isinstance(value, str):
                fh.write(value)
            else:
                json.dump(value, fh, ensure_ascii=False, indent=2)
                fh.write('\n')
        os.replace(tmp, str(p))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def locked_append_jsonl(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    lock_path = p.parent / ('.' + p.name + '.lock')
    with _locked_path(lock_path):
        _append_jsonl_unlocked(p, obj)


def _append_jsonl_unlocked(path, obj):
    with open(str(path), 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(obj, ensure_ascii=False, allow_nan=False) + '\n')
        fh.flush()
        os.fsync(fh.fileno())


@contextmanager
def _locked_path(lock_path):
    p = Path(lock_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open('a+b') as lfh:
        if fcntl is not None:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_EX)
        elif msvcrt is not None:
            if lfh.seek(0, 2) == 0:
                lfh.write(b'0')
                lfh.flush()
            lfh.seek(0)
            msvcrt.locking(lfh.fileno(), msvcrt.LK_LOCK, 1)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)
            elif msvcrt is not None:
                lfh.seek(0)
                msvcrt.locking(lfh.fileno(), msvcrt.LK_UNLCK, 1)


def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError, UnicodeError):
        return default


_to_float = _ev.metric_float


def _normalize_direction(val):
    s = str(val or '').strip().lower()
    if s in ('minimize', 'lower', 'min'):
        return 'minimize'
    if s in ('maximize', 'higher', 'max'):
        return 'maximize'
    return None


def _normalize_review_mode(val):
    s = str(val or '').strip().lower()
    if s in VALID_REVIEW_MODES:
        return s
    return None


def _normalize_ic_mode(val):
    s = str(val or '').strip().lower()
    if s in VALID_IC_MODES:
        return s
    return None


def _normalize_pi_mode(val):
    s = str(val or '').strip().lower()
    if s in VALID_PI_MODES:
        return s
    return None


def _normalize_supervisor_mode(val):
    s = str(val or '').strip().lower()
    if s in VALID_SUPERVISOR_MODES:
        return s
    return None


def _task_md_hints(root):
    hints = {}
    for rel in ('TASK.md', 'task/TASK.md'):
        p = Path(root) / rel
        if not p.is_file():
            continue
        try:
            raw = p.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        lines = raw.splitlines()
        if not lines or lines[0].strip() != '---':
            continue
        for line in lines[1:60]:
            if line.strip() == '---':
                break
            m = re.match(r'^\s*([A-Za-z_][\w-]*)\s*:\s*([^#\n]+)', line)
            if not m:
                continue
            k, v = m.group(1), m.group(2).strip().strip('"\'')
            if k == 'direction':
                d = _normalize_direction(v)
                if d and 'direction' not in hints:
                    hints['direction'] = d
            elif k in ('metric_name', 'primary_metric') and v and 'primary_metric' not in hints:
                hints['primary_metric'] = v
        if hints:
            break
    return hints


def _state_strategy_hints(root):
    p = Path(root) / 'research-state.yaml'
    hints = {}
    if p.is_file():
        try:
            raw = p.read_text(encoding='utf-8', errors='replace')
        except OSError:
            raw = ''
        in_strategy = False
        in_eval_contract = False
        eval_indent = -1
        declared = []
        for line in raw.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith('#'):
                continue
            indent = len(line) - len(line.lstrip(' '))
            if indent == 0:
                in_strategy = bool(re.match(r'^strategy\s*:', line))
                in_eval_contract = bool(re.match(r'^eval_contract\s*:', line))
                eval_indent = 0 if in_eval_contract else -1
                if in_strategy or in_eval_contract:
                    continue
            elif re.match(r'^\s*eval_contract\s*:\s*$', line):
                in_eval_contract = True
                eval_indent = indent
                continue
            elif in_eval_contract and indent <= eval_indent:
                in_eval_contract = False

            if in_eval_contract:
                lm = re.match(r'^\s*-\s*([A-Za-z0-9_.-]+)\s*$', line)
                if lm:
                    declared.append(lm.group(1))
                    continue

            m = re.match(r'^\s*([A-Za-z_][\w-]*)\s*:\s*([^#\n]+)', line)
            if not m:
                continue
            k, v = m.group(1), m.group(2).strip().strip('"\'')
            if k == 'metrics' and in_eval_contract and v.startswith('[') and v.endswith(']'):
                items = [x.strip().strip('"\'') for x in v[1:-1].split(',') if x.strip()]
                if items:
                    declared.extend(x for x in items if x not in declared)
            elif k == 'primary_metric' and v:
                hints['primary_metric'] = v
            elif k == 'direction':
                d = _normalize_direction(v)
                if d:
                    hints['direction'] = d
            elif k == 'noise_band' and (in_strategy or 'noise_band' not in hints):
                f = _to_float(v)
                if f is not None and f >= 0:
                    hints['noise_band'] = f
            elif k == 'macro_review_threshold' and in_strategy:
                try:
                    hints['macro_review_threshold'] = int(v)
                except ValueError:
                    pass
            elif k == 'macro_review_mode' and in_strategy:
                rm = _normalize_review_mode(v)
                if rm:
                    hints['macro_review_mode'] = rm
            elif k == 'incubation_budget' and in_strategy:
                try:
                    hints['incubation_budget'] = max(1, int(v))
                except ValueError:
                    pass
            elif k == 'family_saturation_runs' and in_strategy:
                try:
                    hints['family_saturation_runs'] = max(1, int(v))
                except ValueError:
                    pass
            elif k == 'max_consecutive_toy_runs' and in_strategy:
                try:
                    hints['max_consecutive_toy_runs'] = max(1, int(v))
                except ValueError:
                    pass
            elif k == 'max_consecutive_diagnostic_runs' and in_strategy:
                try:
                    hints['max_consecutive_diagnostic_runs'] = max(1, int(v))
                except ValueError:
                    pass
            elif k == 'max_small_model_runs' and in_strategy:
                try:
                    hints['max_small_model_runs'] = max(1, int(v))
                except ValueError:
                    pass
            elif k == 'allow_synthetic_campaign' and in_strategy:
                try:
                    hints['allow_synthetic_campaign'] = _parse_bool(v)
                except ValueError:
                    pass
            elif k == 'allow_small_model_campaign' and in_strategy:
                try:
                    hints['allow_small_model_campaign'] = _parse_bool(v)
                except ValueError:
                    pass
            elif k == 'target_min_model_b' and in_strategy:
                f = _to_float(v)
                if f is not None and f > 0:
                    hints['target_min_model_b'] = f
            elif k == 'idea_cadence_logical_runs' and in_strategy:
                try:
                    hints['idea_cadence_logical_runs'] = max(0, int(v))
                except ValueError:
                    pass
            elif k == 'idea_checkpoint_mode' and in_strategy:
                icm = _normalize_ic_mode(v)
                if icm:
                    hints['idea_checkpoint_mode'] = icm
            elif k in ('tension_anomaly_enabled', 'paper_matrix_enabled', 'ideation_tournament_enabled') and in_strategy:
                try:
                    hints[k] = _parse_bool(v)
                except ValueError:
                    pass
            elif k == 'max_turns_without_decision_change' and in_strategy:
                try:
                    hints[k] = max(1, int(v))
                except ValueError:
                    pass
            elif k == 'supervisor_periodic_work_turns' and in_strategy:
                try:
                    hints[k] = max(0, int(v))
                except ValueError:
                    pass
            elif k == 'supervisor_mode' and in_strategy:
                sm = _normalize_supervisor_mode(v)
                if sm:
                    hints['supervisor_mode'] = sm
        if declared:
            hints['declared_metrics'] = declared
            hints.setdefault('primary_metric', declared[0])

    task_hints = _task_md_hints(root)
    for k, v in task_hints.items():
        hints.setdefault(k, v)
    return hints


def load_policy(root=Path('.')):
    root = Path(root)
    pol = dict(DEFAULT_POLICY)
    hints = _state_strategy_hints(root)
    explicit_direction = 'direction' in hints
    explicit_mr_mode = 'macro_review_mode' in hints
    explicit_ic_mode = 'idea_checkpoint_mode' in hints
    pol.update(hints)
    file_pol = load_json(root / STRATEGY_POLICY, None)
    if isinstance(file_pol, dict):
        if isinstance(file_pol.get('enabled'), bool):
            pol['enabled'] = file_pol['enabled']
        for int_key, lo in (
            ('macro_review_threshold', 0), ('incubation_budget', 1), ('family_saturation_runs', 1),
            ('shared_hypothesis_budget', 2), ('max_consecutive_toy_runs', 1),
            ('max_consecutive_diagnostic_runs', 1), ('max_small_model_runs', 1),
            ('idea_cadence_logical_runs', 0), ('t1_window_size', 2), ('t1_lock_min_count', 2),
            ('min_nontrivial_train_examples', 50),
            ('max_turns_without_decision_change', 1),
            ('supervisor_periodic_work_turns', 0),
            ('default_direction_probe_budget', 1),
            ('direction_pivot_threshold', 2),
        ):
            v = file_pol.get(int_key)
            if isinstance(v, int) and not isinstance(v, bool) and v >= lo:
                pol[int_key] = v
        pm_mode = _normalize_pi_mode(file_pol.get('pi_arbiter_mode'))
        if pm_mode:
            pol['pi_arbiter_mode'] = pm_mode
        sv_mode = _normalize_supervisor_mode(file_pol.get('supervisor_mode'))
        if sv_mode:
            pol['supervisor_mode'] = sv_mode
        for bool_k in ('allow_synthetic_campaign', 'allow_small_model_campaign', 'tension_anomaly_enabled', 'paper_matrix_enabled', 'ideation_tournament_enabled'):
            if isinstance(file_pol.get(bool_k), bool):
                pol[bool_k] = file_pol[bool_k]
        tmb = _to_float(file_pol.get('target_min_model_b'))
        if tmb is not None and tmb > 0:
            pol['target_min_model_b'] = tmb
        nb = _to_float(file_pol.get('noise_band'))
        if nb is not None and nb >= 0:
            pol['noise_band'] = nb
        d = _normalize_direction(file_pol.get('direction'))
        if d:
            pol['direction'] = d
            explicit_direction = True
        rm = _normalize_review_mode(file_pol.get('macro_review_mode'))
        if rm:
            pol['macro_review_mode'] = rm
            explicit_mr_mode = True
        icm = _normalize_ic_mode(file_pol.get('idea_checkpoint_mode'))
        if icm:
            pol['idea_checkpoint_mode'] = icm
            explicit_ic_mode = True
        pm = file_pol.get('primary_metric')
        if isinstance(pm, str) and pm.strip():
            pol['primary_metric'] = pm.strip()
    env_thr = os.environ.get('LEMVO_MACRO_REVIEW_THRESHOLD')
    if env_thr is not None and env_thr.strip() != '':
        try:
            n = int(env_thr.strip())
            if n >= 0:
                pol['macro_review_threshold'] = n
        except ValueError:
            pass
    env_mode = _normalize_review_mode(os.environ.get('LEMVO_MACRO_REVIEW_MODE'))
    if env_mode:
        pol['macro_review_mode'] = env_mode
        explicit_mr_mode = True
    env_ic_mode = _normalize_ic_mode(os.environ.get('LEMVO_IDEA_CHECKPOINT_MODE'))
    if env_ic_mode:
        pol['idea_checkpoint_mode'] = env_ic_mode
        explicit_ic_mode = True
    env_ic_cad = os.environ.get('LEMVO_IDEA_CADENCE_RUNS')
    if env_ic_cad is not None and env_ic_cad.strip() != '':
        try:
            nc = int(env_ic_cad.strip())
            if nc >= 0:
                pol['idea_cadence_logical_runs'] = nc
        except ValueError:
            pass
    env_sh_budget = os.environ.get('LEMVO_SHARED_HYPOTHESIS_BUDGET')
    if env_sh_budget is not None and env_sh_budget.strip() != '':
        try:
            nb = int(env_sh_budget.strip())
            if nb >= 2:
                pol['shared_hypothesis_budget'] = nb
        except ValueError:
            pass
    env_pi = _normalize_pi_mode(os.environ.get('LEMVO_PI_ARBITER_MODE'))
    if env_pi:
        pol['pi_arbiter_mode'] = env_pi
    env_toy = os.environ.get('LEMVO_MAX_CONSECUTIVE_TOY_RUNS')
    if env_toy is not None and env_toy.strip() != '':
        try:
            nt = int(env_toy.strip())
            if nt >= 1:
                pol['max_consecutive_toy_runs'] = nt
        except ValueError:
            pass
    env_synth = os.environ.get('LEMVO_ALLOW_SYNTHETIC_CAMPAIGN')
    if env_synth is not None and env_synth.strip() != '':
        try:
            pol['allow_synthetic_campaign'] = _parse_bool(env_synth)
        except ValueError:
            pass
    env_diag = os.environ.get('LEMVO_MAX_CONSECUTIVE_DIAGNOSTIC_RUNS')
    if env_diag is not None and env_diag.strip() != '':
        try:
            nd = int(env_diag.strip())
            if nd >= 1:
                pol['max_consecutive_diagnostic_runs'] = nd
        except ValueError:
            pass
    env_small = os.environ.get('LEMVO_MAX_SMALL_MODEL_RUNS')
    if env_small is not None and env_small.strip() != '':
        try:
            ns = int(env_small.strip())
            if ns >= 1:
                pol['max_small_model_runs'] = ns
        except ValueError:
            pass
    env_allow_small = os.environ.get('LEMVO_ALLOW_SMALL_MODEL_CAMPAIGN')
    if env_allow_small is not None and env_allow_small.strip() != '':
        try:
            pol['allow_small_model_campaign'] = _parse_bool(env_allow_small)
        except ValueError:
            pass
    env_min_b = os.environ.get('LEMVO_TARGET_MIN_MODEL_B')
    if env_min_b is not None and env_min_b.strip() != '':
        tmb = _to_float(env_min_b)
        if tmb is not None and tmb > 0:
            pol['target_min_model_b'] = tmb
    env_wt = os.environ.get('LEMVO_MAX_TURNS_WITHOUT_DECISION_CHANGE')
    if env_wt is not None and env_wt.strip() != '':
        try:
            nwt = int(env_wt.strip())
            if nwt >= 1:
                pol['max_turns_without_decision_change'] = nwt
        except ValueError:
            pass
    env_svm = _normalize_supervisor_mode(os.environ.get('LEMVO_SUPERVISOR_MODE'))
    if env_svm:
        pol['supervisor_mode'] = env_svm
    env_svp = os.environ.get('LEMVO_SUPERVISOR_PERIODIC_WORK_TURNS')
    if env_svp is not None and env_svp.strip() != '':
        try:
            nsp = int(env_svp.strip())
            if nsp >= 0:
                pol['supervisor_periodic_work_turns'] = nsp
        except ValueError:
            pass
    env_tourn = os.environ.get('LEMVO_IDEATION_TOURNAMENT')
    if env_tourn is not None and env_tourn.strip() != '':
        try:
            pol['ideation_tournament_enabled'] = _parse_bool(env_tourn)
        except ValueError:
            pass
    env_dpb = os.environ.get('LEMVO_DIRECTION_PROBE_BUDGET')
    if env_dpb is not None and env_dpb.strip() != '':
        try:
            ndpb = int(env_dpb.strip())
            if ndpb >= 1:
                pol['default_direction_probe_budget'] = ndpb
        except ValueError:
            pass
    env_dpt = os.environ.get('LEMVO_DIRECTION_PIVOT_THRESHOLD')
    if env_dpt is not None and env_dpt.strip() != '':
        try:
            ndpt = int(env_dpt.strip())
            if ndpt >= 2:
                pol['direction_pivot_threshold'] = ndpt
        except ValueError:
            pass
    pol['_explicit_direction'] = explicit_direction
    pol['_explicit_macro_review_mode'] = explicit_mr_mode
    pol['_explicit_idea_checkpoint_mode'] = explicit_ic_mode
    return pol


_TSV_NAMED_ID_COLS = ('run_id', 'exp_id', 'experiment', 'id', 'name', 'trial_id',
                      'project_uid', 'run_uid', 'attempt_uid', 'observation_uid')
_TSV_AUX_NUMERIC_COLS = frozenset((
    'captions_at_cap', 'cap', 'caps', 'seed', 'step', 'steps',
    'iteration', 'cycle', 'n', 'n_eval', 'total', 'aux_count',
))


def _parse_tsv_records(tp, source_label='results.tsv'):
    rows = []
    if not tp.is_file():
        return rows
    try:
        lines = tp.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return rows
    if not lines:
        return rows

    first_cols = lines[0].split('\t')
    h0_norm = [c.strip().lower() for c in first_cols]
    named_header = (
        len(h0_norm) >= 2
        and h0_norm[0] in _TSV_NAMED_ID_COLS
        and _to_float(first_cols[3] if len(first_cols) > 3 else None) is None
    )
    if named_header:
        headers = [c.strip() for c in first_cols]
        reserved = frozenset((
            'run_id', 'exp_id', 'experiment', 'id', 'name', 'trial_id',
            'split', 'eval_contract', 'family_id', 'family', 'method_family',
            'intervention_tier', 'tier', 'verdict', 'status', 'outcome',
            'detail', 'notes', 'description', 'summary', 'timestamp',
            'move', 'model', 'commit', 'guard', 'comparator', 'baseline',
        ))
        for idx, line in enumerate(lines[1:], start=1):
            if not line.strip():
                continue
            cols = line.split('\t')
            row_map = {
                h0_norm[i]: (cols[i].strip() if i < len(cols) else '')
                for i in range(len(h0_norm))
            }
            raw_id = (
                row_map.get('run_id') or row_map.get('exp_id')
                or row_map.get('experiment') or row_map.get('id')
                or row_map.get('name') or row_map.get('trial_id')
                or ('row_%d' % idx)
            )
            rec = {
                'exp_id': raw_id,
                'outcome': row_map.get('verdict') or row_map.get('status') or row_map.get('outcome') or '',
                'detail': row_map.get('notes') or row_map.get('description') or row_map.get('detail') or row_map.get('summary') or '',
                '_source': source_label,
            }
            if row_map.get('run_id'):
                rec['run_id'] = row_map['run_id']
            for key in ('exp_id', 'project_uid', 'run_uid', 'attempt_uid', 'observation_uid', 'attempt_id',
                        'arm_id', 'checkpoint', 'metric_name', 'direction', 'baseline_exp_id',
                        'baseline_run_uid', 'baseline_run_id', 'baseline_observation_uid',
                        'dataset', 'eval_version', 'metric_unit'):
                if row_map.get(key):
                    rec[key] = row_map[key]
            for key in ('metric', 'value', 'seed', 'eval_seed', 'revision', 'eval_size', 'baseline_metric'):
                if _to_float(row_map.get(key)) is not None:
                    rec[key] = _to_float(row_map[key])
            if row_map.get('split'):
                rec['split'] = row_map['split']
            if row_map.get('eval_contract'):
                rec['eval_contract'] = row_map['eval_contract']
            if row_map.get('verdict'):
                rec['verdict'] = row_map['verdict']
            if row_map.get('status'):
                rec['status'] = row_map['status']
            if row_map.get('timestamp'):
                rec['timestamp'] = row_map['timestamp']
            if row_map.get('move'):
                rec['move'] = row_map['move']
            if row_map.get('model'):
                rec['model'] = row_map['model']
            if row_map.get('comparator') or row_map.get('baseline'):
                rec['comparator'] = row_map.get('comparator') or row_map.get('baseline')
            fam_val = row_map.get('family_id') or row_map.get('family') or row_map.get('method_family')
            if fam_val:
                rec['family_id'] = fam_val
            tier_val = (row_map.get('intervention_tier') or row_map.get('tier') or '').upper()
            if tier_val in VALID_TIERS:
                rec['intervention_tier'] = tier_val
            elif rec['detail']:
                tm = re.search(r'\[(T[0-3])\]', rec['detail'], re.I)
                if tm:
                    rec['intervention_tier'] = tm.group(1).upper()
            if not rec.get('family_id') and rec['detail']:
                fm = re.search(r'\[family=([^\]]+)\]', rec['detail'], re.I)
                if fm and fm.group(1).strip():
                    rec['family_id'] = fm.group(1).strip()

            metrics_map = {}
            cfg_map = {}
            for i, col_name in enumerate(headers):
                hl = h0_norm[i]
                if hl in reserved or hl in rec or i >= len(cols):
                    continue
                v_str = cols[i].strip()
                if not v_str:
                    continue
                val = _to_float(v_str)
                if val is not None:
                    if hl in _TSV_AUX_NUMERIC_COLS:
                        cfg_map[col_name] = int(val) if val.is_integer() else val
                    else:
                        metrics_map[col_name] = val
            if metrics_map:
                rec['metrics'] = metrics_map
                for pk in _PRIORITY_METRIC_KEYS:
                    if 'metric_name' in rec:
                        break
                    if pk in metrics_map:
                        rec['metric_name'] = pk
                        break
                    for mk in metrics_map:
                        if mk.lower() == pk:
                            rec['metric_name'] = mk
                            break
                    if 'metric_name' in rec:
                        break
            if cfg_map:
                rec['config'] = cfg_map
            rows.append(rec)
        return rows

    for idx, line in enumerate(lines):
        if not line.strip():
            continue
        cols = line.split('\t')
        if idx == 0 and cols[0].strip().lower() == 'iteration':
            continue
        if len(cols) < 7:
            continue
        metric = _to_float(cols[3]) if len(cols) > 3 else None
        status = cols[6].strip() if len(cols) > 6 else ''
        move = cols[7].strip() if len(cols) > 7 else ''
        desc = cols[8].strip() if len(cols) > 8 else ''
        rec = {
            'exp_id': 'iter_' + cols[0].strip(),
            'timestamp': cols[1].strip() if len(cols) > 1 else '',
            'commit': cols[2].strip() if len(cols) > 2 else '',
            'metric': metric,
            'delta': _to_float(cols[4]) if len(cols) > 4 else None,
            'guard': cols[5].strip() if len(cols) > 5 else '',
            'outcome': status,
            'move': move,
            'detail': desc,
            '_source': source_label,
        }
        if len(cols) > 9 and cols[9].strip().upper() in VALID_TIERS:
            rec['intervention_tier'] = cols[9].strip().upper()
        elif desc:
            tm = re.search(r'\[(T[0-3])\]', desc, re.I)
            if tm:
                rec['intervention_tier'] = tm.group(1).upper()
        if len(cols) > 10 and cols[10].strip():
            rec['family_id'] = cols[10].strip()
        elif desc:
            fm = re.search(r'\[family=([^\]]+)\]', desc, re.I)
            if fm and fm.group(1).strip():
                rec['family_id'] = fm.group(1).strip()
        rows.append(rec)
    return rows


def _parse_jsonl_records(jp, source_label='experiments.jsonl'):
    rows = []
    if not jp.is_file():
        return rows
    try:
        with jp.open('r', encoding='utf-8', errors='replace') as fh:
            for line in fh:
                s = line.strip()
                if not s or not s.startswith('{'):
                    continue
                try:
                    obj = json.loads(s)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    obj = dict(obj)
                    obj['_source'] = source_label
                    rows.append(obj)
    except OSError:
        pass
    return rows


def _parse_arbor_tree(tp, source_label='arbor_idea_tree'):
    rows = []
    data = load_json(tp, None)
    if not isinstance(data, dict):
        return rows
    nodes = data.get('nodes')
    if not isinstance(nodes, dict):
        return rows
    for nid in sorted(nodes.keys()):
        node = nodes.get(nid)
        if not isinstance(node, dict) or str(nid).upper() == 'ROOT':
            continue
        status = str(node.get('status') or '').lower()
        score = _to_float(node.get('score'))
        if status not in ('done', 'merged', 'pruned', 'needs_retry') and score is None:
            continue
        comp = node.get('comparison') if isinstance(node.get('comparison'), dict) else {}
        outcome = str(node.get('eval_status') or status or 'done')
        if status == 'pruned' and score is None:
            outcome = 'discard'
        rec = {
            'exp_id': 'arbor_' + str(nid),
            'family_id': str(node.get('family_id') or node.get('code_ref') or ('arbor_' + str(node.get('parent_id') or nid))),
            'metric': score,
            'split': node.get('score_split') or 'dev',
            'outcome': outcome,
            'detail': node.get('result') or node.get('insight') or node.get('hypothesis') or '',
            '_source': source_label,
        }
        if comp.get('comparator'):
            rec['comparator'] = comp.get('comparator')
        rows.append(rec)
    return rows


def _exp_identifier(record):
    for k in ('exp_id', 'experiment', 'arm', 'name', 'run_id'):
        v = record.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return str(record.get('cycle') or record.get('id') or 'unnamed')


def _is_lifecycle_pending(record):
    return _ev.pending(record)


def _merge_lifecycle_pair(older, newer):
    # Carry the dispatch metadata, never the last progress measurement. A
    # completion without a final value remains unscored, even if a partial
    # update had a score, significance flag, or favorable confidence interval.
    merged = {k: v for k, v in older.items() if k in (
        '_source', 'exp_id', 'run_id', 'job_id', 'name', 'experiment_id', 'prediction_id',
        'project_uid', 'run_uid', 'attempt_uid', 'observation_uid', 'attempt_id', 'arm_id', 'checkpoint',
        'baseline_observation_uid', 'baseline_run_uid', 'baseline_attempt_uid',
        'family_id', 'direction_id', 'activation_epoch', 'direction_epoch', 'branch',
        'prediction_group', 'shared_assumption', 'hypothesis_id', 'logical_run_id',
        'tier', 'intervention_tier', 'purpose', 'move', 'experiment_role', 'role',
        'seed', 'eval_seed', 'config', 'params', 'requested_config', 'planned_config',
        'split', 'eval_contract', 'metric_name', 'direction', 'higher_is_better',
        'comparator', 'baseline_exp_id', 'baseline_run_id', 'comparator_exp_id',
        'comparator_run_id', 'reference_exp_id', 'started_at', 'timestamp',
        'artifact_refs', 'result_file', 'done_file', 'retracted') or
        any(k in aliases for aliases in _ev.AXES)}
    for k, v in newer.items():
        if k == 'config' and isinstance(older.get('config'), dict) and isinstance(v, dict):
            comb = dict(older['config'])
            comb.update(v)
            merged['config'] = comb
        elif v is not None:
            merged[k] = v
    return merged


def _aliases(rec):
    aliases = _ev.run_ids(rec)
    name = _exp_identifier(rec)
    if name != 'unnamed':
        aliases.add(name)
    return aliases


def _same_execution(a, b):
    """A matching display name is insufficient when producer or scope IDs disagree."""
    for key in ('project_uid', 'run_uid', 'attempt_uid', 'observation_uid', 'run_id',
                'job_id', 'attempt_id', 'arm_id', 'checkpoint', 'checkpoint_id'):
        if a.get(key) and b.get(key) and a[key] != b[key]:
            return False
    return _ev.compatible(a, b)


def _apply_retractions(rows, corrections):
    # Index *all* sources before resolving a correction. An alias must not change
    # meaning when a second log is loaded, nor retract a different run on replay.
    by_alias = {}
    for i, row in enumerate(rows):
        for alias in _aliases(row):
            by_alias.setdefault(alias, []).append(i)
    for rec in corrections:
        targets = []
        for key in ('retracts', 'retracted_exp_id', 'retracted_exp_ids', 'invalidates'):
            value = rec.get(key)
            for alias in value if isinstance(value, (tuple, list)) else [value]:
                if isinstance(alias, str) and alias.strip():
                    targets.append(alias.strip())
        explicit = bool(targets)
        if not targets:
            targets = [str(_ev.field(rec, 'observation_uid', 'attempt_uid', 'run_uid',
                                     'run_id', 'job_id') or _exp_identifier(rec))]
        unresolved = []
        for alias in targets:
            scope = ({k: v for k, v in rec.items() if k not in ('run_id', 'job_id', 'run_uid',
                      'attempt_uid', 'attempt_id', 'observation_uid')} if explicit else rec)
            matches = [i for i in by_alias.get(alias, ()) if _same_execution(scope, rows[i])]
            # A run-level correction may invalidate its own metrics, never
            # unrelated attempts/arms that happen to share a legacy label.
            whole_run = any(all(rows[i].get(k) == alias for i in matches)
                            for k in ('run_uid', 'attempt_uid'))
            if not matches and not explicit:
                rows.append(dict(rec, retracted=True))
                continue
            if not matches or (len(matches) != 1 and not whole_run):
                unresolved.append(alias)
                continue
            for i in matches:
                if ((_ev.finite(rec.get('revision')) or 0) < (_ev.finite(rows[i].get('revision')) or 0)
                        and rec.get('revision') is not None):
                    continue
                updated = dict(rows[i], retracted=True)
                for key in ('retraction_reason', 'retracted_by', 'retracted_utc', 'verdict', 'detail'):
                    if rec.get(key):
                        target = 'retraction_detail' if key == 'detail' and updated.get(key) else key
                        updated[target] = rec[key]
                rows[i] = updated
        if unresolved:
            rows.append(dict(rec, _unresolved_retraction=unresolved, retracted=True))
    return rows


def _ledger_source(row):
    # A dispatch in the legacy ledger may finish in an immutable batch. Keep
    # the real path for citations, but treat them as one source for matching.
    src = row.get('_source', '')
    return 'experiments.jsonl' if str(src).startswith('logs/batches/') else src


def _collapse_mirrors(rows):
    """Collapse explicit mirrors only, preserving divergent measurements."""
    jsonl = {}
    for r in rows:
        if _ledger_source(r) == 'experiments.jsonl':
            for alias in _aliases(r):
                jsonl.setdefault(alias, []).append(r)
    final = []
    for r in rows:
        if r.get('_source') == 'results.tsv':
            desc = str(r.get('detail') or r.get('description') or '')
            labels = _aliases(r)
            labels.update(token for token in re.findall(r'[A-Za-z0-9_.|-]{12,}', desc) if token in jsonl)
            value = _extract_metric(r)
            candidates = {id(other): other for label in labels for other in jsonl.get(label, ())
                          if _same_execution(r, other)}
            if len(candidates) == 1 and value is not None:
                other = next(iter(candidates.values()))
                metric = _extract_metric(other)
                if metric is not None and abs(value - metric) <= 1e-5:
                    continue
        final.append(r)
    return final


def _consolidate_records(records):
    """Resolve lifecycle rows without confusing a display name with a run."""
    out, corrections, pending = [], [], {}
    seen = set()
    revisions = {}
    for rec in records:
        if _is_retracted(rec):
            corrections.append(rec)
            continue
        aliases = _aliases(rec)
        src = _ledger_source(rec)
        if _is_lifecycle_pending(rec):
            for alias in aliases:
                pending.setdefault((src, alias), []).append(len(out))
            out.append(rec)
            continue
        if pending and not _is_diagnostic_or_smoke(rec):
            matches = {i for alias in aliases for i in pending.get((src, alias), ())
                       if out[i] is not None and _same_execution(out[i], rec)}
            if len(matches) == 1:
                idx = matches.pop()
                rec = _merge_lifecycle_pair(out[idx], rec)
                out[idx] = None
        # A versioned observation is immutable unless explicitly revised. Never
        # infer replacement by file position or by exp_id alone.
        identity = rec.get('observation_uid')
        if identity:
            rid = (str(rec.get('project_uid') or ''), str(identity))
            rev = _ev.finite(rec.get('revision', 0))
            if rev is not None:
                prior = revisions.get(rid)
                if prior and prior[0] > rev:
                    continue
                if prior and prior[0] < rev:
                    for idx in prior[1]:
                        out[idx] = None
                    prior = None
                if not prior:
                    revisions[rid] = (rev, [])
        if identity or rec.get('attempt_uid') or rec.get('run_uid'):
            fingerprint = _ev.digest({k: v for k, v in rec.items()
                                      if k not in ('_source', 'recorded_utc', 'timestamp', 'note', 'notes')})
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
        if identity and rev is not None:
            revisions[rid][1].append(len(out))
        out.append(rec)
    rows = _collapse_mirrors([row for row in out if row is not None])
    rows = _apply_retractions(rows, corrections) if corrections else rows
    index = _ev.index_records(rows)
    # A completed replacement may name its predecessor without a separate
    # retraction row. Resolve only a unique ID in the same evaluation scope.
    for replacement in rows:
        targets = replacement.get('supersedes')
        if not targets or not is_completed(replacement):
            continue
        for target in targets if isinstance(targets, list) else [targets]:
            if not isinstance(target, str) or target in _aliases(replacement):
                continue
            matches = [r for r in index.get(target.strip().lower(), ())
                       if r is not replacement and target.strip() in _aliases(r)
                       and _ev.compatible(r, replacement)]
            if len(matches) == 1:
                matches[0].update(superseded=True, retracted=True, retracted_by=_exp_identifier(replacement))
    for i, row in enumerate(rows):
        label = _exp_identifier(row)
        if len(index.get(label.lower(), ())) > 1:
            suffix = next((str(row[k]) for k in ('observation_uid', 'attempt_uid', 'run_uid',
                           'run_id', 'job_id') if row.get(k) and
                           len(index.get(str(row[k]).lower(), ())) == 1), None) or _ev.row_key(row)
            rows[i] = dict(row, _display_id=label + '@' + suffix)
    index = _ev.index_records(rows)
    for i, row in enumerate(rows):
        ref = _ev.reference_id(row)
        if ref:
            baseline, reason = _ev.resolve_record(index, ref, row)
            if not reason and not _ev.reference_matches(row, baseline):
                reason = 'invalid_reference'
            if reason:
                rows[i] = dict(row, _reference_error=reason)
                if reason == 'ambiguous_reference':
                    rows[i]['_ambiguous_reference'] = ref
    return rows


def _discover_arbor_trees(root):
    """Discover Arbor idea_tree.json files under native .arbor/, arbor*/, and runs/*/."""
    root = Path(root)
    candidates = []
    for base in [root] + ([p for p in sorted((root / 'runs').iterdir()) if p.is_dir()] if (root / 'runs').is_dir() else []):
        for fixed in ('.arbor', '.coordinator'):
            d = base / fixed
            if d.is_dir():
                candidates.append(d)
        for p in sorted(base.glob('arbor*')):
            if p.is_dir():
                candidates.append(p)
    prune = {'__pycache__', '.git', 'node_modules', 'data', 'datasets', 'checkpoints', 'models', 'images', 'worktrees', 'logs'}
    found = []
    seen_dirs = set()
    for cand in candidates:
        cand_key = str(cand.resolve()) if cand.exists() else str(cand)
        if cand_key in seen_dirs:
            continue
        seen_dirs.add(cand_key)
        for dirpath, dirnames, filenames in os.walk(str(cand)):
            dirnames[:] = sorted(d for d in dirnames if d not in prune)
            if 'idea_tree.json' in filenames:
                p = Path(dirpath) / 'idea_tree.json'
                # Avoid double-counting session-level export copy when .coordinator/idea_tree.json exists
                if p.parent.name != '.coordinator' and (p.parent / '.coordinator' / 'idea_tree.json').is_file():
                    continue
                found.append(p)
    return sorted(found)


def _extract_model_sizes_b(text):
    """Extract parameter sizes in billions while ignoring git/hex digests like f5d60fb."""
    s = str(text or '')
    if not s:
        return []
    sizes = []
    for m in _DECIMAL_MODEL_B_RE.finditer(s):
        try:
            v = float(m.group(1))
            if 0.1 <= v <= 200.0:
                sizes.append(v)
        except ValueError:
            pass
    for m in _SHORTHAND_SUB1B_RE.finditer(s):
        try:
            v = round(0.1 * int(m.group(1)), 2)
            if 0.1 <= v < 1.0:
                sizes.append(v)
        except ValueError:
            pass
    if _MODEL_FAMILY_RE.search(s):
        for m in _INT_MODEL_B_RE.finditer(s):
            try:
                v = float(int(m.group(1)))
                sizes.append(v)
            except ValueError:
                pass
    return sorted(set(sizes))


def _record_model_sizes_b(record):
    cfg = record.get('config') if isinstance(record.get('config'), dict) else (
        record.get('params') if isinstance(record.get('params'), dict) else {}
    )
    res_d = record.get('result') if isinstance(record.get('result'), dict) else {}
    fields = [
        record.get('exp_id'),
        record.get('name'),
        record.get('run_id'),
        record.get('model'),
        res_d.get('model'),
    ]
    for k in ('model', 'student_model', 'teacher_model', 'backbone', 'base_model'):
        if k in cfg:
            fields.append(cfg.get(k))
    sizes = []
    for raw in fields:
        if raw is not None and str(raw).strip():
            sizes.extend(_extract_model_sizes_b(str(raw)))
    return sorted(set(sizes))


def _charter_model_inventory(root=Path('.')):
    """Scan CHARTER.md and research-state.yaml for locally declared model sizes and GPU VRAM budget."""
    root = Path(root)
    texts = []
    for rel in ('CHARTER.md', 'research-state.yaml'):
        p = root / rel
        if p.is_file():
            try:
                texts.append(p.read_text(encoding='utf-8', errors='replace'))
            except OSError:
                pass
    if not texts:
        return {'available_models_b': [], 'feasible_models_b': [], 'gpu_vram_gb': None, 'feasible_max_b': 14.0}
    combined = '\n'.join(texts)
    vram_gb = None
    for line in combined.splitlines():
        low = line.lower()
        if any(tok in low for tok in ('gpu', 'vram', 'rtx', 'a5000', 'a6000', '4090', '3090', 'a100', 'h100', 'v100', 'l40')):
            m = re.search(r'(\d+)\s*gb\b', low)
            if m:
                val = int(m.group(1))
                if 4 <= val <= 512:
                    vram_gb = val if vram_gb is None else max(vram_gb, val)
    if vram_gb is None or vram_gb <= 28:
        feasible_max_b = 14.0
    elif vram_gb <= 52:
        feasible_max_b = 34.0
    else:
        feasible_max_b = 72.0

    avail = set()
    for line in combined.splitlines():
        low = line.lower()
        if _MODEL_FAMILY_RE.search(line) or any(tok in low for tok in ('/models', '/llm', 'hf', 'local model', 'checkpoint')):
            for b in _extract_model_sizes_b(line):
                avail.add(b)
    available = sorted(avail)
    feasible = [b for b in available if b <= feasible_max_b]
    return {
        'available_models_b': available,
        'feasible_models_b': feasible,
        'gpu_vram_gb': vram_gb,
        'feasible_max_b': feasible_max_b,
    }


def _leading_int(val):
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
        return int(val)
    if isinstance(val, str):
        m = re.match(r'^\s*(\d+)\b', val)
        if m:
            try:
                return int(m.group(1))
            except ValueError:
                return None
    return None


def _safe_read_small_json_inside(root, rel_or_abs, max_bytes=65536):
    if not isinstance(rel_or_abs, str) or not rel_or_abs.strip().lower().endswith('.json'):
        return None
    try:
        root_res = Path(root).resolve()
        cand = Path(rel_or_abs)
        if not cand.is_absolute():
            cand = root_res / cand
        cand_res = cand.resolve()
        if (root_res / '.lemvo-delivery' in cand_res.parents or
                root_res / 'logs/batches' in cand_res.parents):
            return None
        # Python 3.6 compatible containment check (no Path.is_relative_to)
        cand_str = os.path.normcase(str(cand_res))
        root_str = os.path.normcase(str(root_res))
        if cand_str != root_str and not cand_str.startswith(root_str + os.sep):
            return None
        st = cand_res.stat()
        if not cand_res.is_file() or st.st_size > max_bytes:
            return None
        obj = json.loads(cand_res.read_text(encoding='utf-8', errors='replace'))
        return obj if isinstance(obj, dict) and legacy_observation(obj) else None
    except (OSError, ValueError, UnicodeError):
        return None


def load_job_history(root=Path('.')):
    """Read deduplicated succeeded terminal jobs from .lemvo-jobs-history.jsonl."""
    root = Path(root)
    jp = root / JOBS_HISTORY_FILE
    if not jp.is_file():
        return []
    events = _lc.load_sibling(__file__, 'job-events.py')
    ordered, seen = [], set()
    # Apply corrections before filtering success. A superseding failure must
    # retire the old success even if their display names differ.
    for obj in events.current_history(_parse_jsonl_records(jp, 'job-history')):
        if (str(obj.get('event') or '').strip().lower() != 'terminal'
                or str(obj.get('status') or '').strip().lower() != 'succeeded'
                or not (obj.get('name') or _ev.run_ids(obj))):
            continue
        key = events.terminal_identity(obj)
        if key not in seen:
            seen.add(key)
            obj.pop('_source', None)
            ordered.append(obj)
    return ordered


def _artifact_delivery(root, job):
    """Check existence only. Unclear paths and inaccessible files are unknown."""
    paths = job.get('result_files') or []
    if not isinstance(paths, list):
        return None
    if job.get('result_file'):
        paths = paths + [job['result_file']]
    if not paths:
        return None
    try:
        root = root.resolve(strict=True)
        for value in paths:
            if not isinstance(value, str) or not value.strip():
                return None
            path = root / value
            relative = path.relative_to(root)
            if '..' in relative.parts or not relative.parts:
                return None
            current = root
            for part in relative.parts:
                current = current / part
                info = current.lstat()
                if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                    return None  # Includes Windows reparse points.
            if not stat.S_ISREG(info.st_mode):
                return None
    except FileNotFoundError:
        return False
    except (ValueError, RuntimeError, OSError):
        return None
    return True


def _job_accounting(root, jobs, records, measured):
    """Reconcile successful attempts, never job and experiment cardinalities.

    Only explicit delivery requirements can establish a gap. A legacy row
    without its producer's attempt ID can neither clear nor condemn a retry.
    """
    by_key = {}
    keys = ('attempt_uid', 'run_uid', 'run_id', 'job_id')
    for i, job in enumerate(jobs):
        for key in keys:
            if job.get(key):
                by_key.setdefault((key, str(job[key])), set()).add(i)
    linked, uncertain = set(), set()
    if by_key:
        for rec in records:
            ref = {k: str(_ev.field(rec, k) or '') for k in keys + ('project_uid', 'arm_id', 'attempt_id')}
            candidates = set()
            for key in keys:
                candidates.update(by_key.get((key, ref[key]), ()))
            if not any(ref[k] for k in keys):
                for key in ('run_id', 'job_id'):
                    candidates.update(by_key.get((key, _exp_identifier(rec)), ()))
            candidates = {i for i in candidates if not any(
                v and jobs[i].get(k) and v != str(jobs[i][k]) for k, v in ref.items())}
            if len(candidates) != 1:
                uncertain.update(candidates)
                continue
            i = next(iter(candidates))
            job = jobs[i]
            producer = next((k for k in ('attempt_uid', 'attempt_id', 'run_uid') if job.get(k)), None)
            if (producer and not ref[producer]) or _is_retracted(rec) or _ev.invalid(rec):
                uncertain.add(i)
            elif id(rec) in measured:
                linked.add(i)

    missing, unknown = [], []
    for i, job in enumerate(jobs):
        expected = job.get('expected_delivery')
        if expected == 'process':
            continue
        if expected == 'artifacts':
            delivered = _artifact_delivery(root, job)
        elif i in linked:
            continue
        elif expected == 'measurements' and i not in uncertain and any(job.get(k) for k in keys):
            delivered = False
        else:
            delivered = None
        if delivered is not True:
            uid = next((job[k] for k in keys if job.get(k)), job.get('name'))
            (missing if delivered is False else unknown).append(str(uid)[:96])
    return {
        'job_history_runs': len(jobs),
        'unlogged_job_runs': len(missing) + len(unknown),  # Compatibility counter, not an instruction.
        'missing_job_runs': len(missing),
        'unconfirmed_job_runs': len(unknown),
        'missing_job_ids': missing[-5:],
        'unconfirmed_job_ids': unknown[-5:],
    }


def _job_to_telemetry_record(root, job):
    rid = str(job.get('run_id') or job.get('name') or job.get('run_uid') or 'job').strip()
    name = str(job.get('name') or rid).strip()
    cfg = {}
    metrics = {}
    extra = _safe_read_small_json_inside(root, job.get('result_file')) or _safe_read_small_json_inside(root, job.get('done_file'))
    copy_keys = (
        'model', 'student_model', 'teacher_model', 'backbone', 'base_model',
        'split', 'dataset', 'scenes', 'pairs', 'n_pairs', 'pair_count',
        'reviewed_targets', 'n', 'limit', 'steps', 'optimizer_steps', 'max_steps',
    )
    if extra:
        if isinstance(extra.get('config'), dict):
            cfg.update(extra['config'])
        for k in copy_keys:
            if k in extra and extra.get(k) is not None and k not in cfg:
                cfg[k] = extra[k]
        if isinstance(extra.get('candidate_metadata'), dict):
            for k in ('model', 'split', 'selected', 'n_annotation'):
                if k in extra['candidate_metadata'] and k not in cfg:
                    cfg[k] = extra['candidate_metadata'][k]
        if isinstance(extra.get('conditions'), str):
            metrics['conditions'] = extra['conditions']
    for k in copy_keys:
        if k in job and job.get(k) is not None and k not in cfg:
            cfg[k] = job[k]
    return {
        'exp_id': rid,
        'name': name,
        'run_id': rid,
        'family_id': re.sub(r'[-_](?:v\d+|20\d{6}|seed\d+).*$', '', rid).strip('_-') or rid,
        'config': cfg,
        'metrics': metrics,
        'status': 'succeeded',
        '_source': 'job-history',
    }


def committed_observations(root):
    """Use only the verified bytes. Never reopen a manifest path for parsing."""
    if not (Path(root) / 'logs/batches').is_dir():
        return []
    return _delivery.committed_rows(root)


def legacy_observation(row):
    """Old batch_uid fields are allowed. A managed delivery requires verified bytes."""
    return 'delivery_uid' not in row and not _delivery.candidate_only(row)


def load_experiments(root=Path('.')):
    root = Path(root)
    records = []
    seen_paths = set()
    base = root.resolve()

    def _add_jsonl(p, label):
        rp = p.resolve() if p.exists() else p
        if (str(rp) in seen_paths or base / '.lemvo-delivery' in rp.parents
                or base / 'logs/batches' in rp.parents):
            return
        seen_paths.add(str(rp))
        records.extend(r for r in _parse_jsonl_records(p, label) if legacy_observation(r))

    def _add_tsv(p, label):
        rp = str(p.resolve()) if p.exists() else str(p)
        if rp in seen_paths:
            return
        seen_paths.add(rp)
        records.extend(_parse_tsv_records(p, label))

    _add_jsonl(root / EXPERIMENTS_LOG, 'experiments.jsonl')
    records.extend(committed_observations(root))
    _add_tsv(root / RESULTS_TSV, 'results.tsv')

    for p in sorted(root.glob('runs/*/logs/experiments.jsonl')):
        _add_jsonl(p, 'sub:' + str(p.relative_to(root)))
    for p in sorted(root.glob('runs/*/results.tsv')):
        _add_tsv(p, 'sub:' + str(p.relative_to(root)))
    for p in _discover_arbor_trees(root):
        rp = str(p.resolve())
        if rp not in seen_paths:
            seen_paths.add(rp)
            records.extend(_parse_arbor_tree(p, 'arbor:' + str(p.relative_to(root))))

    return _consolidate_records(records)


# Compatibility names for callers of the previous strategy API.
# Reading measurements is shared by reporting, comparisons, and attribution.
_is_control_metric_key = _ev._is_control_metric_key
_flatten_numeric_entries = _ev._flatten_numeric_entries
_extract_derived_ratio_metrics = _ev._extract_derived_ratio_metrics
_extract_from_mapping = _ev._extract_from_mapping
_extract_observations = _ev.extract_observations


def _extract_metric(record, declared_metrics=()):
    val, _, _ = _extract_observations(record, declared_metrics=declared_metrics)
    return val


def is_completed(record):
    if _ev.pending(record) or _ev.invalid(record):
        return False
    status_text = ' '.join(
        str(record.get(k) or '') for k in ('status', 'outcome', 'verdict')
    ).strip().lower()
    metric = _extract_metric(record)
    for tag in _NON_COMPLETED_STATES:
        if (
            status_text == tag
            or status_text.startswith(tag + ' ')
            or status_text.startswith(tag + ':')
            or (' ' + tag + ':') in status_text
            or ('status=' + tag) in status_text
        ):
            return False
    if 'dispatched' in status_text and metric is None:
        return False
    if 'failed' in status_text and metric is None:
        return False
    if 'trained_unevaluated' in status_text:
        return False
    if metric is None and (
        not status_text
        or 'pending' in status_text
        or 'running' in status_text
        or 'queued' in status_text
    ):
        return False
    if metric is None and 'discard' in status_text:
        return False
    return True


def _is_diagnostic_or_smoke(record):
    ident = _exp_identifier(record).lower()
    status = str(record.get('status') or '').strip().lower()
    purpose = str(record.get('purpose') or '').strip().lower()
    if status in ('health-verified', 'diagnostic', 'pipeline-smoke', 'erratum'):
        return True
    if ident in ('smoke', 'ga-loss-normalization-bug') or ident.endswith(('-smoke', '_smoke', '-erratum', '_erratum')):
        return True
    if ('smoke' in ident or 'diagnostic' in ident or 'erratum' in ident) and _extract_metric(record) is None:
        return True
    if purpose and ('validation' in purpose or 'root-cause' in purpose or 'correct ' in purpose) and _extract_metric(record) is None:
        return True
    sp_low = str(record.get('split') or '').strip().lower()
    if (re.search(r'(?:^|[-_])guard(?:$|[-_])', ident) or 'one-image' in sp_low) and _extract_metric(record) is None:
        return True
    return False


_ENGINEERING_SMOKE_VERDICTS = frozenset((
    'functional_smoke', 'functional_off_match', 'pipeline_smoke',
    'functional_only', 'engineering_check', 'no_trigger_check',
    'functional_match', 'functional_control_match',
))
_PENDING_EVAL_STATES = frozenset((
    'training_completed', 'trained', 'checkpoint_saved',
    'awaiting_eval', 'harvest_pending', 'eval_pending',
))
_CHARTER_PASS_RE = re.compile(r'\b(?:FINAL_TEST_PASS|CHARTER_PASS|CHARTER_TARGET_MET)\b')
_QUALITY_FAIL_RE = re.compile(r'\b(?:EXPLORATORY_QUALITY_FAILURE|EXPLORATORY_SELECTOR_FAIL|EXPLORATORY_NO_ACTION_QUALITY_FAILURE)\b')
_PREDICTION_STOPWORDS = frozenset((
    'exp', 'run', 'runs', 'trial', 'trials', 'test', 'dev', 'dev500', 'val', 'train',
    'smoke', 'smoke1', 'smoke5', 'selected39', 'selected', 'disjoint', 'disjoint5',
    'full', 'main', 'base', 'baseline', 'control', 'ctrl', 'cand', 'candidate',
    'probe', 'diag', 'diagnostic', 'eval', 'check', 'audit', 'sweep', 'tune',
    'step', 'steps', 'lr', 'alpha', 'beta', 'gamma', 'delta', 'lambda', 'floor',
    'thresh', 'threshold', 'weight', 'weights', 'param', 'params', 'config',
    't0', 't1', 't2', 't3', 'seed', 'seed42', 'seed123', 'seed789', 'seed1011',
    'vts', 'tkd', 'llava', 'qwen', 'qwen2', 'qwen35', 'pope', 'rhbench',
    'mhaldetect', 'clevrer', 'milebench', 'chair', 'star6k', 'opd', 'fp16',
    'random', 'popular', 'adversarial', 'same', 'gpu', 'paired', 'exploratory',
))


_PENDING_EVAL_ATTR_STATES = frozenset((
    'pending', 'queued', 'running', 'not_started', 'awaiting', 'awaiting_eval', 'unstarted',
))
_DATA_PREP_FAM_RE = re.compile(
    r'(?:^|[-_])(scaled_data|data_prep|dataset|data_build|download|prepare)(?:$|[-_])',
    re.I,
)
_DATA_PREP_METRIC_KEYS = frozenset((
    'processed_scenes', 'selected_train_pairs', 'unique_scenes',
    'certified_pixel_preserving_padding', 'reserved_endpoint_dev_test_scene_overlap',
    'shards', 'n_scenes', 'train_pairs', 'pair_count', 'scenes', 'selected_pairs',
))


def _is_engineering_smoke(record):
    if _is_diagnostic_or_smoke(record):
        return True
    res_d = record.get('result') if isinstance(record.get('result'), dict) else {}
    sp = str(record.get('split') or res_d.get('split') or '').strip().lower()
    if sp in ('smoke', 'smoke1', 'smoke5', 'sanity', 'unit_test', 'functional_smoke'):
        return True
    ident = _exp_identifier(record).lower()
    if re.search(r'(?:^|[-_])(off_smoke|off_001|boundary_off|no_trigger|cache[-_]?parity|gate[-_]?parity|parity)(?:$|[-_])', ident):
        return True
    for k in ('status', 'outcome', 'verdict'):
        v = str(record.get(k) or '').strip().lower()
        if not v:
            continue
        tok = re.split(r'[\s:;(/]+', v)[0]
        if tok in _ENGINEERING_SMOKE_VERDICTS or v in _ENGINEERING_SMOKE_VERDICTS:
            return True
    return False


_SMOKE_CONTROL_ID_RE = re.compile(
    r'(?:^|[-_])(off|no[-_]?trigger|control|ctrl|baseline|collect(?:ion)?|trace|dump|parity|identical|noop)(?:$|[-_])',
    re.I,
)
_SMOKE_CONTROL_VERDICT_RE = re.compile(
    r'(?:^|[^A-Za-z0-9])(?:FUNCTIONAL_(?:OFF|COLLECTION|IDENTICAL|CONTROL|ONLY|PARITY)|CONTROL_MATCH|MATCHED_QUALITY_CHECK|NO_TRIGGER)(?:$|[^A-Za-z0-9])',
    re.I,
)
_SMOKE_NEUTRAL_PHRASE_RE = re.compile(
    r'(?:NO|NON|WITHOUT|ZERO)[-_ ]+(?:FAIL(?:URE|S)?|REGRESS(?:ION|ED)?|DEGRAD(?:ED|ATION))',
    re.I,
)
_SMOKE_FAIL_VERDICT_RE = re.compile(
    r'(?:^|[^A-Za-z0-9])(?:FAIL(?:ED|URE|S)?|REJECT(?:ED)?|NEGATIVE|ABORT(?:ED)?|REGRESS(?:ION|ED)?|DEGRAD(?:ED|ATION)|CAPPED|COLLAPSE|NO[-_]?GO|HOLD[-_]?BACK|QUALITY[-_]?FAIL(?:URE)?|ZERO[-_]?SWITCH|ALL[-_]?FALLBACK)(?:$|[^A-Za-z0-9])',
    re.I,
)
_SMOKE_INFLIGHT_TOKENS = (
    'running', 'queued', 'dispatched', 'pending', 'active', 'in_progress',
    'crash', 'oom', 'timeout', 'eng_failure', 'metric-error', 'metric_error',
)


def _is_candidate_smoke_failure(rec, exp_id, tier):
    """Return True when an engineering smoke row is a non-control candidate smoke failure."""
    if tier == 'T0':
        return False
    if _SMOKE_CONTROL_ID_RE.search(str(exp_id or '').lower()):
        return False
    out_verdict = ' '.join(str(rec.get(k) or '') for k in ('outcome', 'verdict', 'status')).strip()
    if _SMOKE_CONTROL_VERDICT_RE.search(out_verdict):
        return False
    detail_blob = ' '.join(
        str(rec.get(k) or '') for k in ('outcome', 'verdict', 'status', 'detail', 'summary')
    ).strip()
    if _QUALITY_FAIL_RE.search(detail_blob.upper()):
        return True
    cleaned_verdict = _SMOKE_NEUTRAL_PHRASE_RE.sub('', out_verdict)
    return bool(_SMOKE_FAIL_VERDICT_RE.search(cleaned_verdict))


def _is_pending_eval_milestone(record):
    if _extract_metric(record) is not None:
        return False
    res_d = record.get('result') if isinstance(record.get('result'), dict) else {}
    for evp in (record.get('evaluation_pending'), res_d.get('evaluation_pending')):
        if evp is True:
            return True
        if isinstance(evp, str) and evp.strip() and evp.strip().lower() not in ('false', 'no', '0', 'none', 'null'):
            return True
    for raw_ev in (record.get('evaluation_status'), res_d.get('evaluation_status')):
        es = str(raw_ev or '').strip().lower()
        if es in _PENDING_EVAL_ATTR_STATES:
            return True
    if str(record.get('training_status') or res_d.get('training_status') or '').strip().lower() == 'completed':
        return True
    for raw in (record.get('status'), record.get('outcome'), record.get('verdict'), res_d.get('status')):
        s = str(raw or '').strip().lower()
        if s in _PENDING_EVAL_STATES:
            return True
    return False


def _is_data_prep_milestone(record, fam):
    if _DATA_PREP_FAM_RE.search(str(fam or '').strip()):
        return True
    met = record.get('metrics')
    if isinstance(met, dict) and met:
        keys = set(str(k).strip().lower() for k in met.keys())
        if keys and keys.issubset(_DATA_PREP_METRIC_KEYS):
            return True
    return False


def _is_historical_unscored_job_row(record, fam):
    if str(record.get('_source') or '') == 'job-history':
        return True
    return str(fam or '').strip().lower() == 'historical_job_harvest'


def _extract_charter_and_cost(record):
    res_d = record.get('result') if isinstance(record.get('result'), dict) else {}
    met_d = record.get('metrics') if isinstance(record.get('metrics'), dict) else {}
    cfg = record.get('config') if isinstance(record.get('config'), dict) else (
        record.get('params') if isinstance(record.get('params'), dict) else {}
    )
    txt = ' '.join(
        str(x) for x in (
            record.get('verdict'), record.get('outcome'), record.get('detail'),
            record.get('summary'), record.get('notes'), record.get('description'),
            res_d.get('verdict'), met_d.get('conditions'),
        ) if x
    )
    verdict_txt = ' '.join(
        str(x) for x in (record.get('verdict'), record.get('outcome'), res_d.get('verdict')) if x
    )
    explicit_pass_false = (
        record.get('charter_target_met') is False
        or record.get('target_met') is False
        or res_d.get('charter_target_met') is False
        or res_d.get('target_met') is False
    )
    matched_pass_token = False
    if verdict_txt:
        up_verdict = verdict_txt.upper()
        for m_cp in _CHARTER_PASS_RE.finditer(up_verdict):
            prefix = verdict_txt[max(0, m_cp.start() - 48):m_cp.start()]
            if not _FUTURE_GOAL_PREFIX_RE.search(prefix):
                matched_pass_token = True
                break
    charter_pass = (not explicit_pass_false) and bool(
        record.get('charter_target_met') is True
        or record.get('target_met') is True
        or res_d.get('charter_target_met') is True
        or res_d.get('target_met') is True
        or matched_pass_token
    )
    if _has_null_verdict(record):
        charter_pass = False

    extra_fwds = None
    for src in (record, met_d, res_d, cfg):
        for fk in ('extra_forwards', 'auxiliary_forwards', 'blind_forwards', 'extra_blind_forwards', 'extra_forward_passes'):
            val = _to_float(src.get(fk))
            if val is not None and val > 0:
                extra_fwds = int(val)
                break
        if extra_fwds is not None:
            break
    if extra_fwds is None:
        mf = re.search(r'([+-]?\d[\d,]*)\s*(?:extra|additional|blind|auxiliary)\s*forwards?', txt, re.I)
        if not mf:
            mf = re.search(r'(?:extra|blind|auxiliary)[_\s]*forwards?\s*[:=]\s*(\d[\d,]*)', txt, re.I)
        if mf:
            try:
                extra_fwds = int(mf.group(1).replace(',', ''))
            except ValueError:
                extra_fwds = None

    eff_pct = None
    eff_desc = None
    rec_ret = record.get('retracted') is True or (isinstance(record.get('retracted'), str) and record.get('retracted').strip().lower() in ('true', '1', 'yes'))
    rec_st_low = str(record.get('status') or '').strip().lower()
    skip_eff = bool(
        rec_ret
        or rec_st_low in _LIFECYCLE_PENDING_STATES
        or rec_st_low in _NON_COMPLETED_STATES
        or rec_st_low in ('retracted', 'invalidated', 'superseded', 'planned', 'unstarted', 'draft')
    )
    unmeasured_eff_re = re.compile(
        r'\b(?:no\s+(?:timing|latency|speed(?:up)?)\s+(?:run|measurement|eval|test)|'
        r'not\s+yet\s+(?:timed|measured|benchmarked)|unmeasured|pending\s+timing|no\s+efficiency\s+gain)\b|'
        r'尚未测速|未测速|待测速',
        re.I,
    )
    planned_eff_re = re.compile(
        r'\b(?:next\s+target|target(?:ed|ing)?|goal|plan(?:ned|ning)?|'
        r'projected|proposed|aim(?:s|ing)?|forecast|anticipated|predicted|hypothetical|expected\s+to)\b|'
        r'\b(?:did|does|do|was|were|is|has|have)\s+not\s+(?:observe|measure|see|reduce|change|fall|cut|speed)|'
        r'\b(?:not\s+observed|no\s+(?:fall|change|decrease|reduction|speedup|improvement)|expected\s+latency)\b|'
        r'\b(?:would|could|should|might|may)\s+(?:reduce|cut|save|speed|improve|lower|halve|decrease|yield|achieve|drop|bring)\b|'
        r'目标|计划|预计',
        re.I,
    )
    unit_to_sec = {
        'us': 1e-6, 'usec': 1e-6, u'\u03bcs': 1e-6, u'\u00b5s': 1e-6,
        'ms': 1e-3, 'msec': 1e-3,
        's': 1.0, 'sec': 1.0, 'secs': 1.0, 'second': 1.0, 'seconds': 1.0,
        'min': 60.0, 'mins': 60.0, 'minute': 60.0, 'minutes': 60.0,
    }
    structured_pairs = (
        ('global_mean_seconds', 'selective_mean_seconds', 's'),
        ('baseline_seconds', 'candidate_seconds', 's'),
        ('baseline_latency_s', 'latency_s', 's'),
        ('baseline_p99_ms', 'p99_ms', 'ms'),
        ('baseline_latency_ms', 'latency_ms', 'ms'),
        ('baseline_latency', 'latency', ''),
    )
    structured_latency_observed = False
    if not skip_eff:
        for src in (met_d, res_d, record):
            if not isinstance(src, dict):
                continue
            for b_key, c_key, unit_sfx in structured_pairs:
                b_v = _to_float(src.get(b_key))
                c_v = _to_float(src.get(c_key))
                if b_v is not None and c_v is not None and b_v > 0 and c_v > 0:
                    structured_latency_observed = True
                if b_v and c_v and b_v > c_v > 0:
                    pct = (b_v - c_v) / b_v * 100.0
                    if pct >= 15.0:
                        eff_pct = round(pct, 1)
                        eff_desc = 'latency %.3g%s->%.3g%s (-%.1f%%)' % (b_v, unit_sfx, c_v, unit_sfx, eff_pct)
                        break
            if eff_pct is not None:
                break
            if not structured_latency_observed and not unmeasured_eff_re.search(txt):
                red = _to_float(src.get('latency_reduction_pct') or src.get('cost_reduction_pct'))
                if red is not None and red >= 15.0:
                    eff_pct = round(red, 1)
                    eff_desc = 'cost/latency -%.1f%%' % eff_pct
                    break
    if not skip_eff and eff_pct is None and not structured_latency_observed and txt:
        u_pat = '(us|usec|ms|msec|seconds?|secs?|sec|mins?|minutes?|s|\u03bcs|\u00b5s)'
        for sent in re.split(r'(?<!\d)\.(?!\d)|[;\n!?]+', txt):
            sc = sent.strip()
            if not sc or planned_eff_re.search(sc) or unmeasured_eff_re.search(sc):
                continue
            mt1 = re.search(r'global\s+(\d+(?:\.\d+)?)\s*' + u_pat + r'\b.*?\bselective\s+(\d+(?:\.\d+)?)\s*' + u_pat + r'\b', sc, re.I)
            mt2 = re.search(r'selective\s+(\d+(?:\.\d+)?)\s*' + u_pat + r'\b.*?\bglobal\s+(\d+(?:\.\d+)?)\s*' + u_pat + r'\b', sc, re.I)
            timing = re.search(r'\b(?:latency|p99|runtime|inference time|wall time|elapsed|time per|seconds per)\b|耗时|时延|延迟', sc, re.I)
            mt3 = timing and re.search(r'(\d+(?:\.\d+)?)\s*' + u_pat + r'\s*(?:->|to|down\s+to)\s*(\d+(?:\.\d+)?)\s*' + u_pat + r'\b', sc, re.I)
            if mt1:
                g_num, g_u, s_num, s_u = float(mt1.group(1)), mt1.group(2), float(mt1.group(3)), mt1.group(4)
                g_sec = g_num * unit_to_sec.get(g_u.lower(), 1.0)
                s_sec = s_num * unit_to_sec.get(s_u.lower(), 1.0)
                if g_sec > 0 and s_sec < g_sec and (g_sec - s_sec) / g_sec >= 0.15:
                    eff_pct = round((g_sec - s_sec) / g_sec * 100.0, 1)
                    eff_desc = 'latency %.3g%s->%.3g%s (-%.1f%%)' % (g_num, g_u, s_num, s_u, eff_pct)
                    break
            elif mt2:
                s_num, s_u, g_num, g_u = float(mt2.group(1)), mt2.group(2), float(mt2.group(3)), mt2.group(4)
                g_sec = g_num * unit_to_sec.get(g_u.lower(), 1.0)
                s_sec = s_num * unit_to_sec.get(s_u.lower(), 1.0)
                if g_sec > 0 and s_sec < g_sec and (g_sec - s_sec) / g_sec >= 0.15:
                    eff_pct = round((g_sec - s_sec) / g_sec * 100.0, 1)
                    eff_desc = 'latency %.3g%s->%.3g%s (-%.1f%%)' % (g_num, g_u, s_num, s_u, eff_pct)
                    break
            elif mt3:
                b_num, b_u, c_num, c_u = float(mt3.group(1)), mt3.group(2), float(mt3.group(3)), mt3.group(4)
                b_sec = b_num * unit_to_sec.get(b_u.lower(), 1.0)
                c_sec = c_num * unit_to_sec.get(c_u.lower(), 1.0)
                if b_sec > 0 and c_sec < b_sec and (b_sec - c_sec) / b_sec >= 0.15:
                    eff_pct = round((b_sec - c_sec) / b_sec * 100.0, 1)
                    eff_desc = 'latency %.3g%s->%.3g%s (-%.1f%%)' % (b_num, b_u, c_num, c_u, eff_pct)
                    break
            else:
                mp = re.search(r'(?:latency|p99|runtime|time|cost)[^.\n]{0,30}-(\d+(?:\.\d+)?)%', sc, re.I)
                if mp and float(mp.group(1)) >= 15.0:
                    prefix_mp = sc[max(0, mp.start() - 48):mp.start()]
                    if not _FUTURE_GOAL_PREFIX_RE.search(prefix_mp):
                        eff_pct = round(float(mp.group(1)), 1)
                        eff_desc = 'latency/cost -%.1f%%' % eff_pct
                        break

    return {
        'charter_pass': charter_pass,
        'extra_forwards': extra_fwds,
        'efficiency_pct': eff_pct,
        'efficiency_desc': eff_desc,
    }


def _mechanism_tokens(text):
    toks = re.findall(r'[a-z]+', str(text or '').lower())
    out = []
    for tok in toks:
        if len(tok) <= 2 or tok in _PREDICTION_STOPWORDS:
            continue
        if re.match(r'^v\d+$', tok):
            continue
        if tok not in out:
            out.append(tok)
    return out


def load_hypothesis_ledger(root=Path('.')):
    data = load_json(Path(root) / HYPOTHESIS_LEDGER_FILE, None)
    return data if isinstance(data, dict) else {}


def load_pi_verdicts(root=Path('.')):
    p = Path(root) / PI_VERDICTS_FILE
    rows = []
    if not p.is_file():
        return rows
    try:
        for line in p.read_text(encoding='utf-8', errors='replace').splitlines():
            s = line.strip()
            if not s or not s.startswith('{'):
                continue
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    rows.append(obj)
            except ValueError:
                continue
    except OSError:
        pass
    return rows


def infer_prediction_group(record, fam='', explicit_ledger=None, existing_generic=None):
    """Map an experiment/diagnostic to a testable shared-prediction hypothesis cluster."""
    for k in ('prediction_id', 'shared_assumption_id', 'shared_prediction_id'):
        v = record.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip(), str(record.get('prediction_claim') or record.get('hypothesis') or v.strip())

    ident = _exp_identifier(record)
    fam_s = str(fam or '')
    if isinstance(explicit_ledger, dict):
        fam_map = explicit_ledger.get('family_to_prediction') or {}
        if fam_s in fam_map and isinstance(fam_map[fam_s], str):
            pid = fam_map[fam_s]
            return pid, str((explicit_ledger.get('predictions') or {}).get(pid, {}).get('claim') or pid)

    cfg = record.get('config') if isinstance(record.get('config'), dict) else {}
    txt = ' '.join(
        str(x) for x in (
            ident, fam_s, record.get('name'), record.get('hypothesis'),
            record.get('prediction_claim'), record.get('detail'),
            record.get('summary'), record.get('outcome'), record.get('verdict'),
            cfg.get('mechanism'), cfg.get('method'), cfg.get('kind'), cfg.get('mode'),
        ) if x
    ).lower()

    if re.search(r'\b(vcd|diffusion|gaussian[_\s-]*noise)\b', txt):
        return (
            'diffusion_noise_visual_contrast',
            'Multi-step image-noise diffusion contrast reduces decoding hallucination without hurting recall',
        )

    if re.search(r'(visual[_\s-]*drift|factor[_\s-]*controls|matched[_\s-]*timing)', txt) or (
        'selective' in txt and re.search(r'(drift|gate[_\s-]*only|short[_\s-]*prefix|short[_\s-]*context)', txt)
    ):
        return (
            'selective_visual_drift_contrast',
            'Selective drift-gated blind contrast retains quality gains with lower latency and forward overhead',
        )

    if re.search(
        r'(branch[_\s-]*evidence|conditional[_\s-]*repair|complete[_\s-]*repair|paired[_\s-]*sentence|current[_\s-]*prefix[_\s-]*branch|prefix[_\s-]*cross|cache[_\s-]*rollback|overlap[_\s-]*refresh|selected39|disjoint5|article[_\s-]*lookahead|phrase[_\s-]*grounding)',
        txt,
    ) or (
        re.search(r'(continuation|branch|rollback|sentence|clip)', txt)
        and re.search(r'(repair|select\w*|replay|clip|hybrid|evidence|alternative|score|rerank|lookahead|grounding|margin)', txt)
        and 'consensus' not in txt and 'rhbench' not in txt and 'vcd' not in txt and 'drift' not in txt
    ):
        return (
            'posthoc_continuation_branch_selection',
            'Post-hoc branch selection, continuation rollback, or image-swap/CLIP continuation scoring improves caption quality under frozen decoding',
        )

    if re.search(r'(same[_\s-]*image|grounded[_\s-]*step)', txt) and re.search(r'(verif\w*|step|claim)', txt):
        return (
            'same_image_step_verification',
            'Same-image claim/step verification improves multi-step reasoning faithfulness',
        )

    if re.search(r'(black|wrong|shift\w*|shuffl\w*|corrupt|blank|multi[_\s-]*view|swap\w*|unrelated[_\s-]*image)', txt) and re.search(
        r'(contrast|margin|consensus|vote|voting|gate|sensitiv\w*|evidence|answer|reason|rank)',
        txt,
    ):
        return (
            'wrong_or_black_image_logit_margin',
            'Image replacement, blackout, or shift logit contrast separates truthful vs hallucinated responses without false-positive collapse',
        )

    if re.search(r'(refresh[_\s-]*vts|anchor[_\s-]*heavy|direction[_\s-]*drift|representation[_\s-]*refresh)', txt):
        return (
            'anchor_direction_refresh',
            'Refreshing hidden visual direction mid-generation restores grounding without breaking fluency',
        )

    if 'same_prompt_rank' in txt or 'same-prompt-rank' in txt:
        return (
            'same_prompt_rank_evidence',
            'Within-prompt visual vs text token rank ordering identifies ungrounded tokens',
        )

    core_toks = _mechanism_tokens(' '.join(str(x or '') for x in (
        fam_s if not fam_s.startswith(('exp_', 'run_', 'iter_')) else '',
        ident,
        cfg.get('mechanism') or '',
        cfg.get('method') or '',
        record.get('hypothesis') or '',
    )))
    if not core_toks:
        core_toks = [fam_s.lower() or ident.lower() or 'general']
    tok_set = set(core_toks[:5])
    if isinstance(existing_generic, dict):
        best_pid, best_jac, best_shared = None, 0.0, 0
        for g_pid, g_meta in existing_generic.items():
            g_set = g_meta.get('tokens') or set()
            if not g_set:
                continue
            inter = len(tok_set & g_set)
            union = len(tok_set | g_set)
            jac = float(inter) / float(union) if union else 0.0
            if (inter >= 2 and jac >= 0.45) or (len(tok_set) == 1 and tok_set == g_set):
                if jac > best_jac or (jac == best_jac and inter > best_shared):
                    best_pid, best_jac, best_shared = g_pid, jac, inter
        if best_pid:
            return best_pid, existing_generic[best_pid].get('claim') or best_pid
    slug = '_'.join(core_toks[:3])
    pid = 'pred_' + (slug or 'general')
    if isinstance(existing_generic, dict) and pid not in existing_generic:
        existing_generic[pid] = {'tokens': tok_set, 'claim': record.get('hypothesis') or ('Mechanism: ' + ' '.join(core_toks[:4]))}
    return pid, str(record.get('hypothesis') or ('Mechanism: ' + ' '.join(core_toks[:4])))


_REOPEN_VERB_RE = re.compile(
    r'\b(?:reopen(?:ing|ed)?|re-?open(?:ing|ed)?|reactivat(?:e|ing|ed)|reviv(?:e|ing|ed)|unfreez(?:e|ing)|lift(?:ing|ed)?)\b',
    re.I,
)


def _strip_negative_proposal_clauses(text):
    """Drop negative, dormancy, avoidance, or deferral clauses before proposal-to-group matching."""
    raw = str(text or '')
    if not raw.strip():
        return ''
    chunks = re.split(
        r'(?:[.;,\n。；，]+|\b(?:and|while|but)\s+(?=(?:keep|keeping|leave|leaving|hold|holding|avoid|avoiding|defer|deferring|skip|skipping|drop|dropping|abandon|stop|halt|pause|exclude|excluding|without|do\s+not|don\'t|never|preserve|preserving|retain|retaining|maintain|maintaining|respect|respecting|enforce|enforcing|honor|honoring|run|test|evaluate|validate|proceed|investigate|implement|build|select|pivot|use|focus|pursue)\b))',
        raw,
        flags=re.I,
    )
    kept = []
    for ch in chunks:
        s = ch.strip(' \t\r\n,.;:')
        if not s:
            continue
        s_low = s.lower()
        has_reopen = bool(_REOPEN_VERB_RE.search(s_low))
        if not has_reopen and re.match(
            r'^(?:(?:keep|keeping|leave|leaving|preserve|preserving|retain|retaining|maintain|maintaining|respect|respecting|enforce|enforcing|honor|honoring)\b.*\b(?:dormant|dormancy|paused|inactive|disabled|off|frozen|freeze|held(?!-?out\b)|holds?(?!-?out\b)|exclusions?|excluded|ban|bans|banned|moratorium|scoped\s+negatives?)\b|(?:hold(?!-?out\b)|holding|avoid|avoiding|defer|deferring|skip|skipping|drop|dropping|abandon|stop|halt|pause|exclude|excluding|without|do\s+not|don\'t|never|instead\s+of|rather\s+than)\b|不要|别跑|避免|跳过|暂停|停用|放弃)',
            s_low,
        ):
            continue
        if not has_reopen and re.search(
            r'\b(?:dormant|dormancy|exclusions?|excluded|remains?\s+(?:held(?!-?out\b)|frozen|paused|off|inactive|dormant)|(?:continuation[-\s]+selection|selector|branch|prediction)\s+holds?(?!-?out\b)|holds?(?!-?out\b)\s+(?:intact|in\s+place|active|preserved|retained))\b',
            s_low,
        ):
            continue
        s_clean = re.sub(
            r',?\s*\b(?:without|avoiding|excluding|instead\s+of|rather\s+than|other\s+than|not\s+repeating|not\s+retrying|deferring)\b[^,.;\n]*',
            '',
            s,
            flags=re.I,
        ).strip(' \t\r\n,.;:')
        if s_clean:
            kept.append(s_clean)
    return ' '.join(kept)


def match_text_to_prediction_group(query_text, snapshot):
    """Find the closest prediction_group in snapshot matching an objective/proposal text."""
    pgs = (snapshot or {}).get('prediction_groups') or {}
    if not pgs or not str(query_text or '').strip():
        return None
    cleaned = _strip_negative_proposal_clauses(query_text)
    if not cleaned.strip():
        return None
    q_low = cleaned.lower()
    if re.search(
        r'(post[-_\s]*hoc|branch[-_\s]*(?:evidence|select\w*|repair|rerank\w*|replay|probe|rollout)|continuation[-_\s]*(?:branch|select\w*|rollback|repair|rerank\w*|replay|probe|scor\w*)|(?:cache[-_\s]*)?rollback|sentence[-_\s]+(?:boundary|select\w*|filter|probe)|same[-_\s]+prefix|paired[-_\s]+sentence|selected39|disjoint5|clip[-_\s]+(?:select\w*|margin|probe|grounding|lookahead|continuation))',
        q_low,
    ) or (
        re.search(r'\b(?:continuation|branch|rollback|clip)\b', re.sub(r'\bnormal[-_\s]+continuation\b', '', q_low))
        and re.search(r'(?:repair|selector|selection|reselect|replay|hybrid|alternative|rerank|lookahead|grounding|margin)', q_low)
        and 'consensus' not in q_low and 'rhbench' not in q_low and 'vcd' not in q_low and 'drift' not in q_low
    ):
        if 'posthoc_continuation_branch_selection' in pgs:
            return 'posthoc_continuation_branch_selection'
    if re.search(r'(black[-_\s]*image|wrong[-_\s]*image|shifted[-_\s]*image|consensus[-_\s]*margin|margin[-_\s]*control|black[-_\s]*contrast)', q_low):
        if 'wrong_or_black_image_logit_margin' in pgs:
            return 'wrong_or_black_image_logit_margin'
    if re.search(r'(visual[-_\s]*drift|factor[-_\s]*control|gate[-_\s]*only|short[-_\s]*context)', q_low):
        if 'selective_visual_drift_contrast' in pgs:
            return 'selective_visual_drift_contrast'
    if re.search(r'(\bvcd\b|diffusion[-_\s]*noise)', q_low):
        if 'diffusion_noise_visual_contrast' in pgs:
            return 'diffusion_noise_visual_contrast'
    q_toks = set(_mechanism_tokens(q_low))
    if not q_toks:
        return None
    best_pid, best_score = None, 0.0
    for pid, pdata in pgs.items():
        if pid in q_low:
            return pid
        ptoks = set(_mechanism_tokens(pid + ' ' + str(pdata.get('claim') or '') + ' ' + ' '.join(pdata.get('families') or [])))
        if not ptoks:
            continue
        inter = len(q_toks & ptoks)
        if inter < 2:
            continue
        score = float(inter) / float(len(ptoks | q_toks))
        if score >= 0.25 and score > best_score:
            best_pid, best_score = pid, score
    return best_pid


def _is_baseline_or_control_family(fid, fdata=None):
    f_low = re.sub(r'[^a-z0-9_]+', '_', str(fid or '').lower()).strip('_')
    if f_low in (
        'base', 'baseline', 'control', 'student_base', 'teacher_base',
        'greedy', 'zero_shot', 'sft_base', 'base_model', 'reference', 'ref',
    ):
        return True
    if f_low.endswith(('_base', '_baseline', '_control')) and (
        not isinstance(fdata, dict) or all(t == 'T0' for t in (fdata.get('tiers') or ('T0',)))
    ):
        return True
    return False


def _extract_seed_tags(raw_str):
    out = []
    for m in _SEED_TAG_RE.finditer(str(raw_str or '')):
        tag = 'seed' + str(m.group(1))
        if tag not in out:
            out.append(tag)
    return out


def assess_proposal_marginal_value(proposal_str, snapshot, root=None, branch='', kind=''):
    """Non-blocking marginal-value context distinguishing sunk-ckpt eval from new batch training."""
    out = {
        'action_cost_class': 'unknown',
        'is_existing_artifact_eval': False,
        'matched_family': None,
        'matched_prediction': None,
        'sunk_artifacts_detected': [],
        'expansion_advisory': None,
        'marginal_value_notes': [],
    }
    if not isinstance(snapshot, dict) or not str(proposal_str or '').strip():
        return out
    fams = snapshot.get('families') or {}
    pgs = snapshot.get('prediction_groups') or {}
    raw_full = str(proposal_str or '')
    cleaned = _strip_negative_proposal_clauses(raw_full)
    if not cleaned.strip():
        return out
    check_txt = (cleaned + ' ' + str(branch or '')).strip()
    q_low = check_txt.lower()
    raw_low = raw_full.lower()

    matched_pid = match_text_to_prediction_group(check_txt, snapshot)
    out['matched_prediction'] = matched_pid

    matched_fid = None
    q_norm = re.sub(r'[^a-z0-9]+', ' ', q_low)
    q_toks = set(q_norm.split())
    best_overlap = 0
    for fid, fd in fams.items():
        ftoks = set(re.sub(r'[^a-z0-9]+', ' ', str(fid).lower()).split())
        ftoks = {t for t in ftoks if len(t) >= 3 and t not in ('seed', 'base', 'eval', 'full', 'test')}
        if not ftoks:
            continue
        inter = len(ftoks & q_toks)
        if inter > best_overlap and (inter >= 2 or (len(ftoks) == 1 and inter == 1)):
            best_overlap = inter
            matched_fid = fid
    out['matched_family'] = matched_fid

    proposed_seeds = _extract_seed_tags(check_txt)
    sunk_hits = []
    if matched_fid and isinstance(fams.get(matched_fid), dict):
        if int(fams[matched_fid].get('pending_eval_runs') or 0) > 0:
            sunk_hits.append('family:%s(pending_eval_runs=%d)' % (matched_fid, fams[matched_fid]['pending_eval_runs']))
    if not sunk_hits and int(snapshot.get('pending_eval_runs') or 0) > 0:
        if any(tok in q_low for tok in ('seed43', 'adapter', 'checkpoint', 'ckpt', 'existing', 'trained')):
            sunk_hits.append('ledger:pending_eval_runs=%d' % int(snapshot.get('pending_eval_runs') or 0))
    if root is not None:
        rpath = Path(root)
        weight_markers = (
            'adapter_config.json',
            'adapter_model.safetensors',
            'adapter_model.bin',
            'model.safetensors',
            'pytorch_model.bin',
            'model.safetensors.index.json',
            'pytorch_model.bin.index.json',
        )
        generic_toks = {
            'seed', 'seeds', 'base', 'baseline', 'control', 'eval', 'evaluate',
            'evaluating', 'evaluation', 'assess', 'benchmark', 'compare', 'score',
            'harvest', 'full', 'test', 'dev', 'train', 'training', 'retrain',
            'model', 'models', 'ckpt', 'checkpoint', 'checkpoints', 'adapter',
            'family', 'method', 'run', 'runs', 'fresh', 'multi', 'launch', 'start',
            'existing', 'already', 'trained', 'saved', 'pending', 'from', 'scratch',
            'batch', 'sweep', 'fixed', 'task', 'all', 'for', 'and', 'the', 'with',
            'without', 'new', 'no',
        }
        owner_toks = []
        if matched_fid:
            mf_low = matched_fid.lower()
            if len(mf_low) >= 4 and mf_low not in generic_toks:
                owner_toks.append(mf_low)
            for t in re.split(r'[^a-z0-9]+', mf_low):
                if len(t) >= 4 and t not in generic_toks and t not in owner_toks:
                    owner_toks.append(t)
        else:
            for t in re.findall(r'[a-z0-9]+(?:_[a-z0-9]+)+', q_low):
                if len(t) >= 4 and t not in generic_toks and t not in owner_toks:
                    owner_toks.append(t)
            for t in q_toks:
                if len(t) >= 4 and t not in generic_toks and t not in owner_toks:
                    owner_toks.append(t)
        search_toks = list(owner_toks) if owner_toks else list(proposed_seeds)
        for sub_dir in ('checkpoints', 'outputs', 'results', 'experiments'):
            sdir = rpath / sub_dir
            if not sdir.is_dir():
                continue
            try:
                children = sorted(sdir.iterdir(), key=lambda x: x.name)
            except OSError:
                continue
            for c in children[:120]:
                if not c.is_dir():
                    continue
                cname = c.name.lower()
                if not search_toks:
                    continue
                if owner_toks and not any(tok in cname for tok in owner_toks):
                    continue
                if proposed_seeds:
                    c_seeds = _extract_seed_tags(cname)
                    if not any(s in c_seeds or s in cname for s in proposed_seeds):
                        continue
                if not owner_toks and proposed_seeds and not any(tok in cname for tok in proposed_seeds):
                    continue
                if any((c / mk).exists() for mk in weight_markers):
                    rel_c = c.relative_to(rpath).as_posix()
                    if rel_c not in sunk_hits:
                        sunk_hits.append(rel_c)
                    if len(sunk_hits) >= 4:
                        break
    out['sunk_artifacts_detected'] = sunk_hits

    has_eval_verb = bool(re.search(r'\b(?:eval|evaluate|evaluating|evaluation|assess|benchmark|compare|score|harvest)\b', q_low))
    mentions_existing_ckpt = bool(re.search(
        r'\b(?:already[-_\s]*trained|existing[-_\s]*(?:checkpoint|adapter|ckpt|model)|'
        r'trained[-_\s]*(?:checkpoint|adapter|ckpt|model)|saved[-_\s]*(?:checkpoint|adapter|ckpt|control)|'
        r'pending[-_\s]*eval)\b',
        q_low,
    ))
    negates_new_train = bool(re.search(
        r'\b(?:no\s+(?:fresh\s+|new\s+)?train(?:ing)?|without\s+(?:fresh\s+|new\s+)?(?:re)?train(?:ing)?|do\s+not\s+(?:re)?train|not\s+(?:a\s+)?(?:fresh|new)\s+train(?:ing)?)\b',
        raw_low,
    ))
    explicit_new_train = bool(re.search(
        r'\b(?:retrain|train\s+(?:a\s+)?(?:fresh|new|from\s+scratch|multi[-_\s]*seed|batch)|'
        r'(?:fresh|new)[-_\s]+(?:multi[-_\s]*seed[-_\s]+)?(?:train(?:ing)?|sweep)|'
        r'(?:run|launch|start)\s+(?:a\s+)?(?:fresh|new)\s+(?:[\w-]+\s+){0,2}(?:train(?:ing)?|sweep)|from\s+scratch)\b',
        q_low,
    )) and not negates_new_train
    is_existing_eval = bool(has_eval_verb and not explicit_new_train and (mentions_existing_ckpt or bool(sunk_hits)))
    out['is_existing_artifact_eval'] = is_existing_eval

    if is_existing_eval:
        out['action_cost_class'] = 'cheap_matched_eval_of_existing_artifact'
        out['marginal_value_notes'].append(
            'Training cost is already sunk; executing a bounded matched evaluation on existing checkpoint/adapter gives high decision value per remaining compute unit.'
        )
        return out

    alt_seed_for_matched = False
    if proposed_seeds and matched_fid and isinstance(fams.get(matched_fid), dict):
        seen_seeds = set(fams[matched_fid].get('real_run_seeds') or [])
        if seen_seeds and any(s not in seen_seeds for s in proposed_seeds):
            alt_seed_for_matched = True
    kind_low = str(kind or '').strip().lower()
    is_baseline_only = bool(_BASELINE_ONLY_RE.search(cleaned)) and (
        not matched_fid or (fams.get(matched_fid) or {}).get('is_baseline_or_control')
    )
    has_scale_intent = bool(
        _SCALING_INTENT_RE.search(check_txt)
        or explicit_new_train
        or alt_seed_for_matched
    )
    if has_scale_intent and not is_baseline_only:
        out['action_cost_class'] = 'new_training_or_sweep'
        fam_info = fams.get(matched_fid) if matched_fid else None
        pg_info = pgs.get(matched_pid) if matched_pid else None
        unimproved_fam = bool(
            isinstance(fam_info, dict)
            and not fam_info.get('is_baseline_or_control')
            and fam_info.get('real_scale_runs', 0) >= 1
            and not fam_info.get('has_verified_improvement')
        )
        unimproved_pg = bool(
            isinstance(pg_info, dict)
            and matched_pid not in (snapshot.get('promising_bounded_groups') or [])
            and any((fams.get(f) or {}).get('real_scale_runs', 0) >= 1 and not (fams.get(f) or {}).get('is_baseline_or_control') for f in (pg_info.get('families') or ()))
            and not pg_info.get('has_verified_improvement')
        )
        if kind_low in ('confirmation', 'replication'):
            out['marginal_value_notes'].append(
                'Assigned confirmation/replication scope: honor user-fixed protocol while avoiding post-hoc seed filtering.'
            )
        elif unimproved_fam or unimproved_pg:
            tgt = matched_fid if unimproved_fam else matched_pid
            out['expansion_advisory'] = (
                'Expansion advisory (non-blocking): %s has %d real-scale run(s) without verified improvement so far. '
                'Prefer a discriminating comparison or justify new multi-seed/sweep spend by variance estimation, '
                'user-fixed protocol, measured efficiency gain, or cross-domain objective — never pick a lucky single-seed '
                'winner on dev and claim effectiveness on the same dev.'
            ) % (tgt, (fam_info or {}).get('real_scale_runs', 1))
        else:
            out['marginal_value_notes'].append(
                'New multi-seed or cross-benchmark expansion: ensure remaining cost adds discriminating evidence toward the objective.'
            )
    else:
        out['action_cost_class'] = 'standard'
    return out


def _norm_key(val):
    return re.sub(r'[^a-z0-9]+', '_', str(val or '').lower()).strip('_')


def _is_truthy_flag(val):
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        s = val.strip().lower()
        if not s or s in ('0', 'false', 'no', 'off', 'none', 'null', 'n/a'):
            return False
        return s in ('1', 'true', 'yes', 'on')
    return bool(val)


def _is_explicit_false_flag(val):
    if val is False:
        return True
    if isinstance(val, str) and val.strip().lower() in ('0', 'false', 'no', 'off'):
        return True
    return False


def _norm_rel_ref(val):
    s = str(val or '').strip().replace('\\', '/')
    while s.startswith('./'):
        s = s[2:]
    return s.lower()


def _infer_split_hint(obj, fn_low='', exp_hint=''):
    if isinstance(obj, dict):
        res_d = obj.get('result') if isinstance(obj.get('result'), dict) else {}
        for cand in (obj.get('split'), obj.get('eval_split'), res_d.get('split')):
            s = _norm_key(cand)
            if s and s != 'default':
                return s
    fn_l = str(fn_low or '').lower()
    if fn_l.endswith('-dev.json') or fn_l.endswith('_dev.json') or '-dev.' in fn_l or '_dev.' in fn_l:
        return 'dev'
    if fn_l.endswith('-test.json') or fn_l.endswith('_test.json') or '-test.' in fn_l or '_test.' in fn_l:
        return 'test'
    exp_n = _norm_key(exp_hint)
    if exp_n.endswith('_dev'):
        return 'dev'
    if exp_n.endswith('_test'):
        return 'test'
    return ''


def _script_is_runnable_candidate(path):
    """Return True only when path parses cleanly and executes logic beyond docstrings/imports/pass."""
    try:
        src = Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return False
    if not src.strip():
        return False
    try:
        tree = ast.parse(src, filename=str(path))
    except SyntaxError:
        return False

    def _is_str_expr(node):
        if not isinstance(node, ast.Expr):
            return False
        val = getattr(node, 'value', None)
        tname = type(val).__name__
        if tname == 'Str':
            return True
        if tname == 'Constant' and isinstance(getattr(val, 'value', None), str):
            return True
        if tname == 'Ellipsis' or (tname == 'Constant' and getattr(val, 'value', None) is Ellipsis):
            return True
        return False

    def _body_has_exec(stmts):
        for i, node in enumerate(stmts):
            if i == 0 and _is_str_expr(node):
                continue
            if isinstance(node, (ast.Import, ast.ImportFrom, ast.Pass)):
                continue
            if _is_str_expr(node):
                continue
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if _body_has_exec(node.body):
                    return True
                continue
            return True
        return False

    return _body_has_exec(tree.body)


def _job_elapsed_and_progress(job, states_by_id, root, now_ts):
    rid = str(job.get('run_id') or job.get('job_id') or job.get('name') or '')
    started_ep = _to_float(job.get('started_epoch'))
    elapsed_sec = round(max(0.0, now_ts - started_ep), 1) if started_ep is not None else None
    has_ms_src = any(bool(job.get(k)) for k in ('progress_file', 'progress_path', 'milestone_file', 'milestones_file', 'progress_files', 'milestone_files'))
    st_row = states_by_id.get(rid) or {}
    prog = st_row.get('progress') if isinstance(st_row.get('progress'), dict) else {}
    unstarted = list(prog.get('unstarted_remaining') or []) if prog else []
    if not prog and isinstance(job.get('progress_file'), str) and job['progress_file'].strip():
        pf = Path(job['progress_file'].strip())
        if not pf.is_absolute():
            pf = root / pf
        pdoc = load_json(pf, None)
        if isinstance(pdoc, dict):
            has_ms_src = True
            if isinstance(pdoc.get('completed_results'), (list, dict)):
                prog['completed_units'] = len(pdoc['completed_results'])
            for uk in ('unstarted_remaining', 'pending_arms', 'remaining_arms'):
                if isinstance(pdoc.get(uk), list):
                    for u in pdoc[uk]:
                        us = str(u) if not isinstance(u, dict) else str(u.get('arm_id') or u.get('id') or '')
                        if us.strip() and us.strip() not in unstarted:
                            unstarted.append(us.strip())
    info = {'run_id': rid, 'elapsed_sec': elapsed_sec, 'has_milestone_source': has_ms_src}
    if prog.get('completed_units') is not None:
        info['completed_units'] = prog.get('completed_units')
    if prog.get('total_units') is not None:
        info['total_units'] = prog.get('total_units')
    if prog.get('eta_remaining_sec') is not None:
        info['eta_remaining_sec'] = prog.get('eta_remaining_sec')
    if unstarted:
        info['unstarted_remaining'] = unstarted[:12]
    return info, unstarted


def _extract_eval_contract_hint(obj):
    if not isinstance(obj, dict):
        return ''
    res_d = obj.get('result') if isinstance(obj.get('result'), dict) else {}
    raw = str(
        obj.get('eval_contract')
        or obj.get('eval_contract_ref')
        or res_d.get('eval_contract')
        or ''
    ).strip().lower()
    return '' if raw in ('', 'default', 'none', 'null') else raw


def _is_harvested_eval_record(rec):
    if not isinstance(rec, dict):
        return False
    if _is_retracted(rec) or _is_truthy_flag(rec.get('evaluation_pending')) or _is_pending_eval_milestone(rec):
        return False
    if not is_completed(rec):
        return False
    val, _, _ = _extract_observations(rec)
    return val is not None


def audit_workspace_execution(root, logged_keys, now_ts=None, logged_entries=None):
    """Detect bundled jobs, unharvested dev JSONs, idle candidate code, unstarted queue items, and live ETAs."""
    root = Path(root)
    now_ts = datetime.datetime.now(datetime.timezone.utc).timestamp() if now_ts is None else float(now_ts)
    bundled = []
    unharvested = []
    unvalidated_scripts = []
    active_telemetry = []
    unstarted_items = []
    seen_unstarted = set()

    def _add_unstarted(item_id, src_label):
        s_id = str(item_id or '').strip()
        if not s_id or (s_id, src_label) in seen_unstarted or len(unstarted_items) >= 16:
            return
        seen_unstarted.add((s_id, src_label))
        unstarted_items.append({'id': s_id, 'source': src_label, 'sunk_cost': 0, 'status': 'pending'})

    raw_jobs = []
    jp = root / '.lemvo-jobs.json'
    jdata = load_json(jp, None)
    if isinstance(jdata, list):
        raw_jobs = [x for x in jdata if isinstance(x, dict)]
    elif isinstance(jdata, dict) and isinstance(jdata.get('jobs'), list):
        raw_jobs = [x for x in jdata['jobs'] if isinstance(x, dict)]

    states_by_id = {}
    sdata = load_json(root / '.lemvo-jobstates.json', None)
    if isinstance(sdata, list):
        for srow in sdata:
            if isinstance(srow, dict):
                sk = str(srow.get('run_id') or srow.get('job_id') or srow.get('name') or '')
                if sk:
                    states_by_id[sk] = srow

    active_job_blob_parts = []
    has_long_active_job = False
    for job in raw_jobs:
        st = str(job.get('status') or '').strip().lower()
        rid = str(job.get('run_id') or job.get('job_id') or '')
        nm = str(job.get('name') or '')
        if st in ('pending', 'queued', 'unstarted', 'scheduled'):
            _add_unstarted(rid or nm, 'lemvo-jobs')
            continue
        if st in ('failed', 'cancelled', 'succeeded', 'completed', 'ended', 'timed_out'):
            continue
        active_job_blob_parts.extend((rid, nm))
        t_info, j_unstarted = _job_elapsed_and_progress(job, states_by_id, root, now_ts)
        active_telemetry.append(t_info)
        for ju in j_unstarted:
            _add_unstarted(ju, 'progress_file:' + (rid or nm))
        elapsed_ep = t_info.get('elapsed_sec')
        if elapsed_ep is not None and elapsed_ep >= 3600.0:
            has_long_active_job = True
        txt_id = (rid + ' ' + nm).strip()
        if _BUNDLED_JOB_RE.search(txt_id):
            bundled.append({
                'run_id': rid or nm,
                'reason': 'bundled_multi_arm_or_seed_job',
                'has_milestone_source': t_info['has_milestone_source'],
            })
        for sk in ('script', 'command', 'cmd', 'cmdline'):
            sv = job.get(sk)
            if isinstance(sv, str) and sv.strip():
                active_job_blob_parts.append(sv)
                m_py = re.search(r'([A-Za-z0-9_./-]+\.py)\b', sv)
                if m_py:
                    sp = Path(m_py.group(1))
                    if not sp.is_absolute():
                        sp = root / sp
                    if sp.is_file():
                        try:
                            src = sp.read_text(encoding='utf-8', errors='replace')[:32768]
                            has_seed_loop = bool(re.search(r'for\s+\w*seed\w*\s+in\b', src))
                            has_arm_loop = bool(re.search(r'for\s+.*\b(arm|mode|label|ds|benchmark)\b.*\s+in\b', src))
                            has_wait_loop = bool(re.search(r'while\s+not\b.*(?:done|exists).*sleep', src, re.S))
                            if (has_seed_loop and has_arm_loop and 'subprocess' in src) or has_wait_loop:
                                if not any(b['run_id'] == (rid or nm) for b in bundled):
                                    bundled.append({
                                        'run_id': rid or nm,
                                        'script': str(sp.name),
                                        'reason': 'bundled_script_loop_or_private_wait',
                                        'has_milestone_source': t_info['has_milestone_source'],
                                    })
                        except OSError:
                            pass

    for qcand in (root / '.lemvo-queue-state.json', root / 'queue_state.json', root / 'experiments/queue_state.json'):
        if qcand.is_file():
            qdoc = load_json(qcand, None)
            if isinstance(qdoc, dict) and isinstance(qdoc.get('jobs'), list):
                for qj in qdoc['jobs']:
                    if isinstance(qj, dict) and str(qj.get('status') or '').lower() == 'pending':
                        _add_unstarted(qj.get('id') or qj.get('job_id'), qcand.name)

    norm_logged = {_norm_key(k) for k in (logged_keys or ()) if k}
    logged_version_stripped = set(norm_logged)
    logged_rel_paths = set()
    for lk in (logged_keys or ()):
        if isinstance(lk, str) and ('/' in lk or '\\' in lk or lk.strip().lower().endswith('.json')):
            logged_rel_paths.add(_norm_rel_ref(lk))
    for lk in list(norm_logged):
        logged_version_stripped.add(re.sub(r'_v\d+$', '', lk))

    entry_specs = []
    if logged_entries is not None:
        for rec in logged_entries:
            if not _is_harvested_eval_record(rec):
                continue
            ekeys = set()
            epaths = set()
            for kfield in ('exp_id', 'id', 'run_id', 'name'):
                kv = rec.get(kfield)
                if kv and str(kv).strip() and str(kv).strip().lower() != 'unnamed':
                    nk = _norm_key(kv)
                    ekeys.add(nk)
                    ekeys.add(re.sub(r'_v\d+$', '', nk))
            first_ref_name = ''
            for pk in ('result_path', 'result_file', 'done_file'):
                pv = rec.get(pk)
                if isinstance(pv, str) and pv.strip():
                    rel_ref = _norm_rel_ref(pv)
                    epaths.add(rel_ref)
                    pp = Path(pv.strip())
                    if not first_ref_name:
                        first_ref_name = pp.name
                    nk = _norm_key(pp.stem)
                    ekeys.add(nk)
                    ekeys.add(re.sub(r'_v\d+$', '', nk))
                    if pp.name.lower() == 'summary.json' and pp.parent.name:
                        ekeys.add(_norm_key(pp.parent.name))
            art_refs = rec.get('artifact_refs')
            if isinstance(art_refs, list):
                for ap in art_refs:
                    if isinstance(ap, str) and ap.strip().lower().endswith('.json'):
                        rel_ref = _norm_rel_ref(ap)
                        epaths.add(rel_ref)
                        app = Path(ap.strip())
                        nk = _norm_key(app.stem)
                        ekeys.add(nk)
                        ekeys.add(re.sub(r'_v\d+$', '', nk))
                        if app.name.lower() == 'summary.json' and app.parent.name:
                            ekeys.add(_norm_key(app.parent.name))
            esplit = _infer_split_hint(rec, fn_low=first_ref_name, exp_hint=_exp_identifier(rec))
            econtract = _extract_eval_contract_hint(rec)
            if ekeys or epaths:
                entry_specs.append((ekeys, esplit, epaths, econtract))

    scanned = 0
    for base_dir in ('experiments', 'results', 'runs'):
        bpath = root / base_dir
        if not bpath.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(str(bpath)):
            rel_d = Path(dirpath).relative_to(root)
            if len(rel_d.parts) > 3:
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in sorted(dirnames) if not d.startswith('.') and d != '__pycache__']
            for fn in sorted(filenames):
                if scanned >= 400 or len(unharvested) >= 16:
                    break
                if not fn.endswith('.json'):
                    continue
                low_fn = fn.lower()
                if any(tok in low_fn for tok in ('done.json', 'failed.json', 'progress.json', 'audit', 'overlap', 'comparison', '-vs-', 'telemetry')):
                    continue
                if not (low_fn.endswith('-dev.json') or low_fn.endswith('-test.json') or low_fn == 'summary.json'):
                    continue
                fp = Path(dirpath) / fn
                try:
                    if fp.is_symlink():
                        continue
                    st = fp.stat()
                    if st.st_size < 2 or st.st_size > 16777216:
                        continue
                    scanned += 1
                    obj = json.loads(fp.read_text(encoding='utf-8', errors='replace'))
                except (OSError, ValueError, UnicodeError):
                    continue
                if not isinstance(obj, dict) or not legacy_observation(obj):
                    continue
                f_status = str(obj.get('status') or '').strip().lower()
                if (
                    _is_truthy_flag(obj.get('evaluation_pending'))
                    or _is_truthy_flag(obj.get('retracted'))
                    or _is_truthy_flag(obj.get('invalidated'))
                    or _is_truthy_flag(obj.get('implementation_invalid'))
                    or f_status in ('failed', 'running', 'queued', 'retracted', 'invalidated', 'implementation_invalid', 'cancelled')
                ):
                    continue
                if 'steps' in obj and 'metrics' not in obj and 'accuracy' not in obj and 'results' not in obj:
                    continue
                val, _, _ = _extract_observations(obj)
                if val is None:
                    continue
                cand_ids = []
                for k in ('run_id', 'exp_id'):
                    if obj.get(k):
                        cand_ids.append(str(obj.get(k)))
                stem = fp.stem if low_fn != 'summary.json' else fp.parent.name
                cand_ids.append(stem)
                rel_fp = fp.relative_to(root).as_posix()
                rel_fp_norm = _norm_rel_ref(rel_fp)
                file_split = _infer_split_hint(obj, fn_low=low_fn, exp_hint=str(obj.get('exp_id') or obj.get('run_id') or ''))
                file_contract = _extract_eval_contract_hint(obj)
                cand_norm = []
                for cid in cand_ids:
                    nc = _norm_key(cid)
                    if nc:
                        cand_norm.append(nc)
                        nc_v = re.sub(r'_v\d+$', '', nc)
                        if nc_v and nc_v not in cand_norm:
                            cand_norm.append(nc_v)
                matched = False
                if logged_entries is not None:
                    for ekeys, esplit, epaths, econtract in entry_specs:
                        if file_contract and econtract and file_contract != econtract:
                            continue
                        if rel_fp_norm in epaths:
                            matched = True
                            break
                        if file_split and esplit and file_split != esplit:
                            continue
                        if any(cn in ekeys for cn in cand_norm):
                            matched = True
                            break
                else:
                    matched = rel_fp_norm in logged_rel_paths
                    if not matched and any(cn in norm_logged or cn in logged_version_stripped for cn in cand_norm):
                        matched = True
                if not matched:
                    unharvested.append(rel_fp)

    active_blob_low = ' '.join(active_job_blob_parts).lower()
    if has_long_active_job:
        sc_files = 0
        for sdir in ('scripts', 'src'):
            spath = root / sdir
            if not spath.is_dir():
                continue
            for p in sorted(spath.glob('*.py')):
                if sc_files >= 120 or len(unvalidated_scripts) >= 8:
                    break
                sc_files += 1
                if not _CANDIDATE_SCRIPT_RE.search(p.name):
                    continue
                stem_n = _norm_key(p.stem)
                stem_base = re.sub(r'_(?:eval|policy|job|runner)$', '', stem_n)
                if stem_n in norm_logged or stem_base in norm_logged:
                    continue
                if any(stem_base and (stem_base in lk or lk in stem_base) for lk in norm_logged if len(lk) >= 6):
                    continue
                if p.name.lower() in active_blob_low or p.stem.lower() in active_blob_low:
                    continue
                if not _script_is_runnable_candidate(p):
                    continue
                unvalidated_scripts.append(p.relative_to(root).as_posix())

    executable_options = []
    if unharvested:
        executable_options.append({
            'option_id': 'harvest_unlogged_evals',
            'kind': 'cpu_analysis',
            'remaining_gpu_cost': '0',
            'targets': unharvested[:6],
            'description': 'Check unrecorded local evaluations before allocating new GPU spend. Never recopy a managed batch.',
        })
    if unvalidated_scripts and has_long_active_job:
        executable_options.append({
            'option_id': 'run_candidate_first_validation_on_idle_gpu',
            'kind': 'bounded_experiment',
            'keep_running_baselines_undisturbed': True,
            'targets': unvalidated_scripts[:4],
            'description': 'Give an already-coded candidate mechanism a fast matched first-validation run on an idle authorized GPU while keeping long running baselines undisturbed.',
        })
    if unstarted_items:
        executable_options.append({
            'option_id': 'adjust_or_cancel_unstarted_queue',
            'kind': 'queue_replan',
            'sunk_cost': 0,
            'targets': [u['id'] for u in unstarted_items[:8]],
            'description': 'Review 0-sunk-cost unstarted downstream items and update or cancel any superseded arms before they launch.',
        })

    return {
        'bundled_job_warnings': bundled[:8],
        'unharvested_eval_files': unharvested[:12],
        'unvalidated_candidate_scripts': unvalidated_scripts[:8],
        'active_job_telemetry': active_telemetry[:8],
        'unstarted_queue_items': unstarted_items[:16],
        'executable_options': executable_options[:6],
    }


def _is_diagnostic_record(record, fam=None, fid_cls=None, tier=None):
    """Detect completed diagnostic/factorial/audit/probe/retention churn rows."""
    ident = _exp_identifier(record).lower()
    name = str(record.get('name') or '').strip().lower()
    move = str(record.get('move') or '').strip().lower()
    if move == 'diagnose' or _ev._is_diagnostic_observation(record):
        return True
    cfg = record.get('config') if isinstance(record.get('config'), dict) else (
        record.get('params') if isinstance(record.get('params'), dict) else {}
    )
    parts = [
        ident,
        name,
        str(fam or '').strip().lower(),
        str(record.get('purpose') or '').strip().lower(),
        str(record.get('eval_contract') or '').strip().lower(),
        str(cfg.get('kind') or '').strip().lower(),
        str(cfg.get('mode') or '').strip().lower(),
    ]
    if _DIAGNOSTIC_MARKER_RE.search(' '.join(p for p in parts if p)):
        return True
    if fid_cls == 'toy_or_micro' and tier == 'T0':
        return True
    return False


def _is_retracted(record):
    if (
        _is_truthy_flag(record.get('retracted'))
        or _is_truthy_flag(record.get('invalidated'))
        or _is_truthy_flag(record.get('implementation_invalid'))
    ):
        return True
    st = str(record.get('status') or '').strip().lower()
    if (st in ('retracted', 'invalidated', 'implementation_invalid', 'superseded', 'withdrawn')
            or _is_truthy_flag(record.get('withdrawn')) or _is_truthy_flag(record.get('superseded'))
            or _is_truthy_flag(_ev.obj(record.get('result')).get('retracted'))):
        return True
    verdicts = [str(record.get('verdict') or ''), str(record.get('outcome') or '')]
    if isinstance(record.get('result'), dict):
        verdicts.append(str(record['result'].get('verdict') or ''))
    return any(re.match(r'^(optimization-crippled|re-scoped|implementation_invalid|retracted|withdrawn)(?:\b|_)',
                        v.strip().lower()) for v in verdicts)


def _is_rejected_or_invalid_baseline(record):
    if _is_retracted(record) or _ev.invalid(record):
        return True
    for k in ('status', 'outcome', 'verdict'):
        if _ev.rejected_variant(_ev.field(record, k)):
            return True
    return False


def _collect_str_tokens(val, out_list):
    if isinstance(val, str):
        if val.strip():
            out_list.append(val.strip().lower())
    elif isinstance(val, (list, tuple)):
        for item in val:
            if isinstance(item, str) and item.strip():
                out_list.append(item.strip().lower())
    elif isinstance(val, dict):
        for sub in val.values():
            if isinstance(sub, str) and sub.strip():
                out_list.append(sub.strip().lower())


def classify_fidelity(record):
    """Classify whether a record uses synthetic/toy/frozen-probe/micro-scale setup vs standard/real benchmark."""
    ident = _exp_identifier(record).lower()
    res_d = record.get('result') if isinstance(record.get('result'), dict) else {}
    met_d = record.get('metrics') if isinstance(record.get('metrics'), dict) else {}
    cfg = record.get('config') if isinstance(record.get('config'), dict) else (
        record.get('params') if isinstance(record.get('params'), dict) else {}
    )
    tokens = []
    for raw_v in (
        ident,
        record.get('name'),
        record.get('split'),
        res_d.get('split'),
        record.get('eval_contract'),
        record.get('eval_contract_ref'),
        res_d.get('eval_contract'),
        record.get('metric_name'),
        met_d.get('conditions'),
        res_d.get('conditions'),
    ):
        if isinstance(raw_v, str) and raw_v.strip():
            tokens.append(raw_v.strip().lower())
    for k in _FIDELITY_CFG_STR_KEYS:
        if k in cfg:
            _collect_str_tokens(cfg.get(k), tokens)
    cfg_actual = _ev.obj(_ev.field(record, 'effective_config'))
    target = cfg_actual.get('is_target_benchmark', _ev.field(record, 'is_target_benchmark')) is True
    # Origin is relevant to generalization, not an estimate of study size.
    # Track it separately in target_observations and in the observer's evidence.
    if not target:
        for key in ('eval_dataset', 'dataset', 'benchmark'):
            _collect_str_tokens(cfg_actual.get(key), tokens)
    meta_blob = ' '.join(tokens)
    if re.search(r'(?i)(?<![a-z])toy(?=[a-z])', meta_blob) and not target:
        return 'toy_or_micro', 'controlled_name_hint'

    m_toy = _SYNTHETIC_TOY_RE.search(meta_blob)
    if m_toy:
        return 'toy_or_micro', 'synthetic_or_toy:' + m_toy.group(1)

    m_probe = _FROZEN_PROBE_RE.search(meta_blob)
    if m_probe:
        return 'toy_or_micro', 'frozen_or_cached_probe:' + m_probe.group(1)

    if _MICRO_SPLIT_RE.search(meta_blob):
        return 'toy_or_micro', 'micro_split_tag'

    m_step = _MICRO_STEP_TAG_RE.search(meta_blob)
    if m_step:
        return 'toy_or_micro', 'micro_step_tag:' + m_step.group(0).strip()

    m_scope = _MICRO_SCOPE_COUNT_RE.search(meta_blob)
    if m_scope:
        cnt = int(m_scope.group(1))
        if 1 <= cnt <= 64:
            return 'toy_or_micro', 'micro_scope_count:%d' % cnt

    for k in _MICRO_SAMPLE_KEYS:
        for src_map in (cfg, record):
            iv = _leading_int(src_map.get(k))
            if iv is not None and 1 <= iv <= 64:
                return 'toy_or_micro', 'micro_sample_cap:%s=%d' % (k, iv)

    for k in _MICRO_STEP_KEYS:
        for src_map in (cfg, record):
            iv = _leading_int(src_map.get(k))
            if iv is not None and 1 <= iv <= 20:
                return 'toy_or_micro', 'micro_step_cap:%s=%d' % (k, iv)

    return 'real_or_standard', 'unspecified_or_standard'


def infer_tier(record):
    ident = _exp_identifier(record).lower()
    move = str(record.get('move') or '').strip().lower()
    detail = ' '.join(
        str(record.get(k) or '')
        for k in ('outcome', 'verdict', 'detail', 'hypothesis', 'notes', 'description', 'summary')
    ).lower()

    for k in ('intervention_tier', 'tier'):
        v = record.get(k)
        if isinstance(v, str) and v.strip().upper() in VALID_TIERS:
            claimed = v.strip().upper()
            if claimed in ('T2', 'T3'):
                out_upper = str(record.get('outcome') or record.get('verdict') or '').strip().upper()
                cfg_raw = record.get('config') if isinstance(record.get('config'), dict) else (
                    record.get('params') if isinstance(record.get('params'), dict) else {}
                )
                cfg_kind = str(cfg_raw.get('kind') or cfg_raw.get('mode') or '').strip().lower()
                cfg_method = str(cfg_raw.get('method') or '').strip().lower()
                probe_blob = ' '.join((ident, cfg_kind, cfg_method, str(record.get('metric_name') or '').lower()))
                if (
                    move in ('baseline', 'diagnose')
                    or out_upper in (
                        'BASELINE', 'BASELINE_CONTROL', 'CONTROL',
                        'BASELINE_CALIBRATED', 'EXPLORATORY_TRAIN_FOLD_MEMBER',
                        'FIXED_FOLD_COMPLETED',
                    )
                    or re.search(r'(?:^|[-_])(seed[2-9]|seedvar|seed_var|seed_match|replicate|fold[1-9]\d*)(?:$|[-_])', ident)
                    or 'same-config replicate' in detail
                ):
                    return 'T0', 'audited_from_' + claimed
                if _FROZEN_PROBE_RE.search(probe_blob):
                    return 'T1', 'audited_from_' + claimed
                has_mech_kw = any(kw in ident or kw == move for kw in (_T2_KEYWORDS + _T3_KEYWORDS))
                if not has_mech_kw and (
                    move in ('follow', 'reverse', 'simplify', 'sweep', 'soup', 'interp')
                    or re.search(r'(?:^|[-_])(interp|soup|ens\d+|l0\d+|vislr\d*|anchor\d+|invce\d*|relcar\d*|lorar\d+)(?:$|[-_])', ident)
                ):
                    return 'T1', 'audited_from_' + claimed
            return claimed, 'explicit'

    combined = ident + ' ' + move + ' ' + detail

    if not is_completed(record):
        return 'T0', 'inferred'
    if any(kw in ident or kw == move for kw in _T0_KEYWORDS) or move == 'baseline':
        return 'T0', 'inferred'

    if (
        move in ('leap', 'arch')
        or _T3_BOUNDARY_RE.search(ident)
        or any(kw in ident for kw in _T3_KEYWORDS)
        or 'paradigm shift' in detail
        or 'architectural' in detail
    ):
        if not _T1_BOUNDARY_RE.search(ident):
            return 'T3', 'inferred'

    if move in ('follow', 'reverse', 'simplify'):
        return 'T1', 'inferred'
    if any(kw in ident for kw in _T1_KEYWORDS) or _T1_BOUNDARY_RE.search(ident):
        return 'T1', 'inferred'
    if any(w in detail for w in ('lambda_eff', 'margin_lambda', 'antibleed_lambda', 'weight average', 'majority vote', 'seed-matched control')):
        return 'T1', 'inferred'

    if move in ('escalate', 'incubate') or any(kw in combined for kw in _T2_KEYWORDS):
        return 'T2', 'inferred'

    return 'T1', 'inferred'


def infer_family(record):
    for k in ('family_id', 'method_family', 'family'):
        v = record.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip(), 'explicit'
    ident = _exp_identifier(record).lower()
    if re.match(r'^iter_\d+$', ident):
        return 'unassigned_tsv', 'unassigned_iter'
    stripped = re.sub(r'(?:_v\d+[a-z]?|_e\d+|_arm[a-z0-9_-]*|_s\d+)(?:_.*|$)', '', ident)
    stripped = stripped.strip('_-')
    if not stripped:
        stripped = ident.strip('_-') or 'default'
    return stripped, 'inferred'


def canonical_fingerprint(family, config_dict, eval_contract=None):
    if not isinstance(config_dict, dict) or not config_dict:
        return None
    payload = {'family': str(family), 'config': config_dict}
    if eval_contract:
        payload['eval_contract'] = str(eval_contract)
    blob = json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(blob.encode('utf-8')).hexdigest()[:16]


def _parse_ci_value(val):
    if isinstance(val, (list, tuple)):
        if len(val) == 2:
            lo, hi = _to_float(val[0]), _to_float(val[1])
            if lo is not None and hi is not None:
                return min(lo, hi), max(lo, hi)
        elif len(val) == 3:
            pt, lo, hi = _to_float(val[0]), _to_float(val[1]), _to_float(val[2])
            if pt is not None and lo is not None and hi is not None:
                lo_n, hi_n = min(lo, hi), max(lo, hi)
                if lo_n <= pt <= hi_n:
                    return lo_n, hi_n
    if isinstance(val, str):
        m = re.search(r'\[\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*\]', val)
        if m:
            lo, hi = float(m.group(1)), float(m.group(2))
            return min(lo, hi), max(lo, hi)
    return None


def _extract_ci_info(record):
    """Return (lo, hi, comparator_name_or_None) if a paired CI is present."""
    for k in ('paired_ci', 'ci_95', 'bootstrap95ci_pp', 'ci'):
        ci = _parse_ci_value(record.get(k))
        if ci is not None:
            comp = record.get('comparator') or record.get('baseline')
            return ci[0], ci[1], (str(comp).strip() if comp else None)
    lo, hi = _to_float(record.get('ci_low')), _to_float(record.get('ci_high'))
    if lo is not None and hi is not None:
        comp = record.get('comparator') or record.get('baseline')
        return min(lo, hi), max(lo, hi), (str(comp).strip() if comp else None)

    for cname in ('result', 'metrics'):
        cont = record.get(cname)
        if not isinstance(cont, dict):
            continue
        for k in ('paired_ci', 'ci_95', 'bootstrap95ci_pp', 'ci'):
            ci = _parse_ci_value(cont.get(k))
            if ci is not None:
                comp = record.get('comparator') or cont.get('comparator')
                return ci[0], ci[1], (str(comp).strip() if comp else None)
        vs_keys = sorted([k for k in cont.keys() if k.startswith('paired_vs_')])
        vs_keys.sort(key=lambda x: (x == 'paired_vs_base', x))
        for vk in vs_keys:
            comp_name = vk[len('paired_vs_'):]
            vv = cont.get(vk)
            if isinstance(vv, dict):
                for sk, sv in vv.items():
                    if 'invariant' in sk:
                        continue
                    ci = _parse_ci_value(sv)
                    if ci is not None:
                        return ci[0], ci[1], comp_name
            else:
                ci = _parse_ci_value(vv)
                if ci is not None:
                    return ci[0], ci[1], comp_name

    txt = ' '.join(
        str(record.get(k) or '')
        for k in ('detail', 'outcome', 'verdict', 'notes', 'description')
    )
    m = re.search(
        r'\bci(?:\s*95)?\s*[:=]?\s*\[\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*\]',
        txt, re.I,
    )
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        return min(lo, hi), max(lo, hi), None
    return None


def _extract_ci(record):
    info = _extract_ci_info(record)
    return (info[0], info[1]) if info is not None else None


def _has_null_verdict(record):
    # Explicit primary verdicts count. A statistical explanation, sample
    # exclusion or secondary endpoint in the narrative cannot undo an effect.
    for src in (record, _ev.obj(record.get('result'))):
        for key in ('outcome', 'verdict', 'primary_verdict', 'detail', 'notes', 'description'):
            for clause in re.split(r'[;|]|\.\s+', str(src.get(key) or '')):
                low = clause.strip().lower()
                if not low or any(sec in low for sec in _SECONDARY_ENDPOINT_MARKERS):
                    continue
                if key in ('detail', 'notes', 'description') and not re.search(r'\bprimary\b', low):
                    continue
                if _ev.explicit_negative(low) or any(low.startswith(p) for p in _NULL_VERDICT_PATTERNS
                                                      if p not in ('rejected', 'null', 'discard')):
                    return True
    return False


def _has_duplicate_marker(record):
    if record.get('duplicate_of'):
        return str(record['duplicate_of'])
    txt = ' '.join(
        str(record.get(k) or '')
        for k in ('outcome', 'verdict', 'detail', 'notes', 'description')
    )
    m = re.search(
        r'(?:same-config replicate of|duplicate[-_ ]of[:\s-]+)([A-Za-z0-9_.-]+)',
        txt, re.I
    )
    return m.group(1) if m else None


def _is_explicit_family_closure(record):
    """Only explicit structured decisions close a family, never prose/blocked status."""
    if record.get('close_family') is True:
        return True
    if str(record.get('family_status') or '').strip().lower() == 'closed':
        return True
    if str(record.get('family_decision') or '').strip().lower() in ('closed', 'close_family', 'retire_family'):
        return True
    if not is_completed(record):
        return False
    return any(re.fullmatch(r'\[(?:close_family|family_closed)\]', str(record.get(k) or '').strip(), re.I)
               for k in ('outcome', 'verdict'))


def _is_explicit_family_reopen(record):
    if record.get('reopen_family') is True:
        return True
    if str(record.get('family_status') or '').strip().lower() == 'active':
        return True
    if str(record.get('family_decision') or '').strip().lower() in ('reopen', 'reopen_family', 'active'):
        return True
    return False


def _comparator_matches_anchor(ci_comparator, anchor_exp_id, anchor_family, record=None, anchor_row=None):
    """A CI against another run may be useful, but cannot promote this anchor."""
    if record and record.get('_reference_error'):
        return False
    if record and _ev.reference_id(record):
        if anchor_row:
            if not _ev.reference_matches(record, anchor_row):
                return False
        elif _ev.reference_id(record) != anchor_exp_id:
            return False
    if not ci_comparator:
        return True
    comp = str(ci_comparator).strip().lower()
    if comp in ('anchor', 'best', 'champion', 'matched_comparator'):
        return True
    ah_exp = str(anchor_exp_id or '').strip().lower()
    ah_fam = str(anchor_family or '').strip().lower()
    if not ah_exp and not ah_fam:
        return True
    aliases = {ah_exp, ah_fam}
    if anchor_row:
        aliases.update(name.lower() for name in _ev.run_ids(anchor_row))
        aliases.add(str(anchor_row.get('name') or '').strip().lower())
    return comp in aliases


def is_breakthrough(record, best_so_far, noise_band, direction='maximize',
                    declared_metrics=(), anchor_exp_id=None, anchor_family=None, anchor_row=None):
    if not is_completed(record) or _is_engineering_smoke(record) or _is_retracted(record) or _ev.invalid(record):
        return False
    if _has_duplicate_marker(record):
        return False
    if _has_null_verdict(record):
        return False

    charter_cost = _extract_charter_and_cost(record)
    metric = _extract_metric(record, declared_metrics=declared_metrics)
    delta = None
    if metric is not None and best_so_far is not None:
        delta = (best_so_far - metric) if direction == 'minimize' else (metric - best_so_far)
        if delta <= 0.0:
            return False

    sig = record.get('significant')
    if _is_explicit_false_flag(sig):
        return False

    ci_info = _extract_ci_info(record)
    if not _comparator_matches_anchor(ci_info[2] if ci_info else None, anchor_exp_id, anchor_family,
                                      record, anchor_row):
        return False
    if charter_cost['charter_pass'] and (delta is None or delta > 0.0):
        return True

    if ci_info is not None:
        lo, hi, ci_comp = ci_info
        if direction == 'minimize':
            return hi < 0.0
        return lo > 0.0

    if sig is True:
        return (delta is not None and delta > 0.0) or (metric is None and best_so_far is None)

    if delta is None or delta <= 0.0:
        return False
    if noise_band is not None and noise_band > 0:
        return delta > float(noise_band)
    return False


def load_failure_taxonomies(root=Path('.')):
    p = Path(root) / TAXONOMY_LOG
    rows = []
    if not p.is_file():
        return rows
    try:
        for line in p.read_text(encoding='utf-8', errors='replace').splitlines():
            s = line.strip()
            if not s or not s.startswith('{'):
                continue
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    rows.append(obj)
            except ValueError:
                continue
    except OSError:
        pass
    return rows


def _logical_run_key(exp_id, fam, rec):
    """Strip seed/version suffixes so multi-seed replicates share one logical run identity."""
    stem = re.sub(r'[-_](?:seed[-_]?\d+|s\d+|v\d+|retry\d*)$', '', str(exp_id or '').strip().lower())
    pred_id = str(rec.get('prediction_id') or '').strip().lower()
    return '%s|%s' % (str(fam or '').strip().lower(), pred_id or stem or str(exp_id or '').lower())


def _extract_positive_int_from_containers(rec, keys):
    containers = [rec]
    for ck in ('config', 'params', 'metrics', 'result'):
        c = rec.get(ck)
        if isinstance(c, dict):
            containers.append(c)
    for box in containers:
        for k in keys:
            if k in box:
                v = _to_float(box.get(k))
                if v is not None and v > 0 and v.is_integer():
                    return int(v)
    return None


def _detect_dose_mismatch(rec, exp_id, fam, bt, diag_rec, fid_cls, min_train_ex=250):
    if bt or diag_rec or fid_cls == 'toy_or_micro':
        return None
    train_n = _extract_positive_int_from_containers(rec, _TRAIN_DOSE_KEYS)
    if train_n is None or train_n <= 0 or train_n >= min_train_ex:
        return None
    eval_n = _extract_positive_int_from_containers(rec, _EVAL_DOSE_KEYS)
    if eval_n is None:
        txt = ' '.join(str(rec.get(k) or '') for k in ('metric', 'outcome', 'detail', 'summary'))
        m = re.search(r'\b\d+\s*/\s*(\d{4,})\b', txt)
        if m:
            eval_n = int(m.group(1))
    if eval_n is not None and eval_n >= 1000:
        return {
            'exp_id': exp_id,
            'family_id': fam,
            'train_examples': train_n,
            'eval_units': eval_n,
        }
    return None


def _has_valid_paper_matrix_artifact(root, verified_pass_runs):
    """Require non-empty substantive matrix or LaTeX paper artifact referencing a passing run."""
    paper_dir = Path(root) / 'paper'
    if not paper_dir.is_dir():
        return False
    pass_lows = [str(r).strip().lower() for r in (verified_pass_runs or ()) if str(r).strip()]
    em = paper_dir / 'EVIDENCE_MATRIX.md'
    if em.is_file():
        try:
            body = em.read_text(encoding='utf-8', errors='replace').strip()
        except OSError:
            body = ''
        if len(body) >= 120 and ('|' in body or '##' in body):
            if not pass_lows or any(r in body.lower() for r in pass_lows):
                return True
    for tp in sorted(paper_dir.glob('*.tex')):
        try:
            tbody = tp.read_text(encoding='utf-8', errors='replace').strip()
        except OSError:
            continue
        if len(tbody) >= 500 and ('\\section' in tbody or '\\begin{table}' in tbody):
            if not pass_lows or any(r in tbody.lower() for r in pass_lows):
                return True
    return False


def _extract_cost_endpoints(record):
    """Collect latency, cost, and lower-is-better secondary endpoints for tension detection."""
    out = {}
    if not isinstance(record, dict):
        return out
    for src in (record, record.get('metrics'), record.get('result')):
        if not isinstance(src, dict):
            continue
        for k, v in src.items():
            ks = str(k)
            if not _COST_ENDPOINT_SCAN_RE.search(ks):
                continue
            fv = _to_float(v)
            if fv is not None and ks not in out:
                out[ks] = fv
    return out


def _detect_tension_anomaly(rec, exp_id, fam, metric, m_key, rec_dir, anchor_val, noise_band,
                            collected, baseline_endpoints):
    """Detect severe primary collapse OR primary gain paired with secondary/cost regression."""
    if metric is None or anchor_val is None:
        return None
    p_delta = (anchor_val - metric) if rec_dir == 'minimize' else (metric - anchor_val)
    small_scale = (abs(metric) <= 1.5 and abs(anchor_val) <= 1.5)
    collapse_thr = -max(0.15, (float(noise_band) * 3.0) if noise_band else 0.15) if small_scale else -max(5.0, abs(float(anchor_val)) * 0.15, (float(noise_band) * 3.0) if noise_band else 5.0)
    if p_delta <= collapse_thr:
        return {
            'kind': 'primary_collapse',
            'exp_id': exp_id,
            'family_id': fam,
            'primary_metric': m_key,
            'primary_delta': round(p_delta, 4),
            'secondary_drops': ['%s %.4g->%.4g (%.4g collapse)' % (m_key, anchor_val, metric, p_delta)],
        }

    pos_thr = max(0.005 if small_scale else 0.5, (float(noise_band) * 0.25) if noise_band else 0.0)
    if p_delta <= pos_thr:
        return None

    drops = []
    guard_str = str(rec.get('guard') or '').strip()
    if guard_str and _GUARD_FAIL_WORD_RE.search(guard_str) and not re.search(r'\b(?:pass|ok|unchanged|none|0)\b', guard_str, re.I):
        drops.append('guard=%s' % guard_str[:60])

    # Explicit negative *_delta fields on secondary/guard endpoints
    for container in [rec] + [rec.get(ck) for ck in ('metrics', 'result') if isinstance(rec.get(ck), dict)]:
        for k, v in container.items():
            if not _GUARD_DELTA_KEY_RE.search(str(k)):
                continue
            dv = _to_float(v)
            if dv is None:
                continue
            neg_thr = -0.015 if abs(dv) <= 1.5 else -1.5
            if dv <= neg_thr:
                drops.append('%s=%.4g' % (k, dv))

    # Compare both higher-is-better AND lower-is-better / cost endpoints against recorded scope baselines
    if isinstance(collected, dict) and isinstance(baseline_endpoints, dict):
        for ek, eval_v in collected.items():
            if ek == m_key or _is_control_metric_key(ek):
                continue
            if ek not in baseline_endpoints:
                continue
            bval = float(baseline_endpoints[ek])
            ev = float(eval_v)
            sec_scale_small = (abs(bval) <= 1.5 and abs(ev) <= 1.5)
            if _LOWER_BETTER_SEC_RE.search(ek):
                if _COST_TIME_KEY_RE.search(ek):
                    min_abs_inc = 0.05 if bval <= 1.5 else 5.0
                    if bval > 0 and ev >= bval * 1.5 and (ev - bval) >= min_abs_inc:
                        drops.append('%s %.4g->%.4g (+%.4g)' % (ek, bval, ev, ev - bval))
                else:
                    inc_thr = 0.015 if sec_scale_small else 1.5
                    if (ev - bval) >= inc_thr:
                        drops.append('%s %.4g->%.4g (+%.4g)' % (ek, bval, ev, ev - bval))
            else:
                neg_thr = -0.015 if sec_scale_small else -1.5
                sdiff = ev - bval
                if sdiff <= neg_thr:
                    drops.append('%s %.4g->%.4g (%.4g)' % (ek, bval, ev, sdiff))

    if not drops:
        return None
    return {
        'kind': 'tension_tear',
        'exp_id': exp_id,
        'family_id': fam,
        'primary_metric': m_key,
        'primary_delta': round(p_delta, 4),
        'secondary_drops': drops[:4],
    }


_CONSTRAINT_INHERENT_SAFETY_RE = re.compile(
    r'\b(?:secret|credential|api[-_ ]?key|token|password|private[-_ ]?data|data[-_ ]?leak)\b'
    r'|(?:^|[^a-z0-9])(?:other[-_ ]?user|unauthorized[-_ ]?gpu|owned[-_ ]?by|safety[-_ ]?boundary|'
    r'exclude[-_ ]+(?:[a-z]+[-_ ]+)?(?:gpu|[0-9]+|tyq|user)|'
    r'(?:do[-_ ]+not|never)[-_ ]+(?:use|touch|kill|modify|delete)[^.\n]{0,40}\b'
    r'(?:gpu|cuda|device|user|shared|prod|root|system|secret|token|key|credential|process|pid|job|training|server|host|private|pii)|'
    r'(?:do[-_ ]+not|never)[-_ ]+kill\b)(?:$|[^a-z0-9])',
    re.I,
)
_CONSTRAINT_SAFETY_RE = _CONSTRAINT_INHERENT_SAFETY_RE
_INACTIVE_CONSTRAINT_STATUSES = frozenset(('resolved', 'retired', 'closed', 'inactive', 'revised_exploratory'))
_CONSTRAINT_AGENT_LOCK_RE = re.compile(
    r'(?:answer[-_ ]?blind|human[-_ ]?review(?:er)?|independent[-_ ]?review(?:er)?|'
    r'manual[-_ ]?(?:annotation|review|relabel|check)|self[-_ ]?imposed|'
    r'metadata[-_ ]?audit|correspondence[-_ ]?(?:audit|check|verif)|'
    r'until[-_ ]?metadata|re[-_ ]?audit|unresolved[-_ ]?human|pending[-_ ]?review)',
    re.I,
)
_YAML_PLACEHOLDER_LOWERS = frozenset((
    '', 'none', 'null', 'nil', 'n/a', 'na', 'unknown', 'unspecified', '-', '(none)', '[]', '{}',
))


def normalize_blocker_fingerprint(text):
    """Hash canonical semantic core of a blocker/action, ignoring renamed files or family versions."""
    s = str(text or '').strip().lower()
    if not s or s in _YAML_PLACEHOLDER_LOWERS:
        return ''
    s = re.sub(r'[a-z0-9_./\\-]+\.(?:py|json|jsonl|md|csv|tsv|yaml|yml|log|sh|txt)\b', '<file>', s)
    s = re.sub(r'\b(?:turns[/\\])?t\d{8}t\d{6}z[-a-z0-9_]*\b', '<turn>', s)
    s = re.sub(r'\bturn[_-]?\d+\b', '<turn>', s)
    s = re.sub(r'\b(?:family|fam|branch|script|audit|pass|round|v)[_-]?[0-9a-z]*\d+[0-9a-z_-]*\b', '<tag>', s)
    s = re.sub(r'\b[0-9a-f]{7,}\b', '<hex>', s)
    s = re.sub(r'\b\d+(?:\.\d+)?\b', '<num>', s)
    s = re.sub(r'[^a-z0-9<>\u4e00-\u9fff]+', ' ', s)
    core = ' '.join(s.split())
    if not core:
        return ''
    return hashlib.sha256(core.encode('utf-8')).hexdigest()[:16]


def _clean_yaml_scalar(val):
    if val is None:
        return ''
    s = str(val).strip()
    if not s:
        return ''
    if not (s.startswith('"') or s.startswith("'")):
        # Strip inline comment when not quoted
        if ' #' in s:
            s = s.split(' #', 1)[0].strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        s = s[1:-1].strip()
    return s


def _infer_constraint_kind_authority(statement, explicit_kind='', explicit_auth='', source_ref=''):
    st = str(statement or '').strip()
    k = str(explicit_kind or '').strip().lower()
    a = str(explicit_auth or '').strip().lower()
    sr = str(source_ref or '').strip().lower()
    inherent_safety = bool(_CONSTRAINT_INHERENT_SAFETY_RE.search(st))
    if k not in VALID_CONSTRAINT_KINDS:
        if inherent_safety:
            k = 'safety_boundary'
        elif _CONSTRAINT_AGENT_LOCK_RE.search(st):
            k = 'confirmation_lock'
        else:
            k = 'design_default'
    if a not in VALID_CONSTRAINT_AUTHORITIES:
        if k == 'safety_boundary' or inherent_safety:
            a = 'safety_inherent'
        elif any(tok in sr for tok in ('user', 'steer', 'charter', 'operator', 'task.md')):
            a = 'user_explicit'
        elif _CONSTRAINT_AGENT_LOCK_RE.search(st) and not sr:
            a = 'agent_proposed'
        else:
            a = 'needs_source'
    return k, a


def _normalize_constraint_record(raw, stage='exploration', idx=0):
    if isinstance(raw, str):
        stmt = _clean_yaml_scalar(raw)
        if not stmt or stmt.lower() in _YAML_PLACEHOLDER_LOWERS:
            return None
        d = {'statement': stmt}
    elif isinstance(raw, dict):
        d = dict(raw)
        stmt = str(d.get('statement') or d.get('summary') or d.get('reason') or d.get('id') or '').strip()
        if not stmt or stmt.lower() in _YAML_PLACEHOLDER_LOWERS:
            return None
    else:
        return None
    status = str(d.get('status') or 'active').strip().lower()
    src_ref = str(d.get('source_ref') or '').strip()
    kind, auth = _infer_constraint_kind_authority(
        stmt, explicit_kind=d.get('kind', ''), explicit_auth=d.get('authority', ''), source_ref=src_ref,
    )
    cid = str(d.get('id') or ('c_%d' % idx)).strip()
    stage_low = str(stage or 'exploration').strip().lower()
    scope = str(d.get('scope') or stage or 'exploration').strip()
    in_confirmation = (stage_low == 'confirmation')
    confirmation_locked = bool(in_confirmation and kind == 'confirmation_lock')
    protected = (auth in PROTECTED_AUTHORITIES) or (kind in ('safety_boundary', 'approved_resource_cap'))
    revisable = (
        (not protected)
        and (status not in _INACTIVE_CONSTRAINT_STATUSES)
        and (auth in ('agent_proposed', 'inferred'))
        and (not confirmation_locked)
    )
    # Note: needs_source non-safety constraints are not user-verified; never auto-revise without authorization
    needs_source_review = (
        (not protected)
        and (status not in _INACTIVE_CONSTRAINT_STATUSES)
        and (auth == 'needs_source')
        and (not confirmation_locked)
    )
    return {
        'id': cid,
        'kind': kind,
        'statement': stmt[:360],
        'authority': auth,
        'source_ref': src_ref[:160],
        'scope': scope[:80],
        'status': status,
        'reconsider_when': str(d.get('reconsider_when') or '')[:200],
        'fingerprint': normalize_blocker_fingerprint(stmt),
        'protected': protected,
        'revisable_in_exploration': bool(revisable),
        'needs_source_review': bool(needs_source_review),
        'confirmation_locked': confirmation_locked,
    }


_CONSTRAINT_STOPWORDS = frozenset((
    'the', 'and', 'for', 'with', 'not', 'use', 'are', 'that', 'this', 'from',
    'into', 'still', 'until', 'before', 'after', 'which', 'only', 'need',
    'needs', 'has', 'have', 'was', 'were', 'been', 'will', 'can', 'does',
    'must', 'should', 'would', 'could', 'when', 'where', 'what', 'without',
))

_STRATEGY_BLOCKER_RE = re.compile(
    r'(?:blocked|waiting_user|not yet (?:run|executed|launch)|did not (?:run|execute|launch)|'
    r'still (?:pending|blocked|unresolved)|unresolved|awaiting (?:human|user|review|verification)|'
    r'pending (?:human|user|independent) review|answer[-_ ]blind)',
    re.I,
)


def _constraint_meaningful_tokens(txt):
    s = str(txt or '').lower()
    s = re.sub(r'[^a-z0-9\u4e00-\u9fff]+', ' ', s)
    return set(w for w in s.split() if len(w) >= 3 and w not in _CONSTRAINT_STOPWORDS)


def match_constraint_for_text(constraints, text, fp=''):
    """Match an explicit blocker string/fingerprint to the best declared constraint, or None."""
    c_list = [c for c in (constraints or ()) if isinstance(c, dict)]
    if not c_list:
        return None
    fp_s = str(fp or '').strip()
    if not fp_s and text:
        fp_s = normalize_blocker_fingerprint(text)
    txt_s = str(text or '').strip().lower()
    ordered = sorted(
        c_list,
        key=lambda c: 1 if c.get('status') in _INACTIVE_CONSTRAINT_STATUSES else 0,
    )
    if fp_s:
        for c in ordered:
            if c.get('fingerprint') and str(c.get('fingerprint')) == fp_s:
                return dict(c)
    if not txt_s:
        return None
    for c in ordered:
        cid = str(c.get('id') or '').strip().lower()
        if not cid:
            continue
        if txt_s == cid or re.search(r'(?:^|[^a-z0-9_])' + re.escape(cid) + r'(?:$|[^a-z0-9_])', txt_s):
            return dict(c)
    t_toks = _constraint_meaningful_tokens(txt_s)
    if not t_toks:
        return None
    best_score = None
    best_c = None
    for c in ordered:
        if c.get('status') in _INACTIVE_CONSTRAINT_STATUSES:
            continue
        c_toks = _constraint_meaningful_tokens(c.get('statement') or '')
        if not c_toks:
            continue
        ov = len(t_toks & c_toks)
        if ov == 0:
            continue
        union_n = len(t_toks | c_toks)
        jacc = float(ov) / float(union_n) if union_n else 0.0
        if ov >= 2 or (ov == 1 and min(len(t_toks), len(c_toks)) <= 2 and jacc >= 0.33):
            sc = (ov, jacc)
            if best_score is None or sc > best_score:
                best_score = sc
                best_c = c
    return dict(best_c) if best_c is not None else None


def parse_research_constraints(root=Path('.')):
    """Parse research_plan.constraints and runtime blockers from research-state.yaml (stdlib YAML subset)."""
    root = Path(root)
    p = root / 'research-state.yaml'
    out = {
        'stage': 'exploration',
        'constraints': [],
        'active_blockers': [],
        'revisable_blockers': [],
        'protected_blockers': [],
    }
    if not p.is_file():
        return out
    try:
        lines = p.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return out

    stage = 'exploration'
    raw_items = []
    implicit_blockers = []
    in_plan = False
    plan_indent = -1
    in_constraints = False
    con_indent = -1
    cur_item = None
    item_indent = -1
    section_stack = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith('#'):
            continue
        indent = len(line) - len(line.lstrip(' '))

        # Track section keys by indent for implicit blocker keys (prep.ready_blocker, waiting_reason, etc.)
        if not stripped.startswith('-'):
            while section_stack and section_stack[-1][0] >= indent:
                section_stack.pop()

        if in_constraints and indent <= con_indent and not stripped.startswith('-'):
            if cur_item is not None:
                raw_items.append(cur_item)
                cur_item = None
            in_constraints = False
        if in_plan and indent <= plan_indent and not stripped.startswith('-'):
            if cur_item is not None:
                raw_items.append(cur_item)
                cur_item = None
            in_constraints = False
            in_plan = False

        if in_constraints:
            if stripped.startswith('-'):
                if cur_item is not None:
                    raw_items.append(cur_item)
                    cur_item = None
                rest = stripped[1:].strip()
                item_indent = indent
                if not rest:
                    cur_item = {}
                elif rest.startswith('{') and rest.endswith('}'):
                    try:
                        parsed = json.loads(rest)
                        if isinstance(parsed, dict):
                            raw_items.append(parsed)
                            continue
                    except ValueError:
                        pass
                    raw_items.append(rest)
                else:
                    kv = re.match(r'^([A-Za-z_][\w-]*)\s*:\s*(.*)$', rest)
                    if kv:
                        cur_item = {kv.group(1): _clean_yaml_scalar(kv.group(2))}
                    else:
                        raw_items.append(_clean_yaml_scalar(rest))
                continue
            elif cur_item is not None and indent > item_indent:
                kv = re.match(r'^([A-Za-z_][\w-]*)\s*:\s*(.*)$', stripped)
                if kv:
                    cur_item[kv.group(1)] = _clean_yaml_scalar(kv.group(2))
                continue

        m = re.match(r'^([A-Za-z_][\w-]*)\s*:\s*(.*)$', stripped)
        if not m:
            continue
        key, rest = m.group(1), m.group(2).strip()
        val = _clean_yaml_scalar(rest)
        if indent == 0 and key == 'research_plan' and not val:
            in_plan = True
            plan_indent = indent
            section_stack.append((indent, key))
            continue
        if in_plan and key == 'stage' and val:
            stage = val.lower()
            continue
        if (in_plan or indent == 0) and key == 'constraints':
            in_constraints = True
            con_indent = indent
            if rest.startswith('[') and rest.endswith(']'):
                try:
                    arr = json.loads(rest)
                    if isinstance(arr, list):
                        raw_items.extend(arr)
                except ValueError:
                    pass
                in_constraints = False
            continue

        section_prefix = '.'.join(s[1] for s in section_stack)
        full_key = (section_prefix + '.' + key) if section_prefix else key
        if not val:
            section_stack.append((indent, key))
        elif full_key in ('prep.ready_blocker', 'runtime_wait.reason', 'waiting_reason', 'ready_blocker', 'blocking_constraint'):
            if val.lower() not in _YAML_PLACEHOLDER_LOWERS:
                implicit_blockers.append((full_key, val))

    if cur_item is not None:
        raw_items.append(cur_item)

    out['stage'] = stage
    seen_fps_map = {}
    normalized = []
    for idx, item in enumerate(raw_items):
        rec = _normalize_constraint_record(item, stage=stage, idx=idx)
        if rec is None:
            continue
        normalized.append(rec)
        if rec['fingerprint']:
            seen_fps_map[rec['fingerprint']] = rec
    for fk, bval in implicit_blockers:
        bfp = normalize_blocker_fingerprint(bval)
        if bfp and bfp in seen_fps_map:
            existing_rec = seen_fps_map[bfp]
            existing_rec['runtime_blocking'] = True
            if not existing_rec.get('derived_from'):
                existing_rec['derived_from'] = fk
            continue
        rec = _normalize_constraint_record(
            {'id': 'state_' + fk.replace('.', '_'), 'statement': bval, 'source_ref': ''},
            stage=stage, idx=len(normalized),
        )
        if rec is not None:
            rec['runtime_blocking'] = True
            rec['derived_from'] = fk
            normalized.append(rec)
            if rec['fingerprint']:
                seen_fps_map[rec['fingerprint']] = rec

    out['constraints'] = normalized
    out['runtime_blockers'] = []
    for rec in normalized:
        if rec.get('status') in _INACTIVE_CONSTRAINT_STATUSES:
            continue
        out['active_blockers'].append(rec)
        if rec.get('runtime_blocking') or rec.get('derived_from'):
            out['runtime_blockers'].append(rec)
        if rec.get('protected'):
            out['protected_blockers'].append(rec)
        elif rec.get('revisable_in_exploration') or rec.get('needs_source_review'):
            out['revisable_blockers'].append(rec)
    return out


def backfill_commitment_from_turns(root=Path('.'), rc_data=None, max_turns=12, exclude_turn_id=None):
    """Infer initial stall/commitment state from trailing settled turns when no commitment file exists yet."""
    root = Path(root)
    turns_dir = root / 'turns'
    if not turns_dir.is_dir():
        return None
    cand = []
    try:
        entries = list(turns_dir.iterdir())
    except OSError:
        return None
    for td in entries:
        if not td.is_dir():
            continue
        if exclude_turn_id and td.name == str(exclude_turn_id):
            continue
        wr_path = td / 'work-result.json'
        if not wr_path.is_file():
            continue
        plan_p = td / 'context-plan.json'
        sort_t = None
        if plan_p.is_file():
            cp = load_json(plan_p, None)
            if isinstance(cp, dict) and cp.get('created_epoch') is not None:
                try:
                    sort_t = float(cp.get('created_epoch'))
                except (ValueError, TypeError):
                    sort_t = None
        if sort_t is None:
            try:
                sort_t = wr_path.stat().st_mtime
            except OSError:
                sort_t = 0.0
        cand.append((sort_t, td.name, td, wr_path))
    if not cand:
        return None
    cand.sort(key=lambda x: (x[0], x[1]))
    cand = cand[-max_turns:]

    if rc_data is None:
        rc_data = parse_research_constraints(root)
    stage = str((rc_data or {}).get('stage') or 'exploration')
    all_cs = (rc_data or {}).get('constraints') or ()

    turns_no_dec = 0
    act_streak = 0
    work_total = 0
    prev_blocker_fp = ''
    prev_action_fp = ''
    prev_metrics_sig = ''
    seen_metrics_sigs = []
    last_blk = None
    last_blk_stmt = ''
    last_action = ''
    last_sum = ''
    last_ev_change = ''
    hist_tail = []

    for _, tname, td, wr_path in cand:
        wr = load_json(wr_path, None)
        if not isinstance(wr, dict):
            continue
        res_status = str(wr.get('status') or 'unknown')
        lim_raw = wr.get('limitations')
        lim_list = lim_raw if isinstance(lim_raw, list) else ([lim_raw] if lim_raw else [])
        lim_clean = [
            str(x).strip() for x in lim_list
            if x and str(x).strip() and str(x).strip() != 'No explicit structured research result; metrics remain unknown.'
        ]
        lim_txt = '; '.join(lim_clean)
        sum_txt = str(wr.get('summary') or '')
        metrics = wr.get('metrics')
        if metrics:
            try:
                metrics_sig = hashlib.sha256(json.dumps(metrics, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()[:16]
            except (TypeError, ValueError):
                metrics_sig = hashlib.sha256(str(metrics).encode('utf-8')).hexdigest()[:16]
        else:
            metrics_sig = ''
        new_metrics_evidence = bool(metrics_sig and metrics_sig != prev_metrics_sig and metrics_sig not in seen_metrics_sigs)

        nxt_d = wr.get('next_task') if isinstance(wr.get('next_task'), dict) else {}
        proposed_next = str(nxt_d.get('objective') or '').strip()
        action_fp = normalize_blocker_fingerprint(proposed_next)
        non_rt = []
        for x in (wr.get('artifact_refs') or ()):
            xs = str(x or '').strip().replace('\\', '/')
            if not xs:
                continue
            base = xs.rsplit('/', 1)[-1]
            if base.startswith('.lemvo-') or base.startswith('.autoloop-'):
                continue
            if (xs.startswith('turns/') or '/turns/' in xs) and base in (
                'result.json', 'progress.json', 'work-result.json', 'context-plan.json', 'work-unit.json', 'manifest.json', 'receipt.json'
            ):
                continue
            non_rt.append(xs)
        is_work = not (res_status == 'waiting' and not non_rt and not metrics)

        explicit_blk = ''
        if lim_txt and (_STRATEGY_BLOCKER_RE.search(lim_txt) or res_status in ('partial', 'waiting') or match_constraint_for_text(all_cs, lim_txt)):
            explicit_blk = lim_txt
        elif _STRATEGY_BLOCKER_RE.search(sum_txt):
            explicit_blk = sum_txt[:260]
        matched_blk = None
        if explicit_blk:
            matched_blk = match_constraint_for_text(all_cs, explicit_blk)
            if matched_blk is None:
                matched_blk = _normalize_constraint_record({'id': 'turn_blocker', 'statement': explicit_blk}, stage=stage)
        blocker_fp = str((matched_blk or {}).get('fingerprint') or normalize_blocker_fingerprint(explicit_blk))

        if is_work:
            work_total += 1
            same_unresolved_blocker = bool(blocker_fp and prev_blocker_fp and blocker_fp == prev_blocker_fp and res_status != 'completed')
            effective_metrics_ev = bool(new_metrics_evidence and not same_unresolved_blocker)
            unblocked_prog = bool(
                not blocker_fp
                and res_status in ('completed', 'partial')
                and (
                    effective_metrics_ev
                    or (non_rt and (res_status == 'completed' or bool(prev_blocker_fp) or action_fp != prev_action_fp or not proposed_next))
                )
            )
            blk_cleared = bool(prev_blocker_fp and not blocker_fp and res_status in ('completed', 'partial') and (effective_metrics_ev or non_rt or res_status == 'completed'))
            ev_changed = bool(effective_metrics_ev or blk_cleared or unblocked_prog)
            if ev_changed:
                turns_no_dec = 0
                act_streak = 0
                last_ev_change = '%s: %s' % (tname, (sum_txt or proposed_next or 'evidence updated')[:180])
            else:
                if (blocker_fp and (blocker_fp == prev_blocker_fp or not prev_blocker_fp)) or (action_fp and action_fp == prev_action_fp):
                    turns_no_dec += 1
                elif blocker_fp:
                    turns_no_dec = 1
                if action_fp and action_fp == prev_action_fp:
                    act_streak += 1
                elif action_fp:
                    act_streak = 1
                else:
                    act_streak = 0
            prev_blocker_fp = blocker_fp
            prev_action_fp = action_fp
            if metrics_sig:
                prev_metrics_sig = metrics_sig
                if metrics_sig not in seen_metrics_sigs:
                    seen_metrics_sigs = (seen_metrics_sigs + [metrics_sig])[-8:]
            last_blk = matched_blk
            last_blk_stmt = explicit_blk
            last_action = proposed_next
            last_sum = sum_txt
            hist_tail.append({
                'turn_id': tname,
                'status': res_status,
                'blocker_fp': blocker_fp,
                'action_fp': action_fp,
                'evidence_changed': ev_changed,
                'is_work_turn': True,
            })

    if work_total == 0:
        return None
    return {
        'schema': 'lemvo-commitment-state',
        'schema_version': VERSION,
        'state_version': 0,
        'active_question': (last_action or last_sum)[:240],
        'last_evidence_change': last_ev_change,
        'missing_answer': last_blk_stmt[:260],
        'blocking_constraint': last_blk,
        'last_blocker_fp': prev_blocker_fp,
        'next_action': last_action[:360],
        'action_fingerprint': prev_action_fp,
        'last_metrics_sig': prev_metrics_sig,
        'seen_metrics_sigs': seen_metrics_sigs,
        'turns_without_decision_change': turns_no_dec,
        'repeated_action_streak': act_streak,
        'work_turns_total': work_total,
        'history_tail': hist_tail[-6:],
        'backfilled_from_turns': True,
    }


def load_commitment_state(root=Path('.')):
    doc = load_json(Path(root) / COMMITMENT_STATE_FILE, None)
    return doc if isinstance(doc, dict) else None


def load_supervisor_state(root=Path('.')):
    doc = load_json(Path(root) / SUPERVISOR_STATE_FILE, None)
    return doc if isinstance(doc, dict) else None


def _is_probe_positive_text(rec, out_low_dir):
    if _has_null_verdict(rec) or _is_rejected_or_invalid_baseline(rec):
        return False
    # KEEP is a code retention decision. Input integrity is not an empirical claim.
    if rec.get('probe_validated') is True:
        return True
    return bool(re.match(r'^(?:keep[\s,:;-]+)?(?:probe|hypothesis|mechanism)[ _-]+(?:validated|confirmed)'
                         r'(?:$|[\s,;:/.-])', out_low_dir or '', re.I))


def _inspect_insightpro_ledger_status(root):
    """Only the latest lookup batch can support a legacy --insightpro-checked."""
    path = Path(root) / '.lemvo-evidence' / 'ledger.jsonl'
    try:
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return None
    query = None
    channels = set()
    checked = False
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        cmd = row.get('cmd')
        if cmd not in ('search', 'semantic'):
            continue
        q = _ev.obj(row.get('params')).get('q')
        if query is not None and (q != query or cmd in channels):
            break
        channels.add(cmd)
        query = q or ''
        if str(row.get('status')) not in ('200', 'ok'):
            continue
        sha = str(row.get('sha256') or '')
        if not re.fullmatch('[a-f0-9]{64}', sha):
            continue
        try:
            data = (path.parent / 'snapshots' / (sha + '.json')).read_bytes()
        except OSError:
            continue
        if hashlib.sha256(data).hexdigest() != sha:
            continue
        checked = True
        if row.get('entry_ids_returned') or row.get('paper_ids_returned'):
            return 'checked_hits'
    if checked:
        return 'checked_empty'
    return 'unavailable' if channels else None


def frontier_revision(doc):
    if not doc:
        return ''
    return _ev.digest([doc.get('active_direction_id'), doc.get('epoch'), doc.get('topic'),
                       [{k: v for k, v in d.items() if k not in ('created_utc', 'updated_utc')}
                        for d in doc.get('directions', [])]])[:20]


def _clean_str_list(val, limit=24):
    out = []
    if isinstance(val, str):
        items = [val]
    elif isinstance(val, (list, tuple)):
        items = val
    else:
        items = []
    for item in items:
        s = str(item or '').strip()
        if s and s not in out:
            out.append(s)
            if len(out) >= limit:
                break
    return out


def _normalize_direction_entry(raw, default_priority=1, default_probe_budget=3):
    if not isinstance(raw, dict):
        return None
    did = str(raw.get('id') or raw.get('direction_id') or '').strip()
    if not did:
        return None
    st = str(raw.get('status') or 'queued').strip().lower()
    if st not in VALID_DIRECTION_STATUSES:
        st = 'queued'
    try:
        prio = max(1, int(raw.get('priority') if raw.get('priority') is not None else default_priority))
    except (ValueError, TypeError):
        prio = max(1, int(default_priority))
    try:
        pb = max(1, int(raw.get('probe_budget') if raw.get('probe_budget') is not None else default_probe_budget))
    except (ValueError, TypeError):
        pb = max(1, int(default_probe_budget))
    try:
        exp_act = max(0, int(raw.get('exp_count_at_activation') or 0))
    except (ValueError, TypeError):
        exp_act = 0
    raw_deact = raw.get('exp_count_at_deactivation')
    exp_deact = None
    if raw_deact is not None and not isinstance(raw_deact, bool):
        try:
            exp_deact = max(0, int(raw_deact))
        except (ValueError, TypeError):
            exp_deact = None
    ts_now = now_utc()
    return {
        'id': did,
        'title': str(raw.get('title') or did).strip(),
        'priority': prio,
        'status': st,
        'core_hypothesis': str(raw.get('core_hypothesis') or raw.get('hypothesis') or '').strip(),
        'entry_probe': str(raw.get('entry_probe') or '').strip(),
        'success_signal': str(raw.get('success_signal') or '').strip(),
        'exit_criteria': str(raw.get('exit_criteria') or '').strip(),
        'probe_budget': pb,
        'linked_families': _clean_str_list(raw.get('linked_families'), limit=24),
        'source_refs': _clean_str_list(raw.get('source_refs'), limit=24),
        'lessons': _clean_str_list(raw.get('lessons'), limit=24),
        'reopen_when': str(raw.get('reopen_when') or '').strip(),
        'public_query': str(raw.get('public_query') or '').strip(),
        'activation_epoch': raw.get('activation_epoch'),
        'deactivation_epoch': raw.get('deactivation_epoch'),
        'exp_count_at_activation': exp_act,
        'exp_count_at_deactivation': exp_deact,
        'created_utc': str(raw.get('created_utc') or ts_now),
        'updated_utc': str(raw.get('updated_utc') or ts_now),
    }


def load_directions(root=Path('.')):
    root = Path(root)
    raw = load_json(root / DIRECTIONS_FILE, None)
    if not isinstance(raw, dict):
        return None
    pol = load_policy(root)
    def_pb = max(1, int(pol.get('default_direction_probe_budget') or 3))
    entries = []
    raw_dirs = raw.get('directions')
    if isinstance(raw_dirs, list):
        for idx, item in enumerate(raw_dirs, 1):
            norm = _normalize_direction_entry(item, default_priority=idx, default_probe_budget=def_pb)
            if norm is not None:
                entries.append(norm)
    active_id = str(raw.get('active_direction_id') or '').strip() or None
    if active_id:
        for d in entries:
            if d['id'] == active_id or d['id'].lower() == active_id.lower():
                active_id = d['id']
                break
    piv_hist = raw.get('pivot_history') if isinstance(raw.get('pivot_history'), list) else []
    return {
        'schema': 'lemvo-directions',
        'schema_version': LEGACY_SNAPSHOT_SCHEMA_VERSION,
        'topic': str(raw.get('topic') or '').strip(),
        'active_direction_id': active_id,
        'directions': entries,
        'dispatch_epochs': _ev.obj(raw.get('dispatch_epochs')),
        'epoch': max(0, int(_to_float(raw.get('epoch')) or 0)),
        'pivot_history': [p for p in piv_hist if isinstance(p, dict)],
        'updated_utc': str(raw.get('updated_utc') or now_utc()),
    }


def _next_epoch(root, doc):
    # The caller holds the direction lock. Keep one first-seen index for the
    # entire frontier, including launches still waiting on their first result.
    before = int(doc.get('epoch') or 0)
    known = doc.setdefault('dispatch_epochs', {})
    for key in _ev.seen_at_boundary(root, load_experiments(root)):
        known.setdefault(key, before)
    doc['epoch'] = before + 1
    return doc['epoch']


def upsert_direction(root, direction_id, title=None, priority=None, status=None,
                     core_hypothesis=None, entry_probe=None, success_signal=None,
                     exit_criteria=None, probe_budget=None, linked_families=None,
                     add_families=None, source_refs=None, add_source_refs=None,
                     add_lessons=None, reopen_when=None, topic=None, public_query=None,
                     set_active=False):
    root = Path(root)
    did = str(direction_id or '').strip()
    if not did:
        raise ValueError('direction id must not be empty')
    if status is not None:
        st_norm = str(status).strip().lower()
        if st_norm not in VALID_DIRECTION_STATUSES:
            raise ValueError('Invalid direction status %r; expected one of %s' % (status, VALID_DIRECTION_STATUSES))
    else:
        st_norm = None

    pol = load_policy(root)
    def_pb = max(1, int(pol.get('default_direction_probe_budget') or 3))
    need_completed_snap = bool(set_active or st_norm in ('probing', 'active', 'exhausted', 'parked'))
    snap_dir = analyze(root) if need_completed_snap else {}
    cur_completed = int(
        snap_dir.get('direction_events_count')
        if snap_dir.get('direction_events_count') is not None
        else (snap_dir.get('completed_experiments') or 0)
    )

    lock_path = root / ('.' + DIRECTIONS_FILE + '.lock')
    with _locked_path(lock_path):
        doc = load_directions(root)
        if doc is None:
            doc = {
                'schema': 'lemvo-directions',
                'schema_version': LEGACY_SNAPSHOT_SCHEMA_VERSION,
                'topic': '',
                'active_direction_id': None,
                'directions': [],
                'pivot_history': [],
                'updated_utc': now_utc(),
            }
        if topic is not None and str(topic).strip():
            doc['topic'] = str(topic).strip()

        dirs = list(doc.get('directions') or [])
        existing_idx = None
        for idx, item in enumerate(dirs):
            if item['id'] == did or item['id'].lower() == did.lower():
                existing_idx = idx
                break

        ts_now = now_utc()
        if existing_idx is not None:
            entry = dict(dirs[existing_idx])
            prev_st = entry.get('status')
        else:
            prev_st = None
            entry = _normalize_direction_entry({
                'id': did,
                'title': title or did,
                'priority': priority if priority is not None else (len(dirs) + 1),
                'status': st_norm or 'queued',
                'probe_budget': probe_budget if probe_budget is not None else def_pb,
                'created_utc': ts_now,
                'updated_utc': ts_now,
            }, default_priority=len(dirs) + 1, default_probe_budget=def_pb)

        if title is not None:
            entry['title'] = str(title).strip() or entry['id']
        if priority is not None:
            entry['priority'] = max(1, int(priority))
        if st_norm is not None:
            entry['status'] = st_norm
        elif set_active and entry.get('status') in ('queued', 'parked', 'exhausted'):
            entry['status'] = 'probing'
        if core_hypothesis is not None:
            entry['core_hypothesis'] = str(core_hypothesis).strip()
        if entry_probe is not None:
            entry['entry_probe'] = str(entry_probe).strip()
        if success_signal is not None:
            entry['success_signal'] = str(success_signal).strip()
        if exit_criteria is not None:
            entry['exit_criteria'] = str(exit_criteria).strip()
        if probe_budget is not None:
            entry['probe_budget'] = max(1, int(probe_budget))
        if linked_families is not None:
            entry['linked_families'] = _clean_str_list(linked_families, limit=24)
        if add_families:
            entry['linked_families'] = _clean_str_list(list(entry.get('linked_families') or []) + list(add_families), limit=24)
        if source_refs is not None:
            entry['source_refs'] = _clean_str_list(source_refs, limit=24)
        if add_source_refs:
            entry['source_refs'] = _clean_str_list(list(entry.get('source_refs') or []) + list(add_source_refs), limit=24)
        if add_lessons:
            entry['lessons'] = _clean_str_list(list(entry.get('lessons') or []) + list(add_lessons), limit=24)
        if reopen_when is not None:
            entry['reopen_when'] = str(reopen_when).strip()
        if public_query is not None:
            entry['public_query'] = str(public_query).strip()

        new_st = entry['status']
        cur_active_id = doc.get('active_direction_id')
        cur_active_entry = next((x for x in dirs if x['id'] == cur_active_id), None) if cur_active_id else None
        cur_active_live = bool(cur_active_entry and cur_active_entry.get('status') in ('probing', 'active'))
        promote_active = bool(
            set_active
            or (new_st in ('probing', 'active') and (not cur_active_id or not cur_active_live))
        )
        if (new_st in ('probing', 'active') and prev_st not in ('probing', 'active')) or (
            promote_active and new_st in ('probing', 'active') and doc.get('active_direction_id') != entry['id']
        ):
            entry['activation_epoch'] = _next_epoch(root, doc)
            entry['deactivation_epoch'] = None
            if set_active:
                for old in dirs:
                    if old['id'] != entry['id'] and old['id'] == doc.get('active_direction_id'):
                        old['deactivation_epoch'] = entry['activation_epoch']
                        old['exp_count_at_deactivation'] = cur_completed
                        if old['status'] in ('active', 'probing'):
                            old['status'] = 'parked'
            entry['exp_count_at_activation'] = cur_completed
            entry['exp_count_at_deactivation'] = None
        elif new_st in ('exhausted', 'parked') and prev_st not in ('exhausted', 'parked'):
            entry['deactivation_epoch'] = _next_epoch(root, doc)
            entry['exp_count_at_deactivation'] = cur_completed

        entry['updated_utc'] = ts_now
        if existing_idx is not None:
            dirs[existing_idx] = entry
        else:
            dirs.append(entry)

        if promote_active and new_st in ('probing', 'active'):
            doc['active_direction_id'] = entry['id']
        elif doc.get('active_direction_id') == entry['id'] and new_st in ('exhausted', 'parked'):
            live_others = [
                x for x in dirs
                if x['id'] != entry['id'] and x.get('status') in ('probing', 'active')
            ]
            if live_others:
                live_others.sort(key=lambda x: (-int(x.get('activation_epoch') or 0), int(x.get('priority') or 99), x['id']))
                doc['active_direction_id'] = live_others[0]['id']
            else:
                doc['active_direction_id'] = None

        indexed = list(enumerate(dirs))
        indexed.sort(key=lambda pair: (int(pair[1].get('priority') or 99), pair[0]))
        doc['directions'] = [pair[1] for pair in indexed]
        doc['updated_utc'] = ts_now
        atomic_write(root / DIRECTIONS_FILE, doc)
        return doc


def pivot_direction(root, from_id=None, to_id=None, from_status='exhausted',
                    to_status='probing', reason='', lessons=None,
                    reopen_when='', insightpro_checked=False, insightpro_status=None, expected_revision=None):
    root = Path(root)
    f_st = str(from_status or 'exhausted').strip().lower()
    t_st = str(to_status or 'probing').strip().lower()
    if f_st not in ('exhausted', 'parked'):
        raise ValueError('from_status must be exhausted or parked, got: %r' % from_status)
    if t_st not in ('probing', 'active'):
        raise ValueError('to_status must be probing or active, got: %r' % to_status)

    snap_dir = analyze(root)
    cur_completed = int(
        snap_dir.get('direction_events_count')
        if snap_dir.get('direction_events_count') is not None
        else (snap_dir.get('completed_experiments') or 0)
    )
    lock_path = root / ('.' + DIRECTIONS_FILE + '.lock')
    with _locked_path(lock_path):
        doc = load_directions(root)
        if doc is None or not doc.get('directions'):
            raise ValueError('No direction frontier found in %s' % (root / DIRECTIONS_FILE))
        if expected_revision and frontier_revision(doc) != expected_revision:
            raise ValueError('Stale pivot suggestion. The registry changed. Read direction-list for current alternatives.')
        dirs = list(doc['directions'])

        from_entry = None
        target_from = str(from_id or doc.get('active_direction_id') or '').strip()
        if target_from:
            for item in dirs:
                if item['id'] == target_from or item['id'].lower() == target_from.lower():
                    from_entry = item
                    break
            if from_id and from_entry is None:
                raise ValueError('Source direction not found: %s' % from_id)

        if from_id and doc.get('active_direction_id') and from_entry['id'] != doc['active_direction_id']:
            raise ValueError('Stale pivot: active direction has changed since this suggestion')
        to_entry = None
        to_raw = str(to_id or '').strip()
        if not to_raw or to_raw.lower() in ('next', 'auto'):
            cands = [
                d for d in dirs
                if d.get('status') == 'queued' and (from_entry is None or d['id'] != from_entry['id'])
            ]
            if cands:
                cands.sort(key=lambda d: (int(d.get('priority') or 99), d['id']))
                to_entry = cands[0]
        else:
            for item in dirs:
                if item['id'] == to_raw or item['id'].lower() == to_raw.lower():
                    to_entry = item
                    break

        if to_entry is None:
            raise ValueError('No queued target for auto pivot. Name a parked target explicitly to reopen (to=%r)' % to_id)
        if from_entry is not None and to_entry['id'] == from_entry['id']:
            raise ValueError('Cannot pivot direction %s to itself' % to_entry['id'])
        if (to_entry.get('status') in ('parked', 'exhausted') and not expected_revision
                and not to_entry.get('reopen_when') and any(d.get('status') == 'queued' for d in dirs)):
            raise ValueError('Target is no longer queued. To revisit it explicitly, use the current frontier revision or direction-upsert.')

        ts_now = now_utc()
        epoch = _next_epoch(root, doc)
        scoped_lessons = _clean_str_list(lessons or [], limit=24)
        if from_entry is not None:
            from_entry['status'] = f_st
            if scoped_lessons:
                from_entry['lessons'] = _clean_str_list(list(from_entry.get('lessons') or []) + scoped_lessons, limit=24)
            if str(reopen_when or '').strip():
                from_entry['reopen_when'] = str(reopen_when).strip()
            from_entry['deactivation_epoch'] = epoch
            from_entry['exp_count_at_deactivation'] = cur_completed
            from_entry['updated_utc'] = ts_now

        to_entry['activation_epoch'] = epoch
        to_entry['deactivation_epoch'] = None
        to_entry['status'] = t_st
        to_entry['exp_count_at_activation'] = cur_completed
        to_entry['exp_count_at_deactivation'] = None
        to_entry['updated_utc'] = ts_now

        doc['active_direction_id'] = to_entry['id']
        doc['updated_utc'] = ts_now
        allowed_ip_st = ('checked_hits', 'checked_empty', 'unavailable', 'not_checked')
        raw_ip_st = str(insightpro_status or '').strip().lower()
        if raw_ip_st in ('not_checked', 'unavailable'):
            eff_ip_status = raw_ip_st
        elif insightpro_checked or raw_ip_st in allowed_ip_st:
            reported = _inspect_insightpro_ledger_status(root)
            eff_ip_status = reported or 'not_checked'
            if raw_ip_st == 'checked_empty' and reported == 'checked_hits':
                eff_ip_status = 'not_checked'
        else:
            eff_ip_status = 'not_checked'
        eff_ip_checked = eff_ip_status in ('checked_hits', 'checked_empty')
        piv_hist = list(doc.get('pivot_history') or [])
        piv_hist.append({
            'ts': ts_now,
            'from_direction': from_entry['id'] if from_entry is not None else None,
            'to_direction': to_entry['id'],
            'from_status': f_st if from_entry is not None else None,
            'to_status': t_st,
            'reason': str(reason or '').strip(),
            'scoped_lessons': scoped_lessons,
            'insightpro_checked': eff_ip_checked,
            'insightpro_status': eff_ip_status,
        })
        doc['pivot_history'] = piv_hist[-40:]
        atomic_write(root / DIRECTIONS_FILE, doc)
        return doc


def _evaluate_direction_frontier(root, pol, families, completed_run_events):
    doc = load_directions(root)
    if doc is None:
        return {
            'exists': False,
            'topic': '',
            'active_direction_id': None,
            'active_direction': None,
            'queued_directions': [],
            'parked_directions': [],
            'exhausted_directions': [],
            'promoted_directions': [],
            'next_queued_direction': None,
            'pivot_count': 0,
            'pivot_suggested': False,
            'pivot_reasons': [],
            'pivot_escalation_armed': False,
        }

    raw_active_id = doc.get('active_direction_id')
    active_id = raw_active_id
    # Read-side consistency: if active_direction_id points to a parked/exhausted
    # entry (e.g. legacy file) while another direction is genuinely active/probing,
    # resolve to the live direction without discarding historical attribution windows.
    by_id_raw = {d['id']: d for d in doc['directions']}
    live_candidates = [d for d in doc['directions'] if d.get('status') in ('probing', 'active')]
    live_candidates.sort(key=lambda x: (-int(x.get('activation_epoch') or 0), int(x.get('priority') or 99), x['id']))
    stale_pointer_from = None
    if active_id:
        pointed = by_id_raw.get(active_id)
        if pointed is None or pointed.get('status') not in ('probing', 'active'):
            if live_candidates:
                stale_pointer_from = active_id
                active_id = live_candidates[0]['id']
    elif live_candidates:
        active_id = live_candidates[0]['id']

    enriched = []
    for d in doc['directions']:
        did_low = d['id'].lower()
        linked_low = set(f.lower() for f in (d.get('linked_families') or ()))
        exp_act = int(d.get('exp_count_at_activation') or 0)
        exp_deact = d.get('exp_count_at_deactivation')
        matched_evs = []
        prior_evs = []
        for ev in completed_run_events:
            ev_did = ev['direction_id'].lower()
            ev_fam = ev['family_id'].lower()
            belongs = False
            if ev_did:
                belongs = (ev_did == did_low)
            elif ev_fam == did_low or ev_fam in linked_low:
                belongs = True
            elif not linked_low and (d['id'] == active_id or exp_deact is not None or d.get('deactivation_epoch') is not None):
                belongs = True
            if not belongs:
                continue
            keys = ev.get('run_ids') or []
            index = doc.get('dispatch_epochs') or {}
            generation = min([index[k] for k in keys if type(index.get(k)) is int] or [doc.get('epoch', 0)])
            # Counts are retained only for legacy windows and rows without identity.
            start = d.get('activation_epoch')
            stop = d.get('deactivation_epoch')
            began = generation >= start if keys and type(start) is int else ev['seq_idx'] >= exp_act
            ended = generation >= stop if keys and type(stop) is int else (
                exp_deact is not None and ev['seq_idx'] >= int(exp_deact))
            if began and not ended:
                matched_evs.append(ev)
            else:
                prior_evs.append(ev)

        nb_evs = [ev for ev in matched_evs if not ev['is_baseline']]
        # Collapse observations only after assigning activation windows.
        groups = {}
        for ev in nb_evs:
            key = ev.get('attempt_key') or ('row', ev['seq_idx'])
            if key not in groups:
                groups[key] = dict(ev)
            else:
                for flag in ('bt', 'efficiency_win', 'positive_signal', 'probe_positive', 'observed_advance'):
                    groups[key][flag] = bool(groups[key].get(flag) or ev.get(flag))
        nb_evs = list(groups.values())
        cruns = len(nb_evs)
        bts = sum(1 for ev in nb_evs if ev['bt'])
        eff_wins = sum(1 for ev in nb_evs if ev['efficiency_win'])
        pos_sigs = sum(1 for ev in nb_evs if ev['positive_signal'])
        probe_pos = sum(1 for ev in nb_evs if ev['probe_positive'])
        non_bt_streak = 0
        for ev in reversed(nb_evs):
            if ev['positive_signal'] or (d['status'] == 'probing' and ev['probe_positive']):
                break
            non_bt_streak += 1

        matched_fams = [
            finfo for fid, finfo in families.items()
            if fid.lower() in linked_low and finfo.get('completed_runs', 0) > 0
        ]
        all_fams_sat = bool(
            len(nb_evs) >= int(pol.get('family_saturation_runs') or 5)
            and non_bt_streak >= int(pol.get('family_saturation_runs') or 5)
            and linked_low and matched_fams and all(
                finfo.get('status') in ('SATURATED', 'CLOSED') for finfo in matched_fams
            )
        )
        branch_ev_rows = [
            (
                str(ev.get('attempt_key') or ev.get('seq_idx') or ''),
                str(ev.get('exp_id') or ''),
                ev.get('metric'),
                bool(ev.get('bt')),
                bool(ev.get('positive_signal')),
                bool(ev.get('probe_positive')),
                bool(ev.get('efficiency_win')),
                bool(ev.get('is_baseline')),
            )
            for ev in matched_evs
        ]
        branch_ev_digest = _ev.digest([d['id'], d.get('status'), branch_ev_rows])[:24]
        item = dict(d)
        item.update({
            'total_runs': len(matched_evs),
            'completed_runs': cruns,
            'prior_window_runs': len(prior_evs),
            'breakthroughs': bts,
            'efficiency_gains': eff_wins,
            'positive_signals': pos_sigs,
            'observed_advances': sum(bool(ev.get('observed_advance')) for ev in nb_evs),
            'probe_positive_signals': probe_pos,
            'non_breakthrough_streak': non_bt_streak,
            'all_linked_families_saturated': all_fams_sat,
            'branch_evidence_digest': branch_ev_digest,
        })
        enriched.append(item)

    active_dir = None
    inactive_pointed_dir = None
    for item in enriched:
        if active_id and item['id'] == active_id:
            if item.get('status') in ('probing', 'active'):
                active_dir = item
            else:
                inactive_pointed_dir = item
            break
    if active_dir is None:
        live_enriched = [item for item in enriched if item.get('status') in ('probing', 'active')]
        if live_enriched:
            live_enriched.sort(key=lambda x: (-int(x.get('activation_epoch') or 0), int(x.get('priority') or 99), x['id']))
            active_dir = live_enriched[0]
            active_id = active_dir['id']
        else:
            active_id = None

    queued = sorted([d for d in enriched if d.get('status') == 'queued'], key=lambda x: (int(x.get('priority') or 99), x['id']))
    parked = sorted([d for d in enriched if d.get('status') == 'parked'], key=lambda x: (int(x.get('priority') or 99), x['id']))
    exhausted = sorted([d for d in enriched if d.get('status') == 'exhausted'], key=lambda x: (int(x.get('priority') or 99), x['id']))
    promoted = sorted([d for d in enriched if d.get('status') == 'promoted'], key=lambda x: (int(x.get('priority') or 99), x['id']))

    has_backup = bool(queued)
    pivot_suggested = False
    pivot_reasons = []
    pivot_escalation_armed = False
    piv_thr = max(2, int(pol.get('direction_pivot_threshold') or 5))
    awaiting_direction_selection = False

    if active_dir is None:
        if queued:
            pivot_suggested = True
            pivot_reasons.append('no_active_direction_selected')
            awaiting_direction_selection = True
        elif inactive_pointed_dir is not None or parked or exhausted:
            # All recorded directions are parked/exhausted with no active successor.
            # Surface once via awaiting_direction_selection without pretending the parked route is active.
            pivot_suggested = True
            pivot_reasons.append('awaiting_direction_selection')
            awaiting_direction_selection = True
    else:
        st = active_dir.get('status')
        pb = max(1, int(active_dir.get('probe_budget') or pol.get('default_direction_probe_budget') or 3))
        cruns = int(active_dir.get('completed_runs') or 0)
        nbt = int(active_dir.get('non_breakthrough_streak') or 0)
        has_probe_pos = bool(int(active_dir.get('probe_positive_signals') or 0) > 0)
        if st in ('exhausted', 'parked'):
            pivot_suggested = True
            pivot_reasons.append('active_direction_marked_%s' % st)
            pivot_escalation_armed = bool(has_backup)
        elif st == 'probing' and cruns >= pb and not has_probe_pos:
            pivot_suggested = True
            pivot_reasons.append('probe_budget_reached(%d/%d with 0 positive signals)' % (cruns, pb))
            pivot_escalation_armed = bool(has_backup and cruns >= max(pb + 2, 5))
        elif st == 'probing' and has_probe_pos and nbt >= piv_thr:
            pivot_suggested = True
            pivot_reasons.append('probing_post_positive_stalled(streak=%d/%d after early positive)' % (nbt, piv_thr))
            pivot_escalation_armed = bool(has_backup and nbt >= max(2 * piv_thr, 8))
        elif st == 'active' and (nbt >= piv_thr or active_dir.get('all_linked_families_saturated')):
            pivot_suggested = True
            pivot_reasons.append('active_direction_saturated(streak=%d/%d)' % (nbt, piv_thr))
            pivot_escalation_armed = bool(has_backup and nbt >= max(2 * piv_thr, 8))

    return {
        'exists': True,
        'revision': frontier_revision(doc),
        'topic': doc.get('topic') or '',
        'active_direction_id': active_id,
        'active_direction': active_dir,
        'awaiting_direction_selection': awaiting_direction_selection,
        'stale_pointer_resolved_from': stale_pointer_from,
        'queued_directions': queued,
        'parked_directions': parked,
        'exhausted_directions': exhausted,
        'promoted_directions': promoted,
        'next_queued_direction': queued[0] if queued else None,
        'pivot_count': len(doc.get('pivot_history') or ()),
        'pivot_suggested': pivot_suggested,
        'pivot_reasons': pivot_reasons,
        'pivot_escalation_armed': pivot_escalation_armed,
        'evidence_review_due': bool(active_dir and active_dir.get('observed_advances')
                                    and not active_dir.get('breakthroughs')
                                    and active_dir.get('non_breakthrough_streak', 0) < piv_thr
                                    and active_dir['completed_runs'] >= 2 * piv_thr),
        'directions': enriched,
        'pivot_history': (doc.get('pivot_history') or [])[-10:],
    }


def build_branch_lineage(strategy, max_branches=6):
    """Build compact experimental lineage memory from existing directions, families, and contrasts."""
    if not isinstance(strategy, dict):
        return {'branches': [], 'open_contrasts': []}
    df = strategy.get('direction_frontier') or {}
    dirs = list(df.get('directions') or ()) if isinstance(df, dict) else []
    active_id = df.get('active_direction_id') if isinstance(df, dict) else None
    branches = []
    if dirs:
        status_rank = {'active': 0, 'probing': 1, 'promoted': 2, 'queued': 3, 'parked': 4, 'exhausted': 5}
        ordered = sorted(
            dirs,
            key=lambda d: (0 if d.get('id') == active_id else 1, status_rank.get(str(d.get('status') or ''), 9), int(d.get('priority') or 99), str(d.get('id') or '')),
        )
        for d in ordered[:max_branches]:
            item = {
                'id': str(d.get('id') or ''),
                'status': str(d.get('status') or 'unknown'),
                'active': bool(active_id and d.get('id') == active_id),
                'title': str(d.get('title') or '')[:90],
                'runs': int(d.get('completed_runs') or 0),
                'positives': int(d.get('positive_signals') or 0),
                'breakthroughs': int(d.get('breakthroughs') or 0),
                'stalled_streak': int(d.get('non_breakthrough_streak') or 0),
            }
            if d.get('core_hypothesis'):
                item['premise'] = str(d['core_hypothesis'])[:120]
            lessons = [str(x).strip() for x in (d.get('lessons') or ()) if str(x).strip()]
            if lessons:
                item['lesson'] = lessons[-1][:140]
            if d.get('reopen_when'):
                item['reopen_when'] = str(d['reopen_when'])[:100]
            branches.append(item)
    else:
        fams = strategy.get('families') or {}
        if isinstance(fams, dict):
            ordered_fams = sorted(
                ((fid, fd) for fid, fd in fams.items() if isinstance(fd, dict) and int(fd.get('completed_runs') or 0) > 0),
                key=lambda kv: (-int(kv[1].get('breakthroughs') or 0), -int(kv[1].get('completed_runs') or 0), kv[0]),
            )
            for fid, fd in ordered_fams[:max_branches]:
                branches.append({
                    'id': str(fid),
                    'status': str(fd.get('status') or 'ACTIVE').lower(),
                    'runs': int(fd.get('completed_runs') or 0),
                    'positives': int(fd.get('positive_signals') or 0),
                    'breakthroughs': int(fd.get('breakthroughs') or 0),
                    'tiers': list(fd.get('tiers') or ())[:4],
                })
    brief = strategy.get('evidence_brief') or {}
    contrasts = []
    for c in (brief.get('notable_contrasts') or ())[:3]:
        if isinstance(c, dict):
            contrasts.append({
                'id': str(c.get('id') or '')[:50],
                'scope': '/'.join(str(x) for x in (c.get('scope') or ())[:3])[:80],
                'value': c.get('value'),
                'delta': c.get('delta_vs_reference'),
                'outcome': str(c.get('outcome') or '')[:90],
            })
    return {
        'active_direction_id': active_id,
        'awaiting_direction_selection': bool(isinstance(df, dict) and df.get('awaiting_direction_selection')),
        'branches': branches,
        'open_contrasts': contrasts,
    }


def render_branch_lineage(lineage, max_chars=900):
    """Render compact branch lineage lines for Evolution/Discovery prompts."""
    if not isinstance(lineage, dict):
        return ''
    branches = lineage.get('branches') or []
    contrasts = lineage.get('open_contrasts') or []
    if not branches and not contrasts:
        return ''
    lines = ['BRANCH LINEAGE (facts from prior attempts; reopen or combine freely):']
    if lineage.get('awaiting_direction_selection'):
        lines.append('- No active direction currently selected (prior recorded routes are parked/exhausted).')
    for b in branches:
        tag = ('*' if b.get('active') else '') + str(b.get('status') or '?')
        seg = '- [%s] %s' % (tag, b.get('id') or '?')
        if b.get('title'):
            seg += ': ' + b['title']
        seg += ' (runs=%d, pos=%d, bt=%d' % (int(b.get('runs') or 0), int(b.get('positives') or 0), int(b.get('breakthroughs') or 0))
        if int(b.get('stalled_streak') or 0) > 0:
            seg += ', no_pos_streak=%d' % int(b['stalled_streak'])
        seg += ')'
        if b.get('lesson'):
            seg += ' | lesson: ' + b['lesson']
        if b.get('reopen_when'):
            seg += ' | reopen_when: ' + b['reopen_when']
        lines.append(seg)
    for c in contrasts:
        cseg = '- contrast %s [%s]' % (c.get('id') or '?', c.get('scope') or '?')
        if c.get('value') is not None:
            cseg += ' val=%s' % c['value']
        if c.get('delta') is not None:
            cseg += ' delta=%s' % c['delta']
        if c.get('outcome'):
            cseg += ' (%s)' % c['outcome']
        lines.append(cseg)
    text_out = '\n'.join(lines)
    return text_out if len(text_out) <= max_chars else text_out[:max_chars - 1].rstrip() + '…'


def analyze(root=Path('.')):
    root = Path(root)
    pol = load_policy(root)
    records = load_experiments(root)
    portfolio = load_json(root / PORTFOLIO_FILE, None)
    if not isinstance(portfolio, dict):
        portfolio = {}
    state = load_json(root / STRATEGY_STATE, {})
    if not isinstance(state, dict):
        state = {}
    taxonomies = load_failure_taxonomies(root)
    job_history = load_job_history(root)
    measured_rows = set()
    charter_inv = _charter_model_inventory(root)

    ledger_doc = load_hypothesis_ledger(root)
    pi_verdicts = load_pi_verdicts(root)

    declared_metrics = tuple(pol.get('declared_metrics') or ())
    dirs_by_metric_scope = {}
    for rec in records:
        if _is_engineering_smoke(rec) or _ev.invalid(rec) or _ev.pending(rec):
            continue
        rdir = _normalize_direction(rec.get('direction'))
        if rdir is None and isinstance(rec.get('higher_is_better'), bool):
            rdir = 'maximize' if rec.get('higher_is_better') else 'minimize'
        if not rdir:
            continue
        res_d = rec.get('result') if isinstance(rec.get('result'), dict) else {}
        ec = _ev.scope_contract(rec)
        sp = str(rec.get('split') or res_d.get('split') or 'default')
        _, mk, _ = _extract_observations(rec, declared_metrics=declared_metrics)
        if mk:
            dirs_by_metric_scope.setdefault((ec, sp, mk), set()).add(rdir)

    slots = portfolio.get('slots', {}) if isinstance(portfolio.get('slots'), dict) else {}
    explore_families = {}
    for slot_name, slot in slots.items():
        if not isinstance(slot, dict):
            continue
        sfam = slot.get('family') or slot.get('family_id')
        if sfam and slot_name == 'explore':
            explore_families[str(sfam)] = slot

    tier_counts = {t: 0 for t in VALID_TIERS}
    families = {}
    seen_fps = {}
    duplicate_warnings = []
    unreadable_result_warnings = []
    tier_audit_warnings = []
    retracted_ids = []
    fidelity_counts = {'real_or_standard': 0, 'toy_or_micro': 0}
    consecutive_toy_runs = 0
    effective_toy_streak = 0
    consecutive_non_diag_real = 0
    consecutive_real_non_diag_evals = 0
    recent_fidelity_window = []
    toy_reasons_recent = []
    eval_contracts_seen = []
    metric_scopes_seen = []
    consecutive_diagnostic_runs = 0
    diag_reasons_recent = []
    min_target_b = float(pol['target_min_model_b']) if pol.get('target_min_model_b') else 2.0
    observed_models_b_set = set()
    consecutive_small_model_runs = 0
    small_model_reasons_recent = []
    logged_job_keys = set()
    total_experiments = len(records)
    completed_experiments = 0
    retracted_experiments = 0
    unreadable_experiments = 0
    engineering_smoke_runs = 0
    pending_eval_runs = 0
    historical_unscored_job_rows = 0
    non_scalar_diagnostics = 0
    incremental_streak = 0
    direction = pol['direction']
    noise_band = pol['noise_band']

    anchors_by_scope = {}
    anchor_rows = {}
    observed_marks = {}
    implementation_issues = []
    unassigned_reports = []
    scope_baselines = {}
    scope_endpoint_baselines = {}
    primary_scope_key = None
    explicit_primary_metric = str(pol.get('primary_metric') or '').strip()
    observed_scope_meta = {}
    # Order-independent pre-scan of explicit non-generic metric names per (eval_contract, split)
    _GENERIC_METRIC_NAMES = frozenset(('metric', 'val_score', 'score', 'value', 'primary_metric'))
    explicit_names_by_split = {}
    for _r in records:
        if not isinstance(_r, dict) or _is_engineering_smoke(_r) or _is_retracted(_r):
            continue
        _mn = str(_r.get('metric_name') or '').strip()
        if _mn and _mn.lower() not in _GENERIC_METRIC_NAMES:
            _rd = _r.get('result') if isinstance(_r.get('result'), dict) else {}
            _ec = _ev.scope_contract(_r)
            _sp = str(_r.get('split') or _rd.get('split') or 'default')
            explicit_names_by_split.setdefault((_ec, _sp), set()).add(_mn)
    prediction_groups = {}
    generic_pred_registry = {}
    seen_logical_attempts = {}
    logged_result_stems = set()
    tension_anomalies = []
    dose_mismatch_warnings = []
    informative_scientific_signals = {
        'efficiency_gains': [],
        'conditioned_negatives': [],
        'mechanism_isolations': [],
    }
    if 'last_idea_checkpoint_exp_count' in state:
        last_ic_exp_count = int(state.get('last_idea_checkpoint_exp_count') or 0)
    elif str(state.get('macro_review_mode') or '').lower() == 'gate':
        last_ic_exp_count = int(state.get('last_macro_review_exp_count') or 0)
    else:
        last_ic_exp_count = 0
    non_t0_logical_keys_since_ic = []
    recent_tiers_since_ic = []
    recent_bt_since_ic = []
    consecutive_smoke_fail_keys = []
    consecutive_smoke_fail_families = []
    smoke_fail_reasons_recent = []
    completed_run_events = []

    def _register_prediction_attempt(rec_obj, fam_name, tier_val, exp_name, split_val, m_val, m_name, bt_flag, diag_flag, charter_info, is_dup=False, anchor_val=None, anchor_exp=None, anchor_fam=None, anchor_row=None):
        pid, pclaim = infer_prediction_group(
            rec_obj, fam=fam_name, explicit_ledger=ledger_doc, existing_generic=generic_pred_registry
        )
        pg = prediction_groups.setdefault(pid, {
            'prediction_id': pid,
            'claim': pclaim,
            'families': [],
            'exp_ids': [],
            'logical_exp_ids': [],
            'logical_attempts': 0,
            'diagnostic_attempts': 0,
            'quality_breakthroughs': 0,
            'charter_target_met': False,
            'positive_ci_splits': [],
            'efficiency_gains': [],
            'cost_notes': [],
            'quality_or_zero_switch_failures': 0,
            'status': 'ACTIVE',
            'evidence_digest': '',
            'reopen_approved': False,
        })
        if fam_name and fam_name not in pg['families']:
            pg['families'].append(fam_name)
        if exp_name not in pg['exp_ids']:
            pg['exp_ids'].append(exp_name)
        if rec_obj.get('reopen_hypothesis') is True or rec_obj.get('reopen_approved') is True:
            pg['reopen_approved'] = True
        raw_base = re.sub(r'[-_](?:v\d+|retry\d*)$', '', str(exp_name).lower())
        prior_status = seen_logical_attempts.get((pid, raw_base))
        is_oom_retry = (
            raw_base != str(exp_name).lower()
            and prior_status is not None
            and any(tok in prior_status for tok in ('oom', 'fail', 'crash', 'timeout', 'error'))
        )
        rec_st_blob = ' '.join(str(rec_obj.get(k) or '') for k in ('status', 'outcome', 'verdict', 'detail')).lower()
        if not is_dup and not is_oom_retry and exp_name not in pg['logical_exp_ids']:
            pg['logical_exp_ids'].append(exp_name)
            pg['logical_attempts'] += 1
            if diag_flag:
                pg['diagnostic_attempts'] += 1
        seen_logical_attempts[(pid, raw_base)] = rec_st_blob
        if bt_flag:
            pg['quality_breakthroughs'] += 1
        if charter_info.get('charter_pass'):
            pg['charter_target_met'] = True
        if charter_info.get('extra_forwards') is not None:
            pg['cost_notes'].append('%s:+%dfwd' % (exp_name, charter_info['extra_forwards']))
        if charter_info.get('efficiency_desc'):
            pg['efficiency_gains'].append('%s:%s' % (exp_name, charter_info['efficiency_desc']))
        fid_c, _ = classify_fidelity(rec_obj)
        ci_inf = _extract_ci_info(rec_obj)
        if ci_inf is not None and not _has_null_verdict(rec_obj) and not _is_explicit_false_flag(rec_obj.get('significant')) and not diag_flag and fid_c == 'real_or_standard':
            r_dir = _normalize_direction(rec_obj.get('direction')) or direction
            fav = (ci_inf[1] < 0.0) if r_dir == 'minimize' else (ci_inf[0] > 0.0)
            comp_ok = _comparator_matches_anchor(ci_inf[2], anchor_exp, anchor_fam, rec_obj, anchor_row)
            point_ok = True
            if anchor_val is not None and m_val is not None:
                point_ok = (m_val < anchor_val - 1e-12) if r_dir == 'minimize' else (m_val > anchor_val + 1e-12)
            if fav and comp_ok and point_ok:
                pg['positive_ci_splits'].append('%s(%s:%.4g)' % (exp_name, split_val, m_val if m_val is not None else 0.0))
        txt_blob = ' '.join(str(rec_obj.get(k) or '') for k in ('outcome', 'verdict', 'detail', 'summary')).lower()
        if (
            _QUALITY_FAIL_RE.search(txt_blob.upper())
            or re.search(r'(?:0/\d+\s*(?:switch|select|corr|pairs?)|0\s+of\s+\d+\s*(?:switch|select)|\d+/\d+\s*zero[-_\s]*switch|zero[-_\s]*switch|selected\s+0|no\s+refresh\s+selections?|all\s+fallback|(?<!no\s)(?<!zero\s)(?<!without\s)\bregression\b|strong[-_\s]+negative|collapse|no->yes)', txt_blob)
        ):
            pg['quality_or_zero_switch_failures'] += 1

    for rec in records:
        exp_id = _exp_identifier(rec)
        if exp_id and exp_id != 'unnamed':
            logged_job_keys.add(exp_id.lower())
        for lk in ('run_id', 'name', 'attempt_uid', 'run_uid', 'job_id'):
            lv = str(rec.get(lk) or '').strip().lower()
            if lv:
                logged_job_keys.add(lv)
        for pk in ('result_path', 'result_file', 'done_file'):
            pv = rec.get(pk)
            if isinstance(pv, str) and pv.strip():
                pp = Path(pv.strip())
                logged_result_stems.add(pp.stem.lower())
                if pp.name.lower() == 'summary.json' and pp.parent.name:
                    logged_result_stems.add(pp.parent.name.lower())
        art_refs = rec.get('artifact_refs')
        if isinstance(art_refs, list):
            for ap in art_refs:
                if isinstance(ap, str) and ap.strip().lower().endswith('.json'):
                    app = Path(ap.strip())
                    logged_result_stems.add(app.stem.lower())
                    if app.name.lower() == 'summary.json' and app.parent.name:
                        logged_result_stems.add(app.parent.name.lower())
        if rec.get('_unresolved_retraction'):
            implementation_issues.append({'exp_id': exp_id, 'reason': 'unresolved_retraction',
                                          'keys': rec['_unresolved_retraction']})
            continue
        if _ev.metric_conflict(rec):
            implementation_issues.append({'exp_id': exp_id, 'reason': 'conflicting_primary_metric'})
            continue
        if rec.get('_reference_error'):
            implementation_issues.append({'exp_id': exp_id, 'reason': rec['_reference_error'],
                                          'keys': [_ev.reference_id(rec)]})
        if _ev.disputed(rec):
            implementation_issues.append({'exp_id': exp_id, 'reason': 'effective_config_mismatch',
                                          'keys': _ev.config_check(rec).get('conflicts', [])})
            continue
        tier, tier_src = infer_tier(rec)
        fam, _ = infer_family(rec)
        eng_smoke = _is_engineering_smoke(rec)
        diag_smoke = eng_smoke
        retracted = _is_retracted(rec)
        completed = is_completed(rec) and not diag_smoke

        if not diag_smoke:
            tier_counts[tier] += 1
            if tier_src.startswith('audited_from_'):
                tier_audit_warnings.append({
                    'exp_id': exp_id,
                    'claimed_tier': tier_src.split('_')[-1],
                    'audited_tier': tier,
                    'family_id': fam,
                })

        res_dict = rec.get('result') if isinstance(rec.get('result'), dict) else {}
        eval_contract = _ev.scope_contract(rec)
        split = str(rec.get('split') or res_dict.get('split') or 'default')

        metric, metric_name, collected_endpoints = _extract_observations(rec, declared_metrics=declared_metrics)
        if job_history and metric is not None and (completed or (eng_smoke and is_completed(rec))):
            measured_rows.add(id(rec))
        if metric is None and not diag_smoke and not retracted:
            note = _ev.unassigned_values(rec)
            if note:
                unassigned_reports.append(note)
        rec_explicit_dir = _normalize_direction(rec.get('direction'))
        if rec_explicit_dir is None and isinstance(rec.get('higher_is_better'), bool):
            rec_explicit_dir = 'maximize' if rec.get('higher_is_better') else 'minimize'
        generic_name = (
            not str(rec.get('metric_name') or '').strip()
            and metric_name in ('metric', 'val_score', 'score', 'value', 'primary_metric')
        )
        m_key = metric_name or 'metric'
        if generic_name:
            if pol.get('primary_metric'):
                m_key = pol['primary_metric']
            elif primary_scope_key and (primary_scope_key[0], primary_scope_key[1]) == (eval_contract, split):
                m_key = primary_scope_key[2]
            else:
                _split_explicit = explicit_names_by_split.get((eval_contract, split))
                if _split_explicit and len(_split_explicit) == 1:
                    m_key = next(iter(_split_explicit))
        scope_dirs = dirs_by_metric_scope.get((eval_contract, split, m_key), set())
        if rec_explicit_dir:
            rec_dir = rec_explicit_dir
        elif not pol.get('_explicit_direction') and len(scope_dirs) == 1:
            rec_dir = next(iter(scope_dirs))
        else:
            rec_dir = direction

        if not diag_smoke:
            cfg = rec.get('config') if isinstance(rec.get('config'), dict) else rec.get('params')
            fp = canonical_fingerprint(fam, cfg, eval_contract=eval_contract if eval_contract != 'default' else None) if isinstance(cfg, dict) and cfg else None
            if fp:
                if fp in seen_fps:
                    duplicate_warnings.append({
                        'exp_id': exp_id,
                        'matched_exp_id': seen_fps[fp],
                        'fingerprint': fp,
                        'basis': 'config_fingerprint',
                    })
                else:
                    seen_fps[fp] = exp_id
            else:
                dup_ref = _has_duplicate_marker(rec)
                if dup_ref:
                    duplicate_warnings.append({
                        'exp_id': exp_id,
                        'matched_exp_id': dup_ref,
                        'fingerprint': None,
                        'basis': 'explicit_or_text_duplicate_marker',
                    })

        finfo = families.setdefault(fam, {
            'family_id': fam,
            'runs': 0,
            'completed_runs': 0,
            'retracted_runs': 0,
            'unreadable_runs': 0,
            'smoke_runs': 0,
            'pending_eval_runs': 0,
            'real_scale_runs': 0,
            'has_observed_positive_delta': False,
            'has_verified_improvement': False,
            'real_run_seeds': [],
            'tiers': [],
            'best_metric': None,
            'best_by_scope': {},
            'best_metrics_by_name': {},
            'breakthroughs': 0,
            'charter_target_met': False,
            'verified_pass_runs': [],
            'cost_notes': [],
            'efficiency_gains': [],
            'recent_outcomes': [],
            'explicit_family_closed': False,
            'status': 'ACTIVE',
            'incubation_remaining': 0,
        })
        if not diag_smoke:
            finfo['runs'] += 1
            if tier not in finfo['tiers']:
                finfo['tiers'].append(tier)

        if not retracted and _is_explicit_family_closure(rec):
            finfo['explicit_family_closed'] = True
        elif not retracted and _is_explicit_family_reopen(rec):
            finfo['explicit_family_closed'] = False

        if retracted:
            retracted_experiments += 1
            finfo['retracted_runs'] += 1
            withdrawn = rec.get('_display_id') or exp_id
            if withdrawn not in retracted_ids:
                retracted_ids.append(withdrawn)
            continue

        if _ev.pending(rec):
            if _is_pending_eval_milestone(rec) or rec.get('evaluation_pending') or rec.get('status') == 'evaluation_pending':
                pending_eval_runs += 1
                finfo['pending_eval_runs'] += 1
            continue

        if eng_smoke:
            is_smoke_done = bool(is_completed(rec) or metric is not None)
            if is_smoke_done:
                engineering_smoke_runs += 1
                finfo['smoke_runs'] += 1
                v_up = str(rec.get('outcome') or rec.get('verdict') or '').upper()
                if _QUALITY_FAIL_RE.search(v_up) and not re.search(r'(?:^|[-_])(off|no_trigger)(?:$|[-_])', exp_id.lower()):
                    cc_smoke = _extract_charter_and_cost(rec)
                    _register_prediction_attempt(rec, fam, tier, exp_id, split, metric, m_key, False, True, cc_smoke)
            st_chk = ' '.join(str(rec.get(k) or '') for k in ('status', 'outcome', 'verdict')).lower()
            not_inflight_or_infra = not any(w in st_chk for w in _SMOKE_INFLIGHT_TOKENS)
            if (is_smoke_done or not_inflight_or_infra) and _is_candidate_smoke_failure(rec, exp_id, tier):
                s_lkey = _logical_run_key(exp_id, fam, rec)
                if s_lkey not in consecutive_smoke_fail_keys:
                    consecutive_smoke_fail_keys.append(s_lkey)
                if fam and fam not in consecutive_smoke_fail_families:
                    consecutive_smoke_fail_families.append(fam)
                smoke_fail_reasons_recent.append('%s(%s)' % (exp_id, fam))
            continue

        if completed:
            charter_cost = _extract_charter_and_cost(rec)
            if metric is None:
                if _is_pending_eval_milestone(rec):
                    pending_eval_runs += 1
                    finfo['pending_eval_runs'] += 1
                    continue
                if _is_historical_unscored_job_row(rec, fam):
                    historical_unscored_job_rows += 1
                    continue
                if _is_data_prep_milestone(rec, fam):
                    continue
                st_low = ' '.join(str(rec.get(k) or '') for k in ('status', 'outcome', 'verdict')).lower()
                is_diag_or_timing = bool(
                    _is_diagnostic_record(rec, fam=fam, fid_cls='real_or_standard', tier=tier)
                    or 'exploratory_diagnostic' in st_low
                    or 'exploratory_timing' in st_low
                    or charter_cost['efficiency_desc']
                )
                has_dir_tag = bool(str(rec.get('direction_id') or '').strip())
                out_low_qual = str(rec.get('outcome') or rec.get('verdict') or '').strip().lower()
                if is_diag_or_timing or (has_dir_tag and out_low_qual):
                    non_scalar_diagnostics += 1
                    if is_diag_or_timing:
                        consecutive_diagnostic_runs += 1
                        diag_reasons_recent.append(exp_id)
                        if charter_cost['efficiency_desc']:
                            finfo['efficiency_gains'].append('%s: %s' % (exp_id, charter_cost['efficiency_desc']))
                        _register_prediction_attempt(rec, fam, tier, exp_id, split, None, m_key, False, True, charter_cost)
                    if has_dir_tag and out_low_qual:
                        q_is_base = _ev.baseline(rec) or bool(tier == 'T0' and ('baseline' in exp_id.lower() or 'baseline' in fam.lower() or 'baseline' in out_low_qual))
                        q_pos = bool(
                            charter_cost['charter_pass']
                            or charter_cost['efficiency_desc']
                            or _is_probe_positive_text(rec, out_low_qual)
                        )
                        completed_run_events.append({
                            'seq_idx': len(completed_run_events),
                            'attempt_key': _ev.attempt_key(rec),
                            'exp_id': exp_id,
                            'family_id': fam,
                            'direction_id': str(rec.get('direction_id') or '').strip(),
                            'tier': tier,
                            'metric': None,
                            'qualitative': True, 'run_ids': sorted(_ev.run_ids(rec)),
                            'is_baseline': q_is_base,
                            'bt': False,
                            'efficiency_win': bool(charter_cost['efficiency_desc']),
                            'charter_pass': bool(charter_cost['charter_pass']),
                            'positive_signal': bool(charter_cost['charter_pass'] or charter_cost['efficiency_desc']),
                            'probe_positive': q_pos,
                            'outcome': str(rec.get('outcome') or rec.get('verdict') or ''),
                        })
                    continue
                unreadable_experiments += 1
                finfo['unreadable_runs'] += 1
                unreadable_result_warnings.append({
                    'exp_id': exp_id,
                    'family_id': fam,
                    'status': rec.get('status') or rec.get('outcome'),
                    'top_keys': sorted(list(rec.keys())),
                    'result_keys': sorted(list(res_dict.keys())) if res_dict else [],
                    'metrics_keys': sorted(list(rec['metrics'].keys())) if isinstance(rec.get('metrics'), dict) else [],
                })
                continue
            completed_experiments += 1
            finfo['completed_runs'] += 1
            ec_label = str(rec.get('eval_contract') or res_dict.get('eval_contract') or rec.get('eval_contract_ref') or '').strip()
            if ec_label and ec_label.lower() != 'default' and ec_label not in eval_contracts_seen:
                eval_contracts_seen.append(ec_label)
            scope_tag = '%s|%s' % (ec_label.lower() or 'default', str(m_key or 'metric').lower())
            if scope_tag != 'default|metric' and scope_tag not in metric_scopes_seen:
                metric_scopes_seen.append(scope_tag)
            fid_cls, fid_reason = classify_fidelity(rec)
            diag_rec = _is_diagnostic_record(rec, fam=fam, fid_cls=fid_cls, tier=tier)
            fidelity_counts[fid_cls] = fidelity_counts.get(fid_cls, 0) + 1
            recent_fidelity_window.append(fid_cls)
            if len(recent_fidelity_window) > 8:
                recent_fidelity_window = recent_fidelity_window[-8:]
            if fid_cls == 'toy_or_micro':
                consecutive_toy_runs += 1
                effective_toy_streak += 1
                consecutive_non_diag_real = 0
                consecutive_real_non_diag_evals = 0
                toy_reasons_recent.append('%s(%s)' % (exp_id, fid_reason))
            else:
                consecutive_toy_runs = 0
                if not diag_rec:
                    if tier != 'T0':
                        consecutive_non_diag_real += 1
                    if (
                        str(rec.get('move') or '').strip().lower() != 'baseline'
                        and 'baseline' not in exp_id.lower()
                        and 'baseline' not in str(rec.get('outcome') or '').lower()
                    ):
                        consecutive_real_non_diag_evals += 1
                else:
                    consecutive_real_non_diag_evals = 0
                if not diag_rec and (
                    tier in ('T2', 'T3') or consecutive_non_diag_real >= 2 or consecutive_real_non_diag_evals >= 2
                ):
                    effective_toy_streak = 0
                    recent_fidelity_window = []
            if diag_rec:
                consecutive_diagnostic_runs += 1
                diag_reasons_recent.append(exp_id)
            elif fid_cls == 'real_or_standard' and (tier in ('T1', 'T2', 'T3') or consecutive_real_non_diag_evals >= 2):
                consecutive_diagnostic_runs = 0
            rec_sizes_b = _record_model_sizes_b(rec)
            if rec_sizes_b:
                for bval in rec_sizes_b:
                    observed_models_b_set.add(bval)
                max_b = max(rec_sizes_b)
                if max_b < min_target_b:
                    consecutive_small_model_runs += 1
                    small_model_reasons_recent.append('%s(%.4gb)' % (exp_id, max_b))
                else:
                    consecutive_small_model_runs = 0

            prev_fbest = finfo['best_metrics_by_name'].get(m_key)
            if prev_fbest is None:
                finfo['best_metrics_by_name'][m_key] = metric
            elif rec_dir == 'minimize':
                finfo['best_metrics_by_name'][m_key] = min(prev_fbest, metric)
            else:
                finfo['best_metrics_by_name'][m_key] = max(prev_fbest, metric)

            f_scope_key = '%s|%s|%s' % (eval_contract, split, m_key)
            prev_scoped = finfo['best_by_scope'].get(f_scope_key)
            better_scoped = (
                prev_scoped is None
                or (metric < prev_scoped['value'] if rec_dir == 'minimize' else metric > prev_scoped['value'])
            )
            if better_scoped:
                finfo['best_by_scope'][f_scope_key] = {
                    'value': metric,
                    'exp_id': exp_id,
                    'eval_contract': eval_contract,
                    'split': split,
                    'metric_name': m_key,
                    'direction': rec_dir,
                    'fidelity': fid_cls,
                }
            if charter_cost['extra_forwards'] is not None:
                finfo['cost_notes'].append('%s: +%d extra_forwards' % (exp_id, charter_cost['extra_forwards']))
            if charter_cost['efficiency_desc']:
                finfo['efficiency_gains'].append('%s: %s' % (exp_id, charter_cost['efficiency_desc']))
            has_efficiency_win = bool(
                charter_cost['efficiency_desc']
                and not diag_rec
                and fid_cls == 'real_or_standard'
                and not _is_rejected_or_invalid_baseline(rec)
            )
            if charter_cost['charter_pass']:
                finfo['charter_target_met'] = True
                if exp_id not in finfo['verified_pass_runs']:
                    finfo['verified_pass_runs'].append(exp_id)

            if primary_scope_key is None or m_key == pol.get('primary_metric') or m_key == primary_scope_key[2]:
                if finfo['best_metric'] is None:
                    finfo['best_metric'] = metric
                elif rec_dir == 'minimize':
                    finfo['best_metric'] = min(finfo['best_metric'], metric)
                else:
                    finfo['best_metric'] = max(finfo['best_metric'], metric)

            scope_key = (eval_contract, split, m_key, rec_dir)
            smeta = observed_scope_meta.get(scope_key)
            if smeta is None:
                smeta = {
                    'eval_contract': eval_contract,
                    'split': split,
                    'metric_name': m_key,
                    'direction': rec_dir,
                    'count': 0,
                    'non_diag_count': 0,
                    'real_non_diag_count': 0,
                    'best': None,
                    'best_exp_id': None,
                }
                observed_scope_meta[scope_key] = smeta
            smeta['count'] += 1
            if not diag_rec:
                smeta['non_diag_count'] += 1
                if fid_cls == 'real_or_standard':
                    smeta['real_non_diag_count'] += 1
            if (
                smeta['best'] is None
                or (metric < smeta['best'] if rec_dir == 'minimize' else metric > smeta['best'])
            ):
                smeta['best'] = metric
                smeta['best_exp_id'] = exp_id
            if explicit_primary_metric and m_key == explicit_primary_metric:
                if primary_scope_key is None or primary_scope_key[2] != explicit_primary_metric:
                    primary_scope_key = scope_key
                else:
                    # Prefer real non-diagnostic heldout scopes deterministically over diagnostic/train ones.
                    _sp_ord = {'test': 0, 'dev500': 1, 'dev': 2, 'val': 3, 'default': 4, 'train': 9}
                    cur_m = observed_scope_meta.get(primary_scope_key, {})
                    cand_rank = (
                        0 if smeta['real_non_diag_count'] > 0 else (1 if smeta['non_diag_count'] > 0 else 2),
                        _sp_ord.get(str(split or '').lower(), 5),
                        scope_key,
                    )
                    cur_rank = (
                        0 if cur_m.get('real_non_diag_count', 0) > 0 else (1 if cur_m.get('non_diag_count', 0) > 0 else 2),
                        _sp_ord.get(str(primary_scope_key[1] or '').lower(), 5),
                        primary_scope_key,
                    )
                    if cand_rank < cur_rank:
                        primary_scope_key = scope_key

            cur_anchor = anchors_by_scope.get(scope_key)
            cur_row = anchor_rows.get(scope_key)
            cur_val = cur_anchor['value'] if cur_anchor else None
            cur_exp = cur_anchor['exp_id'] if cur_anchor else None
            cur_fam = cur_anchor['family_id'] if cur_anchor else None

            ep_scope = (eval_contract, split)
            ep_base = scope_endpoint_baselines.get(ep_scope)
            merged_endpoints = dict(collected_endpoints or {})
            merged_endpoints.update(_extract_cost_endpoints(rec))
            t_anom = _detect_tension_anomaly(
                rec, exp_id, fam, metric, m_key, rec_dir, cur_val, noise_band,
                merged_endpoints, ep_base,
            )
            if t_anom and not diag_rec and not _is_rejected_or_invalid_baseline(rec):
                tension_anomalies.append(t_anom)
            if t_anom and t_anom.get('kind') == 'primary_collapse':
                has_efficiency_win = False
            if has_efficiency_win:
                informative_scientific_signals['efficiency_gains'].append('%s(%s)' % (exp_id, charter_cost['efficiency_desc']))
            if fid_cls == 'real_or_standard' and not _is_rejected_or_invalid_baseline(rec):
                if _has_null_verdict(rec) and not diag_rec:
                    informative_scientific_signals['conditioned_negatives'].append('%s(%s=%.4g)' % (exp_id, m_key, metric))
                if tier in ('T2', 'T3') and ('ablat' in exp_id.lower() or 'detach' in exp_id.lower() or 'isolat' in exp_id.lower() or diag_rec):
                    informative_scientific_signals['mechanism_isolations'].append(exp_id)
            if ep_scope not in scope_endpoint_baselines and merged_endpoints and not _is_rejected_or_invalid_baseline(rec):
                scope_endpoint_baselines[ep_scope] = dict(merged_endpoints)

            bt = not _ev.baseline(rec) and is_breakthrough(
                rec, cur_val, noise_band, rec_dir,
                declared_metrics=declared_metrics,
                anchor_exp_id=cur_exp,
                anchor_family=cur_fam,
                anchor_row=cur_row,
            )
            dm_warn = _detect_dose_mismatch(
                rec, exp_id, fam, bt, diag_rec, fid_cls,
                min_train_ex=max(50, int(pol.get('min_nontrivial_train_examples') or 250)),
            )
            if dm_warn:
                dose_mismatch_warnings.append(dm_warn)
            if scope_key not in scope_baselines and not _is_rejected_or_invalid_baseline(rec):
                scope_baselines[scope_key] = metric
            row_ci_pos = False
            if fid_cls == 'real_or_standard' and not diag_rec:
                finfo['real_scale_runs'] += 1
                cfg_s = rec.get('config') if isinstance(rec.get('config'), dict) else {}
                for stag in _extract_seed_tags('%s %s %s' % (exp_id, rec.get('seed') or '', cfg_s.get('seed') or '')):
                    if stag not in finfo['real_run_seeds']:
                        finfo['real_run_seeds'].append(stag)
                base_val = scope_baselines.get(scope_key)
                strictly_better = bool(
                    base_val is not None and cur_anchor is not None and (
                        metric < base_val - 1e-12 if rec_dir == 'minimize' else metric > base_val + 1e-12
                    )
                )
                if strictly_better and not _has_null_verdict(rec) and not _is_rejected_or_invalid_baseline(rec):
                    finfo['has_observed_positive_delta'] = True
                sig_false = _is_explicit_false_flag(rec.get('significant'))
                ci_inf_fam = _extract_ci_info(rec)
                ci_comp_ok = bool(ci_inf_fam is not None and _comparator_matches_anchor(
                    ci_inf_fam[2], cur_exp, cur_fam, rec, cur_row))
                ci_point_ok = True
                if cur_val is not None:
                    ci_point_ok = (metric < cur_val - 1e-12) if rec_dir == 'minimize' else (metric > cur_val + 1e-12)
                ci_pos_fam = bool(
                    ci_inf_fam is not None and ci_comp_ok and ci_point_ok
                    and not _has_null_verdict(rec) and not sig_false and (
                        ci_inf_fam[1] < 0.0 if rec_dir == 'minimize' else ci_inf_fam[0] > 0.0
                    )
                )
                row_ci_pos = ci_pos_fam
                if bt or charter_cost['charter_pass'] or charter_cost['efficiency_desc'] or ci_pos_fam:
                    finfo['has_verified_improvement'] = True
                    finfo['has_observed_positive_delta'] = True
            is_dup_rec = any(d['exp_id'] == exp_id for d in duplicate_warnings)
            _register_prediction_attempt(
                rec, fam, tier, exp_id, split, metric, m_key, bt, diag_rec, charter_cost,
                is_dup=is_dup_rec, anchor_val=cur_val, anchor_exp=cur_exp, anchor_fam=cur_fam, anchor_row=cur_row,
            )
            out_low_dir = str(rec.get('outcome') or rec.get('verdict') or '').strip().lower()
            is_baseline_row = _ev.baseline(rec) or bool(
                tier == 'T0' and (
                    'baseline' in exp_id.lower() or 'baseline' in fam.lower() or 'baseline' in out_low_dir
                )
            )
            # An improving measured series can merit another experiment even
            # before a confirmatory claim is warranted. Keep a separate high-water
            # mark so repeating a value cannot reset stagnation indefinitely.
            comparable = bool(not rec.get('_reference_error') and fid_cls == 'real_or_standard' and not diag_rec
                              and not is_dup_rec and not _has_duplicate_marker(rec)
                              and not _is_rejected_or_invalid_baseline(rec)
                              and not _has_null_verdict(rec) and not _ev.invalid(rec))
            prior_mark = observed_marks.get(scope_key)
            if prior_mark is None:
                prior_mark = _to_float(_ev.field(rec, 'baseline_metric'))
            gain = None if prior_mark is None else (prior_mark - metric if rec_dir == 'minimize' else metric - prior_mark)
            row_band = _to_float(rec.get('noise_band'))
            band = max(0.0, row_band if row_band is not None else noise_band or 0)
            advanced = bool(comparable and not is_baseline_row and gain is not None and gain > band + 1e-12)
            if comparable and (prior_mark is None or advanced or (is_baseline_row and gain and gain > 0)):
                observed_marks[scope_key] = metric
            elif prior_mark is not None:
                observed_marks.setdefault(scope_key, prior_mark)
            positive = not is_baseline_row and not rec.get('_reference_error') and bool(
                bt or has_efficiency_win or charter_cost['charter_pass'] or row_ci_pos or advanced)
            probe_pos = bool(positive or _is_probe_positive_text(rec, out_low_dir))
            completed_run_events.append({
                'seq_idx': len(completed_run_events),
                'attempt_key': _ev.attempt_key(rec),
                'exp_id': exp_id,
                'family_id': fam,
                'direction_id': str(rec.get('direction_id') or '').strip(),
                'tier': tier,
                'metric': metric,
                'qualitative': False,
                'is_baseline': is_baseline_row,
                'bt': bool(bt),
                'efficiency_win': bool(has_efficiency_win),
                'charter_pass': bool(charter_cost['charter_pass']),
                'positive_signal': positive,
                'observed_advance': advanced,
                **_ev.mini(rec, eval_contract, split, m_key, rec_dir, band,
                           _extract_ci(rec), merged_endpoints, charter_cost, diag_rec),
                'probe_positive': probe_pos,
                'outcome': str(rec.get('outcome') or rec.get('verdict') or ''),
            })
            slot_for_audit = explore_families.get(fam)
            audit_inc_budget = int(slot_for_audit.get('incubation_budget') or pol['incubation_budget']) if slot_for_audit else pol['incubation_budget']
            if (
                not diag_smoke
                and tier == 'T2'
                and not positive
                and finfo['breakthroughs'] == 0
                and finfo['completed_runs'] > (audit_inc_budget + pol['family_saturation_runs'])
            ):
                tier_counts['T2'] = max(0, tier_counts['T2'] - 1)
                tier = 'T1'
                tier_counts['T1'] += 1
                if 'T1' not in finfo['tiers']:
                    finfo['tiers'].append('T1')
                tier_audit_warnings.append({
                    'exp_id': exp_id,
                    'claimed_tier': 'T2',
                    'audited_tier': 'T1',
                    'family_id': fam,
                    'reason': 'same_family_post_saturation_churn',
                })
            finfo['recent_outcomes'].append({'bt': bt, 'progress': positive})

            if cur_anchor is None:
                if not _is_rejected_or_invalid_baseline(rec):
                    anchors_by_scope[scope_key] = {'value': metric, 'exp_id': exp_id, 'family_id': fam}
                    anchor_rows[scope_key] = rec
                if tier in ('T2', 'T3') and bt:
                    if fid_cls == 'toy_or_micro' or diag_rec:
                        incremental_streak += 1
                    else:
                        finfo['breakthroughs'] += 1
                        incremental_streak = 0
                elif charter_cost['charter_pass'] and bt and fid_cls == 'real_or_standard' and not diag_rec:
                    finfo['breakthroughs'] += 1
                    incremental_streak = 0
                elif tier in ('T2', 'T3'):
                    if fid_cls == 'toy_or_micro' or diag_rec:
                        incremental_streak += 1
                    elif (primary_scope_key is not None and scope_key == primary_scope_key) or len(anchors_by_scope) <= 1:
                        incremental_streak = 0
                    else:
                        incremental_streak += 1
                elif not (tier == 'T0' and ('baseline' in exp_id.lower() or exp_id == 'base') and completed_experiments <= 2):
                    if _is_rejected_or_invalid_baseline(rec) or (len(anchors_by_scope) > 1 and (fid_cls == 'toy_or_micro' or diag_rec)):
                        incremental_streak += 1
            elif bt or has_efficiency_win or advanced:
                if bt:
                    finfo['breakthroughs'] += 1
                    anchors_by_scope[scope_key] = {'value': metric, 'exp_id': exp_id, 'family_id': fam}
                    anchor_rows[scope_key] = rec
                incremental_streak = 0
            else:
                if tier in ('T2', 'T3'):
                    slot = explore_families.get(fam)
                    fam_inc_budget = int(slot.get('incubation_budget') or pol['incubation_budget']) if slot else pol['incubation_budget']
                    if fid_cls == 'toy_or_micro' or diag_rec:
                        incremental_streak += 1
                    elif finfo['completed_runs'] == 1:
                        incremental_streak = 0
                    elif finfo['completed_runs'] <= fam_inc_budget:
                        pass
                    else:
                        incremental_streak += 1
                else:
                    if not (tier == 'T0' and ('baseline' in exp_id.lower() or exp_id == 'base') and completed_experiments <= 2):
                        incremental_streak += 1

            # v3.1 proactive cadence and logical-deduped T1-window tracking since last verified checkpoint
            if completed_experiments > last_ic_exp_count and not diag_rec and tier != 'T0':
                if bt and fid_cls == 'real_or_standard':
                    non_t0_logical_keys_since_ic = []
                    recent_tiers_since_ic = []
                    recent_bt_since_ic = []
                else:
                    lkey = _logical_run_key(exp_id, fam, rec)
                    if lkey not in non_t0_logical_keys_since_ic:
                        non_t0_logical_keys_since_ic.append(lkey)
                        recent_tiers_since_ic.append(tier)
                        recent_bt_since_ic.append(bool(bt))
                    elif bt:
                        idx_lk = non_t0_logical_keys_since_ic.index(lkey)
                        recent_bt_since_ic[idx_lk] = True
            v_done_up = str(rec.get('outcome') or rec.get('verdict') or '').upper()
            if (bt and fid_cls == 'real_or_standard') or (
                not diag_rec
                and fid_cls == 'real_or_standard'
                and tier in ('T1', 'T2', 'T3')
                and not _is_rejected_or_invalid_baseline(rec)
                and not _QUALITY_FAIL_RE.search(v_done_up)
            ):
                consecutive_smoke_fail_keys = []
                consecutive_smoke_fail_families = []
                smoke_fail_reasons_recent = []

    for slot_name, slot in slots.items():
        if not isinstance(slot, dict):
            continue
        sfam = slot.get('family') or slot.get('family_id')
        if not sfam:
            continue
        sfam = str(sfam)
        families.setdefault(sfam, {
            'family_id': sfam,
            'runs': 0,
            'completed_runs': 0,
            'retracted_runs': 0,
            'unreadable_runs': 0,
            'smoke_runs': 0,
            'pending_eval_runs': 0,
            'real_scale_runs': 0,
            'has_observed_positive_delta': False,
            'has_verified_improvement': False,
            'real_run_seeds': [],
            'tiers': [slot.get('tier')] if slot.get('tier') in VALID_TIERS else [],
            'best_metric': None,
            'best_by_scope': {},
            'best_metrics_by_name': {},
            'breakthroughs': 0,
            'charter_target_met': False,
            'verified_pass_runs': [],
            'cost_notes': [],
            'efficiency_gains': [],
            'recent_outcomes': [],
            'explicit_family_closed': False,
            'status': 'ACTIVE',
            'incubation_remaining': 0,
        })

    # Order-independent primary_scope_key resolution: never promote a metric merely
    # because it happened to appear first in logs/experiments.jsonl. When no primary
    # metric is declared and multiple distinct metrics coexist, preserve them as
    # parallel scopes with primary_metric=None.
    _split_rank = {'test': 0, 'dev500': 1, 'dev': 2, 'val': 3, 'default': 4, 'train': 9}
    _COST_METRIC_RE = re.compile(r'(?:^|_)(?:latency|time|wall|runtime|throughput|vram|memory|mem|flops|cost|tokens_per_sec|sec_per_)(?:$|_|ms|sec|mb|gb)', re.I)
    if primary_scope_key is None and not explicit_primary_metric and observed_scope_meta:
        all_keys = list(observed_scope_meta.keys())
        distinct_metric_names = sorted({sk[2] for sk in all_keys if sk[2]})
        chosen_pool = None
        if len(distinct_metric_names) == 1:
            chosen_pool = all_keys
        else:
            non_cost_keys = [sk for sk in all_keys if not _COST_METRIC_RE.search(str(sk[2] or ''))]
            cost_only_others = [sk for sk in all_keys if _COST_METRIC_RE.search(str(sk[2] or ''))]
            non_cost_names = sorted({sk[2] for sk in non_cost_keys if sk[2]})
            if (len(non_cost_names) == 1 and cost_only_others
                    and any(observed_scope_meta[sk].get('non_diag_count', 0) > 0 for sk in non_cost_keys)):
                chosen_pool = non_cost_keys
        if chosen_pool:
            chosen_pool.sort(key=lambda sk: (
                0 if observed_scope_meta[sk].get('real_non_diag_count', 0) > 0 else (
                    1 if observed_scope_meta[sk].get('non_diag_count', 0) > 0 else 2),
                _split_rank.get(str(sk[1] or '').lower(), 5),
                sk,
            ))
            primary_scope_key = chosen_pool[0]

    parallel_scopes = []
    for sk in sorted(observed_scope_meta.keys()):
        sm = observed_scope_meta[sk]
        parallel_scopes.append({
            'eval_contract': sm['eval_contract'],
            'split': sm['split'],
            'metric_name': sm['metric_name'],
            'direction': sm['direction'],
            'count': sm['count'],
            'diagnostic_only': sm['non_diag_count'] == 0,
            'best': sm['best'],
            'best_exp_id': sm['best_exp_id'],
        })

    retired_set = {str(x) for x in (portfolio.get('retired_families') or []) if isinstance(x, str) and x.strip()}
    sat_runs = pol['family_saturation_runs']
    for fam, finfo in families.items():
        bbs = finfo.get('best_by_scope') or {}
        if bbs:
            prim_mk = primary_scope_key[2] if primary_scope_key else pol.get('primary_metric')
            cand_scopes = [v for v in bbs.values() if not prim_mk or v.get('metric_name') == prim_mk]
            if not cand_scopes:
                cand_scopes = list(bbs.values())
            real_scopes = [v for v in cand_scopes if v.get('fidelity') == 'real_or_standard']
            pool_scopes = real_scopes or cand_scopes
            prim_scope_str = '%s|%s|%s' % primary_scope_key[:3] if primary_scope_key else None
            if prim_scope_str and prim_scope_str in bbs and (not real_scopes or bbs[prim_scope_str].get('fidelity') == 'real_or_standard'):
                finfo['best_metric'] = bbs[prim_scope_str]['value']
            else:
                split_prio = {'test': 0, 'dev500': 1, 'dev': 2, 'val': 3, 'default': 4}
                pool_scopes.sort(key=lambda s: (
                    split_prio.get(str(s.get('split') or '').lower(), 5),
                    -s['value'] if s.get('direction') != 'minimize' else s['value'],
                ))
                finfo['best_metric'] = pool_scopes[0]['value']
            finfo['cross_scope_ambiguous'] = len({(v.get('eval_contract'), v.get('split')) for v in cand_scopes}) > 1
        slot = explore_families.get(fam)
        inc_budget = int(slot.get('incubation_budget') or pol['incubation_budget']) if slot else pol['incubation_budget']
        cruns = finfo['completed_runs']
        recent = finfo['recent_outcomes'][-sat_runs:]
        explicitly_closed = bool(
            (slot and str(slot.get('status') or '').lower() == 'closed')
            or finfo.get('explicit_family_closed')
            or fam in retired_set
        )
        has_t2_t3 = any(t in ('T2', 'T3') for t in finfo['tiers'])
        if explicitly_closed:
            finfo['status'] = 'CLOSED'
            finfo['incubation_remaining'] = 0
        elif slot and str(slot.get('status') or '').lower() != 'closed' and cruns < inc_budget:
            finfo['status'] = 'INCUBATING'
            finfo['incubation_remaining'] = max(0, inc_budget - cruns)
        elif has_t2_t3 and 0 < cruns < inc_budget:
            finfo['status'] = 'INCUBATING'
            finfo['incubation_remaining'] = max(0, inc_budget - cruns)
        elif cruns >= sat_runs and not any(x['progress'] for x in recent):
            finfo['status'] = 'SATURATED'
            finfo['incubation_remaining'] = 0
        else:
            finfo['status'] = 'ACTIVE'
            finfo['incubation_remaining'] = 0
        is_base_fam = _is_baseline_or_control_family(fam, finfo)
        finfo['is_baseline_or_control'] = is_base_fam
        fam_low_key = str(fam).lower()
        fam_ev_rows = [
            (
                str(ev.get('attempt_key') or ev.get('seq_idx') or ''),
                str(ev.get('exp_id') or ''),
                ev.get('metric'),
                bool(ev.get('bt')),
                bool(ev.get('positive_signal')),
                bool(ev.get('efficiency_win')),
            )
            for ev in completed_run_events
            if str(ev.get('family_id') or '').lower() == fam_low_key
        ]
        finfo['family_evidence_digest'] = _ev.digest([fam, finfo['status'], fam_ev_rows])[:24]
        finfo.pop('recent_outcomes', None)
        finfo.pop('explicit_family_closed', None)

    enriched_portfolio = dict(portfolio)
    saturated_explore_families = []
    if slots:
        enriched_slots = {}
        for sname, sdata in slots.items():
            if not isinstance(sdata, dict):
                continue
            item = dict(sdata)
            sfam = item.get('family') or item.get('family_id')
            if sfam and sfam in families:
                fstatus = families[sfam]['status']
                item['completed_runs'] = families[sfam]['completed_runs']
                item['incubation_remaining'] = families[sfam]['incubation_remaining']
                item['incubation_protected'] = (sname == 'explore' and fstatus == 'INCUBATING')
                item['slot_saturated_warning'] = (sname == 'explore' and fstatus == 'SATURATED')
                if item['slot_saturated_warning']:
                    saturated_explore_families.append(sfam)
            enriched_slots[sname] = item
        enriched_portfolio['slots'] = enriched_slots

    anchor_best = anchors_by_scope[primary_scope_key]['value'] if (primary_scope_key and primary_scope_key in anchors_by_scope) else None
    anchors_summary = {
        '%s|%s|%s|%s' % k: v for k, v in anchors_by_scope.items()
    }

    last_mr_count = int(state.get('last_macro_review_exp_count') or 0)
    thr = pol['macro_review_threshold']
    since_last_review = completed_experiments if last_mr_count <= 0 else max(0, completed_experiments - last_mr_count)
    streak_since_last_review = min(incremental_streak, since_last_review)
    armed = bool(
        pol['enabled']
        and thr > 0
        and streak_since_last_review >= thr
    )
    accounting = _job_accounting(root, job_history, records, measured_rows)
    # Preserve the historical scale audit only for projects with no ledger.
    # Never interleave execution telemetry with recorded observations, including
    # pending or withdrawn rows, or infer a measurement from a declared file.
    backfill_jobs = [j for j in job_history if not j.get('expected_delivery')] if not records else []
    telemetry_source = 'job_history' if backfill_jobs else 'experiments'

    if backfill_jobs:
        for job in backfill_jobs:
            jrec = _job_to_telemetry_record(root, job)
            j_exp_id = _exp_identifier(jrec)
            j_tier, _ = infer_tier(jrec)
            j_fam, _ = infer_family(jrec)
            j_fid_cls, j_fid_reason = classify_fidelity(jrec)
            j_diag = _is_diagnostic_record(jrec, fam=j_fam, fid_cls=j_fid_cls, tier=j_tier)
            fidelity_counts[j_fid_cls] = fidelity_counts.get(j_fid_cls, 0) + 1
            recent_fidelity_window.append(j_fid_cls)
            if len(recent_fidelity_window) > 8:
                recent_fidelity_window = recent_fidelity_window[-8:]
            if j_fid_cls == 'toy_or_micro':
                consecutive_toy_runs += 1
                effective_toy_streak += 1
                consecutive_non_diag_real = 0
                toy_reasons_recent.append('%s(%s)' % (j_exp_id, j_fid_reason))
            else:
                consecutive_toy_runs = 0
                if not j_diag and j_tier != 'T0':
                    consecutive_non_diag_real += 1
                if not j_diag and (j_tier in ('T2', 'T3') or consecutive_non_diag_real >= 2):
                    effective_toy_streak = 0
                    recent_fidelity_window = []
            if j_diag:
                consecutive_diagnostic_runs += 1
                diag_reasons_recent.append(j_exp_id)
            elif j_fid_cls == 'real_or_standard' and j_tier in ('T1', 'T2', 'T3'):
                consecutive_diagnostic_runs = 0
            jsizes = _record_model_sizes_b(jrec)
            if jsizes:
                for bval in jsizes:
                    observed_models_b_set.add(bval)
                max_b = max(jsizes)
                if max_b < min_target_b:
                    consecutive_small_model_runs += 1
                    small_model_reasons_recent.append('%s(%.4gb)' % (j_exp_id, max_b))
                else:
                    consecutive_small_model_runs = 0

    max_toy = max(1, int(pol.get('max_consecutive_toy_runs') or 6))
    allow_synth = bool(pol.get('allow_synthetic_campaign'))
    toy_streak_signal = max(consecutive_toy_runs, effective_toy_streak)
    raw_last_toy_gate = int(state.get('last_sandbox_gate_toy_count') or 0)
    last_sandbox_gate_toy_count = 0 if toy_streak_signal < raw_last_toy_gate else raw_last_toy_gate
    sandbox_retention_detected = bool(
        pol['enabled'] and not allow_synth and toy_streak_signal >= max_toy
    )
    sandbox_graduation_armed = bool(
        sandbox_retention_detected
        and (last_sandbox_gate_toy_count <= 0 or toy_streak_signal >= last_sandbox_gate_toy_count + 2)
    )

    max_diag = max(1, int(pol.get('max_consecutive_diagnostic_runs') or 8))
    raw_last_diag_gate = int(state.get('last_diagnostic_gate_count') or 0)
    last_diagnostic_gate_count = 0 if consecutive_diagnostic_runs < raw_last_diag_gate else raw_last_diag_gate
    diagnostic_churn_detected = bool(pol['enabled'] and consecutive_diagnostic_runs >= max_diag)
    diagnostic_churn_armed = bool(
        diagnostic_churn_detected
        and (last_diagnostic_gate_count <= 0 or consecutive_diagnostic_runs >= last_diagnostic_gate_count + 2)
    )

    max_small = max(1, int(pol.get('max_small_model_runs') or 5))
    allow_small = bool(pol.get('allow_small_model_campaign'))
    charter_avail = charter_inv.get('available_models_b') or []
    charter_feas = charter_inv.get('feasible_models_b') or []
    gpu_vram_gb = charter_inv.get('gpu_vram_gb')
    larger_feasible_available = bool(
        [b for b in charter_feas if b >= min_target_b]
        or pol.get('target_min_model_b')
        or (not charter_avail and (gpu_vram_gb is None or gpu_vram_gb >= 12))
    )
    raw_last_small_gate = int(state.get('last_small_model_gate_count') or 0)
    last_small_model_gate_count = 0 if consecutive_small_model_runs < raw_last_small_gate else raw_last_small_gate
    small_model_retention_detected = bool(
        pol['enabled'] and not allow_small and larger_feasible_available and consecutive_small_model_runs >= max_small
    )
    model_scale_graduation_armed = bool(
        small_model_retention_detected
        and (last_small_model_gate_count <= 0 or consecutive_small_model_runs >= last_small_model_gate_count + 2)
    )

    verdicts_by_pid = {}
    dormant_verdict_pids = set()
    for vdoc in pi_verdicts:
        if not isinstance(vdoc, dict):
            continue
        dec = vdoc.get('decision')
        tpid = vdoc.get('target_prediction_id')
        dpids = [d for d in (vdoc.get('dormant_prediction_ids') or []) if d]
        pres_pids = set(d for d in (vdoc.get('preserve_prediction_ids') or []) if d)
        for dpid in dpids:
            if dpid not in pres_pids:
                verdicts_by_pid[dpid] = vdoc
                dormant_verdict_pids.add(dpid)
        if tpid:
            if dec == 'DORMANT_AND_PIVOT':
                # Only mark target_prediction_id dormant when dormant_prediction_ids was omitted.
                if not dpids and tpid not in pres_pids:
                    verdicts_by_pid[tpid] = vdoc
                    dormant_verdict_pids.add(tpid)
            else:
                verdicts_by_pid[tpid] = vdoc
                if dec == 'ALLOW_BOUNDED_PROBE':
                    dormant_verdict_pids.discard(tpid)
    ledger_preds = (ledger_doc.get('predictions') or {}) if isinstance(ledger_doc, dict) else {}
    shared_budget = max(2, int(pol.get('shared_hypothesis_budget') or 4))

    review_required_groups = []
    dormant_groups = []
    promising_bounded_groups = []
    verified_pass_runs = []
    for finfo in families.values():
        for vr in (finfo.get('verified_pass_runs') or []):
            if vr not in verified_pass_runs:
                verified_pass_runs.append(vr)

    for pid, pg in prediction_groups.items():
        digest_src = {
            'attempts': pg['logical_exp_ids'],
            'positives': len(pg['positive_ci_splits']) + len(pg['efficiency_gains']) + pg['quality_breakthroughs'],
            'charter_target_met': pg['charter_target_met'],
            'failures': pg['quality_or_zero_switch_failures'],
        }
        pg['evidence_digest'] = hashlib.sha256(
            json.dumps(digest_src, sort_keys=True, separators=(',', ':')).encode('utf-8')
        ).hexdigest()[:16]
        has_positive = bool(
            pg['quality_breakthroughs'] > 0
            or pg['charter_target_met']
            or pg['positive_ci_splits']
            or pg['efficiency_gains']
        )
        vdoc = verdicts_by_pid.get(pid)
        lentry = ledger_preds.get(pid) if isinstance(ledger_preds, dict) else None
        is_dormant_verdict = bool(pid in dormant_verdict_pids and not pg['reopen_approved'])
        is_dormant_ledger = bool(
            isinstance(lentry, dict)
            and str(lentry.get('status') or '').upper() == 'DORMANT'
            and not pg['reopen_approved']
        )
        effective_budget = shared_budget
        if vdoc and vdoc.get('decision') == 'ALLOW_BOUNDED_PROBE':
            base_att = int(vdoc.get('at_attempts') or pg['logical_attempts'])
            extra_att = max(1, int(vdoc.get('bounded_extra_attempts') or 2))
            effective_budget = max(shared_budget, base_att + extra_att)
        pg['effective_budget'] = effective_budget

        if is_dormant_verdict or is_dormant_ledger:
            pg['status'] = 'DORMANT'
            dormant_groups.append(pid)
        elif pg['logical_attempts'] >= effective_budget and (not has_positive or pg['quality_or_zero_switch_failures'] >= 3):
            pg['status'] = 'REVIEW_REQUIRED'
            review_required_groups.append(pid)
        elif has_positive:
            pg['status'] = 'PROMISING_BOUNDED'
            promising_bounded_groups.append(pid)
        else:
            pg['status'] = 'ACTIVE'
        fam_objs = [families.get(f) for f in pg.get('families') or () if f in families]
        pg_fam_win = any(bool(fo.get('has_verified_improvement')) for fo in fam_objs if fo)
        pg_fam_obs = any(bool(fo.get('has_observed_positive_delta')) for fo in fam_objs if fo)
        pg['has_verified_improvement'] = bool(has_positive or pg_fam_win)
        pg['has_observed_positive_delta'] = bool(pg['has_verified_improvement'] or pg_fam_obs)

    exec_audit = audit_workspace_execution(root, logged_job_keys | logged_result_stems, logged_entries=records)
    direction_frontier = _evaluate_direction_frontier(root, pol, families, completed_run_events)

    # v3.1/v3.3 Proactive Ideation, T1-Quota, Tension Anomaly, and Paper-Matrix signals (advisory by default)
    effective_ic_mode = str(pol.get('idea_checkpoint_mode') or 'advisory').lower()
    if effective_ic_mode == 'auto':
        effective_ic_mode = 'advisory'
    explore_incubating = any(
        isinstance(sd, dict) and sd.get('incubation_protected')
        for sn, sd in ((enriched_portfolio.get('slots') or {}).items())
        if sn == 'explore'
    )
    ic_cadence_thr = int(pol.get('idea_cadence_logical_runs') or 0)
    non_t0_logical_cnt = len(non_t0_logical_keys_since_ic)
    idea_cadence_detected = bool(
        pol['enabled']
        and ic_cadence_thr > 0
        and non_t0_logical_cnt >= ic_cadence_thr
        and not explore_incubating
    )
    idea_cadence_armed = bool(idea_cadence_detected and effective_ic_mode == 'gate')

    t1_win_n = max(2, int(pol.get('t1_window_size') or 4))
    t1_min_cnt = max(2, int(pol.get('t1_lock_min_count') or 3))
    recent_win_tiers = recent_tiers_since_ic[-t1_win_n:]
    recent_win_bt = recent_bt_since_ic[-t1_win_n:]
    t1_win_count = sum(1 for t in recent_win_tiers if t == 'T1')
    t1_quota_detected = bool(
        pol['enabled']
        and len(recent_win_tiers) >= t1_win_n
        and t1_win_count >= t1_min_cnt
        and not any(recent_win_bt)
    )
    t1_quota_gate_armed = bool(t1_quota_detected and effective_ic_mode == 'gate')

    max_smoke_fails = max(2, int(pol.get('max_consecutive_smoke_failures') or 4))
    consecutive_smoke_failures = len(consecutive_smoke_fail_keys)
    raw_last_smoke_gate = int(state.get('last_idea_checkpoint_smoke_fail_count') or 0)
    last_smoke_fail_gate_count = 0 if consecutive_smoke_failures < raw_last_smoke_gate else raw_last_smoke_gate
    smoke_churn_detected = bool(pol['enabled'] and consecutive_smoke_failures >= max_smoke_fails)
    smoke_churn_armed = bool(
        smoke_churn_detected
        and effective_ic_mode == 'gate'
        and (last_smoke_fail_gate_count <= 0 or consecutive_smoke_failures >= last_smoke_fail_gate_count + max_smoke_fails)
    )

    tension_digest = hashlib.sha256(
        json.dumps([a['exp_id'] for a in tension_anomalies], sort_keys=True).encode('utf-8')
    ).hexdigest()[:16] if tension_anomalies else ''
    tension_anomaly_detected = bool(
        pol['enabled']
        and pol.get('tension_anomaly_enabled', True)
        and tension_anomalies
        and tension_digest != str(state.get('last_tension_anomaly_digest') or '')
    )
    tension_anomaly_armed = bool(tension_anomaly_detected and effective_ic_mode == 'gate')

    has_paper_matrix = _has_valid_paper_matrix_artifact(root, verified_pass_runs)
    pm_digest = hashlib.sha256(
        json.dumps(sorted(verified_pass_runs)).encode('utf-8')
    ).hexdigest()[:16] if verified_pass_runs else ''
    paper_matrix_detected = bool(
        pol['enabled']
        and pol.get('paper_matrix_enabled', True)
        and verified_pass_runs
        and not has_paper_matrix
        and pm_digest != str(state.get('last_paper_matrix_pass_digest') or '')
    )
    paper_matrix_armed = bool(paper_matrix_detected and effective_ic_mode == 'gate')

    pending_rej = state.get('pending_idea_gate_rejection')
    idea_gate_rejection_armed = bool(
        isinstance(pending_rej, dict)
        and pending_rej.get('errors')
        and int(pending_rej.get('retry_count') or 0) <= 2
    )

    research_constraints = parse_research_constraints(root)
    open_commitment = load_commitment_state(root)
    if open_commitment is None:
        open_commitment = backfill_commitment_from_turns(root, rc_data=research_constraints)
    supervisor_state = load_supervisor_state(root) or {}
    rev_map = (open_commitment or {}).get('revised_constraints') if isinstance((open_commitment or {}).get('revised_constraints'), dict) else {}
    rev_fps = set(str(x) for x in (supervisor_state.get('revised_blocker_fps') or ()) if x)
    if rev_map or rev_fps:
        for rec in research_constraints.get('constraints') or ():
            if not isinstance(rec, dict) or rec.get('protected'):
                continue
            rcid = str(rec.get('id') or '')
            rfp = str(rec.get('fingerprint') or '')
            if (rcid and rcid in rev_map) or (rfp and (rfp in rev_map or rfp in rev_fps)):
                rec['status'] = 'revised_exploratory'
                rec['revisable_in_exploration'] = False
                rec['needs_source_review'] = False
        for lk in ('active_blockers', 'runtime_blockers', 'revisable_blockers', 'protected_blockers'):
            research_constraints[lk] = [
                c for c in (research_constraints.get(lk) or ())
                if isinstance(c, dict) and c.get('status') not in _INACTIVE_CONSTRAINT_STATUSES
            ]
    turns_no_dec = int((open_commitment or {}).get('turns_without_decision_change') or 0)
    max_no_dec = max(1, int(pol.get('max_turns_without_decision_change') or 3))
    hist_tail = (open_commitment or {}).get('history_tail') if isinstance((open_commitment or {}).get('history_tail'), list) else []
    latest_hist = hist_tail[-1] if hist_tail and isinstance(hist_tail[-1], dict) else {}
    commit_blocker = (open_commitment or {}).get('blocking_constraint')
    if isinstance(commit_blocker, dict) and commit_blocker.get('statement'):
        active_blk = dict(commit_blocker)
        # Reconcile authority against current research-state.yaml constraints so user edits take precedence
        for c_item in research_constraints.get('constraints') or ():
            if (c_item.get('fingerprint') and c_item['fingerprint'] == active_blk.get('fingerprint')) or (
                c_item.get('id') and c_item['id'] == active_blk.get('id')
            ):
                merged_c = dict(c_item)
                if active_blk.get('status') == 'revised_exploratory' and not merged_c.get('protected'):
                    merged_c['status'] = 'revised_exploratory'
                    merged_c['revisable_in_exploration'] = False
                active_blk = merged_c
                break
        if (
            turns_no_dec == 0
            and latest_hist.get('evidence_changed')
            and not research_constraints.get('runtime_blockers')
            and not (open_commitment or {}).get('active_directive')
        ):
            active_blk = None
        elif (
            active_blk.get('status') == 'revised_exploratory'
            and not (open_commitment or {}).get('last_blocker_fp')
            and not (open_commitment or {}).get('active_directive')
        ):
            active_blk = None
    elif (open_commitment or {}).get('missing_answer') or (open_commitment or {}).get('last_blocker_fp'):
        miss_txt = str((open_commitment or {}).get('missing_answer') or '')
        miss_fp = str((open_commitment or {}).get('last_blocker_fp') or '')
        active_blk = match_constraint_for_text(research_constraints.get('constraints') or (), miss_txt, fp=miss_fp)
    elif research_constraints.get('runtime_blockers'):
        active_blk = dict(research_constraints['runtime_blockers'][0])
    else:
        active_blk = None
    blocker_fp = str((active_blk or {}).get('fingerprint') or '')
    if not blocker_fp and (open_commitment or {}).get('missing_answer'):
        blocker_fp = normalize_blocker_fingerprint(open_commitment.get('missing_answer'))
    action_streak = int((open_commitment or {}).get('repeated_action_streak') or 0)
    repeated_blocker_detected = bool(
        pol['enabled']
        and turns_no_dec >= max_no_dec
        and (bool(blocker_fp) or action_streak >= max_no_dec)
    )
    sv_seen = supervisor_state.get('seen_blocker_states') if isinstance(supervisor_state.get('seen_blocker_states'), dict) else {}
    sv_seen_stall = supervisor_state.get('seen_blocker_stall_versions') if isinstance(supervisor_state.get('seen_blocker_stall_versions'), dict) else {}
    cur_sv = int((open_commitment or {}).get('state_version') or 0)
    if isinstance(open_commitment, dict) and 'stall_version' in open_commitment and sv_seen_stall:
        cur_stall_ver = int(open_commitment.get('stall_version') or 0)
        stall_key = blocker_fp or ('act:' + str(open_commitment.get('action_fingerprint') or ''))
        sv_handled_stall = sv_seen_stall.get(stall_key) if stall_key else None
        repeated_blocker_armed = bool(
            repeated_blocker_detected
            and (sv_handled_stall is None or int(sv_handled_stall) < cur_stall_ver)
        )
    else:
        sv_handled_ver = sv_seen.get(blocker_fp) if blocker_fp else None
        repeated_blocker_armed = bool(
            repeated_blocker_detected
            and (sv_handled_ver is None or int(sv_handled_ver) < cur_sv)
        )

    return {
        'schema': 'lemvo-strategy-snapshot',
        'schema_version': LEGACY_SNAPSHOT_SCHEMA_VERSION,
        'strategy_version': VERSION,
        'total_experiments': total_experiments,
        'completed_experiments': completed_experiments,
        'retracted_experiments': retracted_experiments,
        'unreadable_experiments': unreadable_experiments,
        'engineering_smoke_runs': engineering_smoke_runs,
        'pending_eval_runs': pending_eval_runs,
        'historical_unscored_job_rows': historical_unscored_job_rows,
        'non_scalar_diagnostics': non_scalar_diagnostics,
        'retracted_ids': retracted_ids,
        'tier_counts': tier_counts,
        'incremental_streak': incremental_streak,
        'streak_since_last_review': streak_since_last_review,
        'macro_review_threshold': thr,
        'macro_review_mode': pol['macro_review_mode'],
        'shared_hypothesis_budget': shared_budget,
        'pi_arbiter_mode': pol.get('pi_arbiter_mode', 'off'),
        'noise_band_used': noise_band,
        'direction': primary_scope_key[3] if (not pol.get('_explicit_direction') and primary_scope_key) else direction,
        'primary_metric': primary_scope_key[2] if primary_scope_key else (explicit_primary_metric or None),
        'primary_metric_declared': bool(explicit_primary_metric),
        'parallel_scopes': parallel_scopes,
        'anchor_best': anchor_best,
        'anchors_by_scope': anchors_summary,
        'families': families,
        'prediction_groups': prediction_groups,
        'review_required_groups': review_required_groups,
        'dormant_groups': dormant_groups,
        'promising_bounded_groups': promising_bounded_groups,
        'verified_pass_runs': verified_pass_runs,
        'portfolio': enriched_portfolio,
        'duplicate_warnings': duplicate_warnings,
        'unreadable_result_warnings': unreadable_result_warnings,
        'tier_audit_warnings': tier_audit_warnings,
        'latest_failure_taxonomy': taxonomies[-1] if taxonomies else None,
        'last_macro_review_exp_count': last_mr_count,
        'macro_review_armed': armed,
        'fidelity_counts': fidelity_counts,
        'consecutive_toy_runs': consecutive_toy_runs,
        'max_consecutive_toy_runs': max_toy,
        'allow_synthetic_campaign': allow_synth,
        'toy_reasons_recent': toy_reasons_recent[-5:],
        'distinct_eval_contracts_count': len(eval_contracts_seen),
        'saturated_explore_families': saturated_explore_families,
        'last_sandbox_gate_toy_count': last_sandbox_gate_toy_count,
        'sandbox_retention_detected': sandbox_retention_detected,
        'sandbox_graduation_armed': sandbox_graduation_armed,
        'effective_toy_streak': effective_toy_streak,
        'recent_fidelity_window': recent_fidelity_window[-8:],
        **accounting,
        'telemetry_source': telemetry_source,
        'distinct_metric_scopes_count': len(metric_scopes_seen),
        'consecutive_diagnostic_runs': consecutive_diagnostic_runs,
        'max_consecutive_diagnostic_runs': max_diag,
        'diagnostic_reasons_recent': diag_reasons_recent[-5:],
        'last_diagnostic_gate_count': last_diagnostic_gate_count,
        'diagnostic_churn_detected': diagnostic_churn_detected,
        'diagnostic_churn_armed': diagnostic_churn_armed,
        'observed_models_b': sorted(observed_models_b_set),
        'charter_available_models_b': charter_avail,
        'charter_feasible_models_b': charter_feas,
        'charter_gpu_vram_gb': gpu_vram_gb,
        'min_target_model_b': min_target_b,
        'consecutive_small_model_runs': consecutive_small_model_runs,
        'max_small_model_runs': max_small,
        'allow_small_model_campaign': allow_small,
        'small_model_reasons_recent': small_model_reasons_recent[-5:],
        'last_small_model_gate_count': last_small_model_gate_count,
        'small_model_retention_detected': small_model_retention_detected,
        'model_scale_graduation_armed': model_scale_graduation_armed,
        'bundled_job_warnings': exec_audit['bundled_job_warnings'],
        'unharvested_eval_files': exec_audit['unharvested_eval_files'],
        'unvalidated_candidate_scripts': exec_audit['unvalidated_candidate_scripts'],
        'active_job_telemetry': exec_audit['active_job_telemetry'],
        'unstarted_queue_items': exec_audit['unstarted_queue_items'],
        'executable_options': exec_audit['executable_options'],
        'effective_idea_checkpoint_mode': effective_ic_mode,
        'ideation_tournament_enabled': bool(pol.get('ideation_tournament_enabled', False)),
        'last_idea_checkpoint_exp_count': last_ic_exp_count,
        'idea_cadence_threshold': ic_cadence_thr,
        'non_t0_logical_since_checkpoint': non_t0_logical_cnt,
        'explore_incubating': explore_incubating,
        'idea_cadence_detected': idea_cadence_detected,
        'idea_cadence_armed': idea_cadence_armed,
        't1_window_size': t1_win_n,
        't1_window_count': t1_win_count,
        't1_quota_detected': t1_quota_detected,
        't1_quota_gate_armed': t1_quota_gate_armed,
        'consecutive_smoke_failures': consecutive_smoke_failures,
        'max_consecutive_smoke_failures': max_smoke_fails,
        'consecutive_smoke_fail_families': consecutive_smoke_fail_families[-10:],
        'smoke_fail_reasons_recent': smoke_fail_reasons_recent[-6:],
        'last_idea_checkpoint_smoke_fail_count': last_smoke_fail_gate_count,
        'smoke_churn_detected': smoke_churn_detected,
        'smoke_churn_armed': smoke_churn_armed,
        'tension_anomalies': tension_anomalies[-8:],
        'tension_anomaly_digest': tension_digest,
        'tension_anomaly_detected': tension_anomaly_detected,
        'tension_anomaly_armed': tension_anomaly_armed,
        'dose_mismatch_warnings': dose_mismatch_warnings[-6:],
        'informative_scientific_signals': {
            k: v[-6:] for k, v in informative_scientific_signals.items()
        },
        'has_paper_matrix_artifact': has_paper_matrix,
        'paper_matrix_pass_digest': pm_digest,
        'paper_matrix_detected': paper_matrix_detected,
        'paper_matrix_armed': paper_matrix_armed,
        'pending_idea_gate_rejection': pending_rej if idea_gate_rejection_armed else None,
        'idea_gate_rejection_armed': idea_gate_rejection_armed,
        'max_turns_without_decision_change': max_no_dec,
        'supervisor_mode': pol.get('supervisor_mode', 'event_driven'),
        'supervisor_periodic_work_turns': int(pol.get('supervisor_periodic_work_turns') or 0),
        'research_constraints': research_constraints,
        'active_blocking_constraint': active_blk,
        'open_commitment': open_commitment,
        'turns_without_decision_change': turns_no_dec,
        'repeated_blocker_fingerprint': blocker_fp,
        'repeated_blocker_detected': repeated_blocker_detected,
        'repeated_blocker_armed': repeated_blocker_armed,
        'direction_events_count': len(completed_run_events),
        'evidence_brief': _ev.brief(completed_run_events, primary_scope_key,
                                    direction_frontier.get('active_direction_id'), implementation_issues,
                                    unassigned_reports),
        'implementation_issues': implementation_issues[-20:],
        'direction_frontier': direction_frontier,
        'direction_pivot_suggested': bool(direction_frontier['pivot_suggested']),
        'direction_pivot_escalation_armed': bool(direction_frontier['pivot_escalation_armed']),
        'direction_pivot_reasons': list(direction_frontier['pivot_reasons']),
    }


def render_ledger_text(snapshot, max_lines=32):
    tc = snapshot.get('tier_counts', {})
    lines = [
        'RESEARCH STRATEGY LEDGER (anti-incrementalism telemetry; read-only summary):',
        '- Totals: experiments=%d completed=%d retracted=%d | tiers T0=%d T1=%d T2=%d T3=%d | incremental_streak=%d (since_review=%d/%d) | mode=%s | macro_review_armed=%s' % (
            snapshot.get('total_experiments', 0),
            snapshot.get('completed_experiments', 0),
            snapshot.get('retracted_experiments', 0),
            tc.get('T0', 0), tc.get('T1', 0), tc.get('T2', 0), tc.get('T3', 0),
            snapshot.get('incremental_streak', 0),
            snapshot.get('streak_since_last_review', snapshot.get('incremental_streak', 0)),
            snapshot.get('macro_review_threshold', 0),
            snapshot.get('macro_review_mode', 'advisory'),
            'YES' if snapshot.get('macro_review_armed') else 'no',
        ),
    ]
    unreadable = snapshot.get('unreadable_result_warnings') or []
    if unreadable:
        lines.append('- UNREADABLE RESULTS WARNING (%d completed row(s) yielded metric=null): %s' % (
            len(unreadable),
            ', '.join('%s(result_keys=%s)' % (u['exp_id'], u.get('result_keys') or u.get('metrics_keys') or []) for u in unreadable[:3]),
        ))
    fams = list((snapshot.get('families') or {}).values())
    fams.sort(key=lambda f: (-f.get('runs', 0), f.get('family_id', '')))
    if fams:
        lines.append('- Family saturation (top %d):' % min(8, len(fams)))
        for f in fams[:8]:
            bm = '%.4g' % f['best_metric'] if isinstance(f.get('best_metric'), (int, float)) else 'none'
            extra = ' (incubating left=%d)' % f['incubation_remaining'] if f.get('status') == 'INCUBATING' else ''
            flags = []
            if f.get('charter_target_met'):
                flags.append('CHARTER_PASS=%s' % ','.join(f.get('verified_pass_runs') or []))
            if f.get('efficiency_gains'):
                flags.append(f['efficiency_gains'][-1])
            if f.get('cost_notes'):
                flags.append(f['cost_notes'][-1])
            bbs = f.get('best_by_scope') or {}
            if len(bbs) > 1:
                sc_str = ', '.join('%s=%.4g' % (sv.get('split'), sv.get('value')) for sv in list(bbs.values())[:3])
                flags.append('scopes=[%s]' % sc_str)
            flag_txt = (' | ' + '; '.join(flags)) if flags else ''
            lines.append('  * %s: runs=%d/%d tiers=%s best=%s breakthroughs=%d status=%s%s%s' % (
                f['family_id'], f['completed_runs'], f['runs'],
                ','.join(f.get('tiers') or ['?']), bm, f.get('breakthroughs', 0), f.get('status'), extra, flag_txt
            ))
    pgs = list((snapshot.get('prediction_groups') or {}).values())
    if pgs:
        prio = {'REVIEW_REQUIRED': 0, 'DORMANT': 1, 'PROMISING_BOUNDED': 2, 'ACTIVE': 3}
        pgs.sort(key=lambda g: (prio.get(g.get('status'), 4), -g.get('logical_attempts', 0), g.get('prediction_id', '')))
        lines.append('- Shared-prediction ledger (%d clusters; budget=%s):' % (len(pgs), snapshot.get('shared_hypothesis_budget', 4)))
        for g in pgs[:6]:
            sigs = []
            if g.get('charter_target_met'):
                sigs.append('CHARTER_MET')
            if g.get('positive_ci_splits'):
                sigs.append('pos_ci=%d' % len(g['positive_ci_splits']))
            if g.get('efficiency_gains'):
                sigs.append(g['efficiency_gains'][-1])
            if g.get('quality_or_zero_switch_failures'):
                sigs.append('qfail/noswitch=%d' % g['quality_or_zero_switch_failures'])
            sig_txt = (' | ' + ', '.join(sigs)) if sigs else ''
            lines.append('  * %s [%s]: attempts=%d/%d (diag=%d)%s' % (
                g['prediction_id'], g['status'], g['logical_attempts'], g.get('effective_budget', 4), g.get('diagnostic_attempts', 0), sig_txt
            ))
    fid = snapshot.get('fidelity_counts') or {}
    if fid.get('toy_or_micro', 0) > 0 or snapshot.get('sandbox_retention_detected'):
        recent_toy = ', '.join((snapshot.get('toy_reasons_recent') or [])[-3:])
        recent_note = (' | recent=' + recent_toy) if recent_toy else ''
        eff_toy = int(snapshot.get('effective_toy_streak') or snapshot.get('consecutive_toy_runs', 0))
        eff_note = (' | effective_streak=%d' % eff_toy) if eff_toy != int(snapshot.get('consecutive_toy_runs') or 0) else ''
        lines.append('- Fidelity & scale audit: real_scale=%d toy_or_micro=%d | consecutive_toy_streak=%d/%d%s | sandbox_graduation_armed=%s%s' % (
            fid.get('real_or_standard', 0),
            fid.get('toy_or_micro', 0),
            snapshot.get('consecutive_toy_runs', 0),
            snapshot.get('max_consecutive_toy_runs', 6),
            eff_note,
            'YES' if snapshot.get('sandbox_graduation_armed') else 'no',
            recent_note,
        ))
    if int(snapshot.get('consecutive_small_model_runs') or 0) > 0 or snapshot.get('small_model_retention_detected'):
        lines.append('- Model scale audit: observed_B=%s charter_feasible_B=%s | consecutive_small_model_streak=%d/%d | model_scale_graduation_armed=%s' % (
            snapshot.get('observed_models_b') or [],
            snapshot.get('charter_feasible_models_b') or [],
            snapshot.get('consecutive_small_model_runs', 0),
            snapshot.get('max_small_model_runs', 5),
            'YES' if snapshot.get('model_scale_graduation_armed') else 'no',
        ))
    if int(snapshot.get('consecutive_diagnostic_runs') or 0) >= 4 or snapshot.get('diagnostic_churn_detected'):
        lines.append('- Diagnostic churn audit: consecutive_diagnostic_runs=%d/%d | diagnostic_churn_armed=%s | metric_scopes=%d' % (
            snapshot.get('consecutive_diagnostic_runs', 0),
            snapshot.get('max_consecutive_diagnostic_runs', 8),
            'YES' if snapshot.get('diagnostic_churn_armed') else 'no',
            int(snapshot.get('distinct_metric_scopes_count') or 0),
        ))
    ec_count = int(snapshot.get('distinct_eval_contracts_count') or 0)
    ms_count = int(snapshot.get('distinct_metric_scopes_count') or 0)
    if ec_count >= 4:
        lines.append('- Eval-contract fragmentation warning: distinct_eval_contracts=%d (lock a fixed real-benchmark contract instead of rotating synthetic contracts)' % ec_count)
    elif ms_count >= 6:
        lines.append('- Metric-scope fragmentation warning: distinct_metric_scopes=%d (lock a fixed primary benchmark metric instead of rotating ad-hoc endpoints)' % ms_count)
    slots = (snapshot.get('portfolio') or {}).get('slots') or {}
    if slots:
        slot_strs = []
        for sname in ('exploit', 'explore'):
            s = slots.get(sname)
            if isinstance(s, dict) and (s.get('family') or s.get('family_id')):
                fam_lbl = s.get('family') or s.get('family_id')
                prot = ' [INCUBATION_PROTECTED]' if s.get('incubation_protected') else ''
                sat_warn = ' [SATURATED_EXPLORE_SLOT: review, revise, or close]' if s.get('slot_saturated_warning') else ''
                slot_strs.append('%s=%s(%s)%s%s' % (sname, fam_lbl, s.get('tier', '?'), prot, sat_warn))
        if slot_strs:
            lines.append('- Portfolio slots: ' + '; '.join(slot_strs))
    dups = snapshot.get('duplicate_warnings') or []
    if dups:
        tail = dups[-3:]
        lines.append('- Duplicate config warnings (%d): %s' % (
            len(dups),
            ', '.join('%s==%s' % (d['exp_id'], d['matched_exp_id']) for d in tail),
        ))
    audits = snapshot.get('tier_audit_warnings') or []
    if audits:
        tail = audits[-4:]
        lines.append('- Tier audit downgrades (%d): %s' % (
            len(audits),
            ', '.join('%s(%s->%s)' % (a['exp_id'], a['claimed_tier'], a['audited_tier']) for a in tail),
        ))
    tax = snapshot.get('latest_failure_taxonomy')
    if isinstance(tax, dict) and tax:
        lines.append('- Latest failure taxonomy (%s): %s | modes=%s' % (
            tax.get('turn_id', '?'),
            str(tax.get('summary', ''))[:160],
            json.dumps(tax.get('modes', []), ensure_ascii=False)[:180],
        ))
    bjw = snapshot.get('bundled_job_warnings') or []
    no_ms_bjw = [b for b in bjw if not b.get('has_milestone_source')]
    if no_ms_bjw:
        lines.append('- MILESTONE RECEIPT NOTICE (%d multi-arm/wait job(s) without progress/milestone source): %s' % (
            len(no_ms_bjw),
            ', '.join(str(b.get('run_id')) for b in no_ms_bjw[:3]),
        ))
    uhf = snapshot.get('unharvested_eval_files') or []
    if uhf:
        lines.append('- UNHARVESTED EVAL FILES (%d result(s) on disk not in logs): %s' % (
            len(uhf), ', '.join(uhf[:4]),
        ))
    uqi = snapshot.get('unstarted_queue_items') or []
    if uqi:
        lines.append('- UNSTARTED QUEUE ITEMS (0 sunk cost; cancellable/adjustable): %s' % (
            ', '.join(str(u.get('id')) for u in uqi[:5]),
        ))
    ucs = snapshot.get('unvalidated_candidate_scripts') or []
    if ucs:
        lines.append('- EXECUTABLE ALTERNATIVE AUDIT (coded candidate script(s) with 0 logged runs while >=1h baseline runs): %s' % ', '.join(ucs[:3]))
    ta = snapshot.get('tension_anomalies') or []
    if ta:
        lines.append('- TENSION ANOMALY (%d): %s' % (
            len(ta), '; '.join('%s(+%.4g but %s)' % (x['exp_id'], x['primary_delta'], ','.join(x['secondary_drops'])) for x in ta[-2:]),
        ))
    dmw = snapshot.get('dose_mismatch_warnings') or []
    if dmw:
        lines.append('- TRAINING DOSE MISMATCH (%d): %s' % (
            len(dmw), ', '.join('%s(train=%d vs eval=%d)' % (d['exp_id'], d['train_examples'], d['eval_units']) for d in dmw[-3:]),
        ))
    if snapshot.get('t1_quota_detected'):
        lines.append('- T1 QUOTA WARNING: %d/%d recent non-T0 runs are T1 sweeps with 0 breakthroughs (idea_checkpoint=%s)' % (
            snapshot.get('t1_window_count', 0), snapshot.get('t1_window_size', 4),
            'ARMED' if snapshot.get('t1_quota_gate_armed') else snapshot.get('effective_idea_checkpoint_mode', 'auto'),
        ))
    if snapshot.get('paper_matrix_armed') or snapshot.get('paper_matrix_detected'):
        lines.append('- PAPER MATRIX SIGNAL (%s): verified_pass_runs=%s (evidence matrix not yet drafted; researcher chooses timing)' % (
            'ARMED' if snapshot.get('paper_matrix_armed') else 'advisory',
            ','.join((snapshot.get('verified_pass_runs') or [])[:4]),
        ))
    iss = snapshot.get('informative_scientific_signals') or {}
    if any(iss.get(k) for k in ('efficiency_gains', 'conditioned_negatives', 'mechanism_isolations')):
        lines.append('- Non-leaderboard scientific progress: eff=%s | cond_neg=%s | isol=%s' % (
            ','.join((iss.get('efficiency_gains') or [])[-2:]) or '0',
            ','.join((iss.get('conditioned_negatives') or [])[-2:]) or '0',
            ','.join((iss.get('mechanism_isolations') or [])[-2:]) or '0',
        ))
    if int(snapshot.get('consecutive_smoke_failures') or 0) >= 2 or snapshot.get('smoke_churn_detected'):
        lines.append('- Smoke churn audit: consecutive_smoke_failures=%d/%d families=%d | smoke_churn_armed=%s | recent=%s' % (
            snapshot.get('consecutive_smoke_failures', 0),
            snapshot.get('max_consecutive_smoke_failures', 4),
            len(snapshot.get('consecutive_smoke_fail_families') or []),
            'YES' if snapshot.get('smoke_churn_armed') else 'no',
            ', '.join((snapshot.get('smoke_fail_reasons_recent') or [])[-4:]),
        ))
    if snapshot.get('repeated_blocker_detected') or int(snapshot.get('turns_without_decision_change') or 0) >= 2:
        blk = snapshot.get('active_blocking_constraint') or {}
        lines.append('- Commitment & constraint stall audit: turns_without_decision_change=%d/%d | armed=%s | blocker=[%s/%s] %s' % (
            int(snapshot.get('turns_without_decision_change') or 0),
            int(snapshot.get('max_turns_without_decision_change') or 3),
            'YES' if snapshot.get('repeated_blocker_armed') else 'no',
            blk.get('kind', '?'),
            blk.get('authority', '?'),
            str(blk.get('statement') or (snapshot.get('open_commitment') or {}).get('missing_answer') or '')[:140],
        ))
    df = snapshot.get('direction_frontier') or {}
    if df.get('exists'):
        ad = df.get('active_direction') or {}
        if ad:
            grad_note = ' [probe_positive_ready_to_promote]' if (ad.get('status') == 'probing' and (ad.get('probe_positive_signals') or 0) > 0) else ''
            lines.append('- Direction frontier: active=%s (%s | runs=%d | pb=%d)%s%s' % (
                ad.get('id'), ad.get('status'), int(ad.get('completed_runs') or 0),
                int(ad.get('probe_budget') or 3), grad_note,
                (' | exit=' + str(ad.get('exit_criteria'))[:90]) if ad.get('exit_criteria') else '',
            ))
        qd = df.get('queued_directions') or []
        if qd:
            lines.append('- Queued backup directions: ' + '; '.join(
                'P%d %s(%s)' % (int(x.get('priority') or 99), x.get('id'), str(x.get('title') or '')[:48])
                for x in qd[:3]
            ))
        exd = df.get('exhausted_directions') or []
        if exd:
            last_l = (exd[-1].get('lessons') or [''])[-1]
            lines.append('- Exhausted directions=%d%s' % (
                len(exd), (' | latest_lesson=' + str(last_l)[:110]) if last_l else '',
            ))
        if snapshot.get('direction_pivot_suggested'):
            lines.append('- DIRECTION PIVOT CHECK (%s): %s' % (
                'ESCALATED' if snapshot.get('direction_pivot_escalation_armed') else 'advisory',
                ', '.join(snapshot.get('direction_pivot_reasons') or []),
            ))
    if len(lines) > max_lines:
        lines = lines[:max_lines - 1] + ['  ... (full strategy snapshot in turn strategy-snapshot.json)']
    return '\n'.join(lines)


def _carry_v31_state_fields(old_state):
    if not isinstance(old_state, dict):
        old_state = {}
    return {
        'last_idea_checkpoint_exp_count': int(old_state.get('last_idea_checkpoint_exp_count') or 0),
        'last_idea_checkpoint_smoke_fail_count': int(old_state.get('last_idea_checkpoint_smoke_fail_count') or 0),
        'last_idea_checkpoint_turn_id': old_state.get('last_idea_checkpoint_turn_id'),
        'last_tension_anomaly_digest': str(old_state.get('last_tension_anomaly_digest') or ''),
        'last_paper_matrix_pass_digest': str(old_state.get('last_paper_matrix_pass_digest') or ''),
        'pending_idea_gate_rejection': old_state.get('pending_idea_gate_rejection'),
    }


def mark_macro_review(root, turn_id, exp_count=None, sandbox_gate_fired=False, toy_count=None,
                      model_scale_gate_fired=False, small_model_count=None,
                      diagnostic_gate_fired=False, diagnostic_count=None,
                      advisory_only=False):
    root = Path(root)
    snap = analyze(root)
    old_state = load_json(root / STRATEGY_STATE, {})
    if not isinstance(old_state, dict):
        old_state = {}
    prev_toy = int(old_state.get('last_sandbox_gate_toy_count') or 0)
    cur_toy = max(int(snap.get('consecutive_toy_runs') or 0), int(snap.get('effective_toy_streak') or 0))
    if cur_toy == 0:
        saved_toy_gate = 0
    elif sandbox_gate_fired:
        saved_toy_gate = int(toy_count) if toy_count is not None else cur_toy
    else:
        saved_toy_gate = 0 if cur_toy < prev_toy else prev_toy

    prev_small = int(old_state.get('last_small_model_gate_count') or 0)
    cur_small = int(snap.get('consecutive_small_model_runs') or 0)
    if cur_small == 0:
        saved_small_gate = 0
    elif model_scale_gate_fired:
        saved_small_gate = int(small_model_count) if small_model_count is not None else cur_small
    else:
        saved_small_gate = 0 if cur_small < prev_small else prev_small

    prev_diag = int(old_state.get('last_diagnostic_gate_count') or 0)
    cur_diag = int(snap.get('consecutive_diagnostic_runs') or 0)
    if cur_diag == 0:
        saved_diag_gate = 0
    elif diagnostic_gate_fired:
        saved_diag_gate = int(diagnostic_count) if diagnostic_count is not None else cur_diag
    else:
        saved_diag_gate = 0 if cur_diag < prev_diag else prev_diag

    count = int(exp_count) if exp_count is not None else snap['completed_experiments']
    carried = _carry_v31_state_fields(old_state)
    cur_smoke_fails = int(snap.get('consecutive_smoke_failures') or 0)
    if cur_smoke_fails < carried['last_idea_checkpoint_smoke_fail_count']:
        carried['last_idea_checkpoint_smoke_fail_count'] = 0
    # Advisory ticks must NEVER wash away v3.1 ideation checkpoints.
    if not advisory_only and count > carried['last_idea_checkpoint_exp_count']:
        carried['last_idea_checkpoint_exp_count'] = count
        carried['last_idea_checkpoint_turn_id'] = str(turn_id)
    doc = {
        'schema': 'lemvo-strategy-state',
        'schema_version': LEGACY_SNAPSHOT_SCHEMA_VERSION,
        'last_macro_review_exp_count': count,
        'last_macro_review_turn_id': str(turn_id),
        'incremental_streak': snap['incremental_streak'],
        'streak_since_last_review': max(0, snap['completed_experiments'] - count),
        'last_sandbox_gate_toy_count': saved_toy_gate,
        'consecutive_toy_runs': int(snap.get('consecutive_toy_runs') or 0),
        'effective_toy_streak': cur_toy,
        'last_small_model_gate_count': saved_small_gate,
        'consecutive_small_model_runs': cur_small,
        'last_diagnostic_gate_count': saved_diag_gate,
        'consecutive_diagnostic_runs': cur_diag,
        'macro_review_armed': False,
        'macro_review_mode': snap.get('macro_review_mode', 'advisory'),
        'tier_counts': snap['tier_counts'],
        'updated_utc': now_utc(),
    }
    doc.update(carried)
    atomic_write(root / STRATEGY_STATE, doc)
    return doc


def mark_idea_checkpoint(root, turn_id, exp_count=None, tension_digest=None, paper_matrix_digest=None):
    root = Path(root)
    snap = analyze(root)
    old_state = load_json(root / STRATEGY_STATE, {})
    if not isinstance(old_state, dict):
        old_state = {}
    count = int(exp_count) if exp_count is not None else snap['completed_experiments']
    doc = {
        'schema': 'lemvo-strategy-state',
        'schema_version': LEGACY_SNAPSHOT_SCHEMA_VERSION,
        'last_macro_review_exp_count': max(count, int(old_state.get('last_macro_review_exp_count') or 0)),
        'last_macro_review_turn_id': old_state.get('last_macro_review_turn_id') or str(turn_id),
        'last_idea_checkpoint_exp_count': count,
        'last_idea_checkpoint_smoke_fail_count': int(snap.get('consecutive_smoke_failures') or 0),
        'last_idea_checkpoint_turn_id': str(turn_id),
        'last_tension_anomaly_digest': tension_digest if tension_digest else str(old_state.get('last_tension_anomaly_digest') or ''),
        'last_paper_matrix_pass_digest': paper_matrix_digest if paper_matrix_digest else str(old_state.get('last_paper_matrix_pass_digest') or ''),
        'pending_idea_gate_rejection': None,
        'incremental_streak': snap['incremental_streak'],
        'streak_since_last_review': max(0, snap['completed_experiments'] - max(count, int(old_state.get('last_macro_review_exp_count') or 0))),
        'last_sandbox_gate_toy_count': int(old_state.get('last_sandbox_gate_toy_count') or 0),
        'consecutive_toy_runs': int(snap.get('consecutive_toy_runs') or 0),
        'effective_toy_streak': max(int(snap.get('consecutive_toy_runs') or 0), int(snap.get('effective_toy_streak') or 0)),
        'last_small_model_gate_count': int(old_state.get('last_small_model_gate_count') or 0),
        'consecutive_small_model_runs': int(snap.get('consecutive_small_model_runs') or 0),
        'last_diagnostic_gate_count': int(old_state.get('last_diagnostic_gate_count') or 0),
        'consecutive_diagnostic_runs': int(snap.get('consecutive_diagnostic_runs') or 0),
        'macro_review_armed': False,
        'macro_review_mode': snap.get('macro_review_mode', 'advisory'),
        'tier_counts': snap['tier_counts'],
        'updated_utc': now_utc(),
    }
    atomic_write(root / STRATEGY_STATE, doc)
    return doc


def record_idea_gate_rejection(root, turn_id, errors, mode=None, paper_matrix_digest=None, tension_digest=None):
    root = Path(root)
    snap = analyze(root)
    old_state = load_json(root / STRATEGY_STATE, {})
    if not isinstance(old_state, dict):
        old_state = {}
    prev_rej = old_state.get('pending_idea_gate_rejection')
    prev_cnt = int(prev_rej.get('retry_count') or 0) if isinstance(prev_rej, dict) else 0
    new_cnt = prev_cnt + 1
    doc = dict(old_state)
    doc['schema'] = 'lemvo-strategy-state'
    doc['schema_version'] = LEGACY_SNAPSHOT_SCHEMA_VERSION
    doc['updated_utc'] = now_utc()
    if new_cnt > 2:
        doc['pending_idea_gate_rejection'] = None
        doc['last_idea_checkpoint_exp_count'] = int(snap.get('completed_experiments') or 0)
        doc['last_idea_checkpoint_smoke_fail_count'] = int(snap.get('consecutive_smoke_failures') or 0)
        doc['last_idea_checkpoint_turn_id'] = str(turn_id)
        if mode == 'paper_matrix' or paper_matrix_digest:
            doc['last_paper_matrix_pass_digest'] = paper_matrix_digest or str(snap.get('paper_matrix_pass_digest') or '')
        if tension_digest:
            doc['last_tension_anomaly_digest'] = tension_digest
    else:
        doc['pending_idea_gate_rejection'] = {
            'turn_id': str(turn_id),
            'retry_count': new_cnt,
            'mode': str(mode or ''),
            'errors': [str(e)[:240] for e in (errors or ())[:6]],
            'recorded_utc': now_utc(),
        }
    atomic_write(root / STRATEGY_STATE, doc)
    return doc


def load_empirical_cards(root=Path('.')):
    p = Path(root) / EMPIRICAL_CARDS_FILE
    cards = []
    if not p.is_file():
        return cards
    try:
        for line in p.read_text(encoding='utf-8', errors='replace').splitlines():
            s = line.strip()
            if not s or not s.startswith('{'):
                continue
            try:
                obj = json.loads(s)
                if isinstance(obj, dict) and obj.get('card_id'):
                    cards.append(obj)
            except ValueError:
                continue
    except OSError:
        pass
    return cards


def distill_empirical_cards(root=Path('.'), snapshot=None, max_cards=24, max_chars=14000):
    """Distill compact empirical insights and anomaly/problem cards into `.lemvo-cards.jsonl`."""
    root = Path(root)
    snap = snapshot if isinstance(snapshot, dict) else analyze(root)
    existing = load_empirical_cards(root)
    agent_cards = [c for c in existing if c.get('author') == 'agent'][-10:]
    machine_cards = []
    ts = now_utc()

    vpass = snap.get('verified_pass_runs') or []
    fams = snap.get('families') or {}
    if vpass:
        machine_cards.append({
            'card_id': 'INSIGHT_VERIFIED_PASS',
            'kind': 'EMPIRICAL_INSIGHT',
            'author': 'distiller',
            'statement': 'Verified charter pass run(s): %s (anchor_best=%s, metric=%s).' % (
                ', '.join(vpass[:6]), snap.get('anchor_best'), snap.get('primary_metric'),
            ),
            'evidence_exp_ids': list(vpass[:6]),
            'scope': 'charter_verified',
            'updated_utc': ts,
        })

    for pid in (snap.get('promising_bounded_groups') or [])[:4]:
        pg = (snap.get('prediction_groups') or {}).get(pid) or {}
        det = (pg.get('efficiency_gains') or pg.get('positive_ci_splits') or [])[:3]
        machine_cards.append({
            'card_id': 'INSIGHT_PG_' + re.sub(r'[^a-zA-Z0-9_]+', '_', pid)[:40],
            'kind': 'EMPIRICAL_INSIGHT',
            'author': 'distiller',
            'statement': 'Promising signal on %s: %s.' % (pid, '; '.join(det) if det else (pg.get('claim') or 'positive bounded signal')),
            'evidence_exp_ids': list((pg.get('logical_exp_ids') or [])[-4:]),
            'scope': 'promising_bounded',
            'updated_utc': ts,
        })

    for ta in (snap.get('tension_anomalies') or [])[-4:]:
        if ta.get('kind') == 'primary_collapse':
            stmt = 'Primary metric %s collapsed (%+.4g) in %s (%s).' % (
                ta.get('primary_metric'), ta.get('primary_delta', 0.0), ta['exp_id'], ', '.join(ta.get('secondary_drops') or []),
            )
        else:
            stmt = 'Primary metric %s improved (+%.4g) in %s while secondary/guard metric(s) regressed (%s).' % (
                ta.get('primary_metric'), ta.get('primary_delta', 0.0), ta['exp_id'], ', '.join(ta.get('secondary_drops') or []),
            )
        machine_cards.append({
            'card_id': 'ANOMALY_TENSION_' + re.sub(r'[^a-zA-Z0-9_]+', '_', ta['exp_id'])[:36],
            'kind': 'ANOMALY_PROBLEM',
            'author': 'distiller',
            'statement': stmt,
            'evidence_exp_ids': [ta['exp_id']],
            'scope': ta.get('kind') or 'tension_tear',
            'updated_utc': ts,
        })

    for dmw in (snap.get('dose_mismatch_warnings') or [])[-3:]:
        machine_cards.append({
            'card_id': 'ANOMALY_DOSE_' + re.sub(r'[^a-zA-Z0-9_]+', '_', dmw['exp_id'])[:36],
            'kind': 'ANOMALY_PROBLEM',
            'author': 'distiller',
            'statement': 'Training dose mismatch in %s: only %d training examples used to evaluate against %d benchmark items.' % (
                dmw['exp_id'], dmw['train_examples'], dmw['eval_units'],
            ),
            'evidence_exp_ids': [dmw['exp_id']],
            'scope': 'dose_mismatch',
            'updated_utc': ts,
        })

    for did in (snap.get('dormant_groups') or [])[:5]:
        pg = (snap.get('prediction_groups') or {}).get(did) or {}
        machine_cards.append({
            'card_id': 'ANOMALY_DORMANT_' + re.sub(r'[^a-zA-Z0-9_]+', '_', did)[:36],
            'kind': 'ANOMALY_PROBLEM',
            'author': 'distiller',
            'statement': 'Dormant bottleneck on %s (%d logical attempts, %d quality/no-switch failures): mechanism stalled without verified gain.' % (
                pg.get('claim') or did, pg.get('logical_attempts', 0), pg.get('quality_or_zero_switch_failures', 0),
            ),
            'evidence_exp_ids': list((pg.get('logical_exp_ids') or [])[-4:]),
            'scope': 'stalled_mechanism',
            'updated_utc': ts,
        })

    sat_fams = [
        f for f in fams.values()
        if isinstance(f, dict) and f.get('status') == 'SATURATED' and not f.get('is_baseline_or_control')
    ]
    sat_fams.sort(key=lambda f: -int(f.get('completed_runs') or 0))
    for sf in sat_fams[:4]:
        machine_cards.append({
            'card_id': 'ANOMALY_SATURATED_' + re.sub(r'[^a-zA-Z0-9_]+', '_', sf['family_id'])[:36],
            'kind': 'ANOMALY_PROBLEM',
            'author': 'distiller',
            'statement': 'Family %s saturated after %d runs with best=%s (tiers=%s) vs anchor_best=%s.' % (
                sf['family_id'], sf.get('completed_runs', 0), sf.get('best_metric'), ','.join(sf.get('tiers') or []), snap.get('anchor_best'),
            ),
            'scope': 'saturated_family',
            'updated_utc': ts,
        })

    tax = snap.get('latest_failure_taxonomy')
    if isinstance(tax, dict) and tax.get('summary'):
        machine_cards.append({
            'card_id': 'ANOMALY_TAXONOMY_' + re.sub(r'[^a-zA-Z0-9_]+', '_', str(tax.get('turn_id') or 'latest'))[:32],
            'kind': 'ANOMALY_PROBLEM',
            'author': 'distiller',
            'statement': 'Failure taxonomy: %s (modes=%s).' % (
                str(tax.get('summary'))[:240],
                json.dumps(tax.get('modes') or [], ensure_ascii=False)[:220],
            ),
            'scope': 'failure_taxonomy',
            'updated_utc': ts,
        })

    if snap.get('t1_quota_detected'):
        machine_cards.append({
            'card_id': 'ANOMALY_T1_CHURN',
            'kind': 'ANOMALY_PROBLEM',
            'author': 'distiller',
            'statement': 'Recent non-T0 exploration stalled in T1 hyperparameter churn (%d/%d recent runs are T1 with 0 breakthroughs).' % (
                snap.get('t1_window_count', 0), snap.get('t1_window_size', 4),
            ),
            'scope': 'incremental_trap',
            'updated_utc': ts,
        })

    seen_ids = set()
    combined = []
    for c in agent_cards + machine_cards:
        cid = str(c.get('card_id'))
        if cid not in seen_ids:
            seen_ids.add(cid)
            combined.append(c)
    combined = combined[:max_cards]

    lines = []
    total_chars = 0
    final_cards = []
    for c in combined:
        ln = json.dumps(c, ensure_ascii=False)
        if final_cards and (total_chars + len(ln) + 1) > max_chars:
            break
        lines.append(ln)
        total_chars += len(ln) + 1
        final_cards.append(c)

    atomic_write(root / EMPIRICAL_CARDS_FILE, ('\n'.join(lines) + '\n') if lines else '')
    return final_cards


def cmd_distill_cards(args):
    cards = distill_empirical_cards(args.root, max_cards=args.max_cards)
    print(json.dumps({'count': len(cards), 'cards': cards}, ensure_ascii=False, indent=2))
    return 0


def cmd_add_card(args):
    root = Path(args.root)
    card = {
        'card_id': args.card_id,
        'kind': args.kind,
        'author': 'agent',
        'statement': args.statement,
        'scope': args.scope or 'agent_observation',
        'evidence_exp_ids': [x.strip() for x in (args.exp_ids or '').split(',') if x.strip()],
        'updated_utc': now_utc(),
    }
    locked_append_jsonl(root / EMPIRICAL_CARDS_FILE, card)
    print(json.dumps(card, ensure_ascii=False))
    return 0


def _parse_bool(raw):
    if raw is None:
        return None
    s = str(raw).strip().lower()
    if s in ('true', 'yes', '1'):
        return True
    if s in ('false', 'no', '0'):
        return False
    raise ValueError('Expected boolean true/false, got: ' + str(raw))


def cmd_check_dup(root, family, config_json):
    cfg = json.loads(config_json)
    if not isinstance(cfg, dict) or not cfg:
        raise ValueError('--config-json must be a non-empty JSON object')
    fp = canonical_fingerprint(family, cfg)
    for rec in load_experiments(root):
        rfam, _ = infer_family(rec)
        rcfg = rec.get('config') if isinstance(rec.get('config'), dict) else rec.get('params')
        rfp = canonical_fingerprint(rfam, rcfg) if isinstance(rcfg, dict) and rcfg else None
        if rfp and rfp == fp:
            out = {
                'duplicate': True,
                'fingerprint': fp,
                'matched_exp_id': _exp_identifier(rec),
                'family': rfam,
            }
            print(json.dumps(out, ensure_ascii=False))
            return 2
    print(json.dumps({'duplicate': False, 'fingerprint': fp, 'family': family}, ensure_ascii=False))
    return 0


def cmd_log_experiment(args):
    root = Path(args.root)
    cfg = json.loads(args.config_json) if args.config_json else {}
    if not isinstance(cfg, dict):
        raise ValueError('--config-json must be a JSON object')
    fp = canonical_fingerprint(args.family, cfg) if cfg else None
    rec = {
        'exp_id': args.exp_id,
        'family_id': args.family,
        'intervention_tier': args.tier,
        'config': cfg,
        'recorded_utc': now_utc(),
    }
    if fp:
        rec['config_fingerprint'] = fp
    if args.metric is not None:
        rec['metric'] = args.metric
    if args.outcome is not None:
        rec['outcome'] = args.outcome
    if args.significant is not None:
        rec['significant'] = _parse_bool(args.significant)
    if args.ci_low is not None and args.ci_high is not None:
        rec['ci_low'] = args.ci_low
        rec['ci_high'] = args.ci_high
        rec['paired_ci'] = [args.ci_low, args.ci_high]
    if args.family_status is not None:
        rec['family_status'] = args.family_status
    if getattr(args, 'direction_id', None) is not None:
        rec['direction_id'] = args.direction_id
    if args.detail is not None:
        rec['detail'] = args.detail
    for key in ('run_uid', 'attempt_uid', 'observation_uid', 'revision', 'arm_id',
                'checkpoint', 'metric_name', 'eval_contract', 'split', 'seed'):
        if getattr(args, key, None) is not None:
            rec[key] = getattr(args, key)
    _ev.inherit_identity(rec)
    rec['project_uid'] = _ev.ensure_project_uid(root)
    if rec.get('attempt_uid') and not rec.get('observation_uid'):
        # Same attempt, same measured endpoint: replay is idempotent and a
        # changed outcome needs a revision rather than another apparent run.
        rec['observation_uid'] = _ev.digest([rec.get(k) for k in (
            'project_uid', 'attempt_uid', 'exp_id', 'arm_id', 'checkpoint',
            'metric_name', 'eval_contract', 'split', 'seed')])[:32]
    p = root / EXPERIMENTS_LOG
    with _locked_path(p.parent / ('.' + p.name + '.lock')):
        # A launch may produce more than one observation. A replay of the
        # same observation gets the original IDs, not another appended row.
        matched_config = None
        for old in load_experiments(root):
            if _is_lifecycle_pending(old) and _exp_identifier(old) == args.exp_id:
                continue
            if rec.get('observation_uid') and rec['observation_uid'] == old.get('observation_uid'):
                for key in ('run_uid', 'attempt_uid'):
                    if old.get(key):
                        rec.setdefault(key, old[key])
                prior_revision = _ev.finite(old.get('revision')) or 0
                if (not _same_execution(old, rec) or rec.get('revision', 0) < prior_revision):
                    print(json.dumps({'error': 'conflicting_observation'}), file=sys.stderr)
                    return 2
                if rec.get('revision', 0) > prior_revision:
                    continue
                if any(old.get(k) != v for k, v in rec.items() if k not in ('recorded_utc', 'revision', 'detail')):
                    print(json.dumps({'error': 'conflicting_observation'}), file=sys.stderr)
                    return 2
                print(json.dumps(old, ensure_ascii=False))
                return 0
            if fp and not args.allow_duplicate:
                rfam, _ = infer_family(old)
                rcfg = old.get('config') if isinstance(old.get('config'), dict) else old.get('params')
                if isinstance(rcfg, dict) and rcfg and canonical_fingerprint(rfam, rcfg) == fp:
                    matched_config = _exp_identifier(old)
        if matched_config:
            print(json.dumps({'error': 'duplicate_config', 'fingerprint': fp,
                              'matched_exp_id': matched_config}, ensure_ascii=False), file=sys.stderr)
            return 2
        for key in ('run_uid', 'attempt_uid', 'observation_uid'):
            rec.setdefault(key, uuid.uuid4().hex)
        _append_jsonl_unlocked(p, rec)
    print(json.dumps(rec, ensure_ascii=False))
    return 0


def cmd_portfolio_set(args):
    root = Path(args.root)
    pf = load_json(root / PORTFOLIO_FILE, None)
    if not isinstance(pf, dict):
        pf = {'schema': 'lemvo-portfolio', 'schema_version': LEGACY_SNAPSHOT_SCHEMA_VERSION, 'slots': {}}
    slots = pf.setdefault('slots', {})
    slots[args.slot] = {
        'family': args.family,
        'tier': args.tier,
        'status': args.status,
        'incubation_budget': max(1, int(args.incubation_budget)),
        'hypothesis': args.hypothesis or '',
        'updated_utc': now_utc(),
    }
    pf['updated_utc'] = now_utc()
    atomic_write(root / PORTFOLIO_FILE, pf)
    print(json.dumps(pf, ensure_ascii=False))
    return 0


def cmd_record_taxonomy(args):
    root = Path(args.root)
    modes = json.loads(args.modes_json)
    if not isinstance(modes, list):
        raise ValueError('--modes-json must be a JSON array')
    entry = {
        'schema': 'lemvo-failure-taxonomy',
        'schema_version': LEGACY_SNAPSHOT_SCHEMA_VERSION,
        'turn_id': args.turn_id,
        'summary': args.summary,
        'modes': modes,
        'recorded_utc': now_utc(),
    }
    locked_append_jsonl(root / TAXONOMY_LOG, entry)
    print(json.dumps(entry, ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command')

    p = sub.add_parser('analyze')
    p.add_argument('--root', default='.')
    p.add_argument('--json', action='store_true')

    p = sub.add_parser('check-dup')
    p.add_argument('--root', default='.')
    p.add_argument('--family', required=True)
    p.add_argument('--config-json', required=True)

    p = sub.add_parser('reserve', help='Reserve one job before submission, reuse its key on recovery')
    p.add_argument('--root', default='.')
    p.add_argument('--launch-id', required=True)
    p.add_argument('--attempt', type=int, default=1)

    p = sub.add_parser('log-experiment')
    p.add_argument('--root', default='.')
    p.add_argument('--exp-id', required=True)
    p.add_argument('--run-uid')
    p.add_argument('--attempt-uid')
    p.add_argument('--observation-uid')
    p.add_argument('--revision', type=int)
    p.add_argument('--arm-id')
    p.add_argument('--checkpoint')
    p.add_argument('--metric-name')
    p.add_argument('--eval-contract')
    p.add_argument('--split')
    p.add_argument('--seed', type=int)
    p.add_argument('--family', required=True)
    p.add_argument('--tier', required=True, choices=VALID_TIERS)
    p.add_argument('--config-json', default='{}')
    p.add_argument('--metric', type=float)
    p.add_argument('--outcome')
    p.add_argument('--significant')
    p.add_argument('--ci-low', type=float)
    p.add_argument('--ci-high', type=float)
    p.add_argument('--family-status', choices=('active', 'closed'))
    p.add_argument('--direction', dest='direction_id')
    p.add_argument('--detail')
    p.add_argument('--allow-duplicate', action='store_true')

    p = sub.add_parser('direction-add')
    p.add_argument('--root', default='.')
    p.add_argument('--id', required=True, dest='direction_id')
    p.add_argument('--title', required=True)
    p.add_argument('--priority', type=int, default=1)
    p.add_argument('--status', default='queued', choices=VALID_DIRECTION_STATUSES)
    p.add_argument('--hypothesis', dest='core_hypothesis')
    p.add_argument('--entry-probe')
    p.add_argument('--success-signal')
    p.add_argument('--exit-criteria')
    p.add_argument('--probe-budget', type=int, default=3)
    p.add_argument('--family', action='append', default=[])
    p.add_argument('--source-ref', action='append', default=[])
    p.add_argument('--lesson', action='append', default=[])
    p.add_argument('--reopen-when')
    p.add_argument('--topic')
    p.add_argument('--public-query', default=None, help='Safe public English academic keywords for automated prefetch')
    p.add_argument('--set-active', action='store_true')

    p = sub.add_parser('direction-update')
    p.add_argument('--root', default='.')
    p.add_argument('--id', required=True, dest='direction_id')
    p.add_argument('--title')
    p.add_argument('--priority', type=int)
    p.add_argument('--status', choices=VALID_DIRECTION_STATUSES)
    p.add_argument('--hypothesis', dest='core_hypothesis')
    p.add_argument('--entry-probe')
    p.add_argument('--success-signal')
    p.add_argument('--exit-criteria')
    p.add_argument('--probe-budget', type=int)
    p.add_argument('--add-family', action='append', default=[])
    p.add_argument('--add-source-ref', action='append', default=[])
    p.add_argument('--lesson', action='append', default=[])
    p.add_argument('--reopen-when')
    p.add_argument('--public-query', default=None, help='Safe public English academic keywords for automated prefetch')
    p.add_argument('--set-active', action='store_true')

    p = sub.add_parser('direction-pivot')
    p.add_argument('--root', default='.')
    p.add_argument('--from', dest='from_id')
    p.add_argument('--to', dest='to_id', default='next')
    p.add_argument('--from-status', default='exhausted', choices=('exhausted', 'parked'))
    p.add_argument('--to-status', default='probing', choices=('probing', 'active'))
    p.add_argument('--reason', default='')
    p.add_argument('--lesson', action='append', default=[])
    p.add_argument('--reopen-when', default='')
    p.add_argument('--lens-checked', '--insightpro-checked', dest='insightpro_checked', action='store_true')
    p.add_argument('--frontier-revision', default=None, help='Ignore outdated automatic proposals after a direction edit')
    p.add_argument('--lens-status', '--insightpro-status', dest='insightpro_status', choices=('checked_hits', 'checked_empty', 'unavailable', 'not_checked'), default=None)

    p = sub.add_parser('direction-list')
    p.add_argument('--root', default='.')
    p.add_argument('--json', action='store_true')

    p = sub.add_parser('portfolio-set')
    p.add_argument('--root', default='.')
    p.add_argument('--slot', required=True, choices=('exploit', 'explore'))
    p.add_argument('--family', required=True)
    p.add_argument('--tier', required=True, choices=VALID_TIERS)
    p.add_argument('--incubation-budget', type=int, default=3)
    p.add_argument('--hypothesis', default='')
    p.add_argument('--status', default='active', choices=('active', 'closed'))

    p = sub.add_parser('record-failure-taxonomy')
    p.add_argument('--root', default='.')
    p.add_argument('--turn-id', required=True)
    p.add_argument('--summary', required=True)
    p.add_argument('--modes-json', required=True)

    p = sub.add_parser('mark-macro-review')
    p.add_argument('--root', default='.')
    p.add_argument('--turn-id', required=True)
    p.add_argument('--exp-count', type=int)
    p.add_argument('--sandbox-gate-fired', action='store_true')
    p.add_argument('--toy-count', type=int)
    p.add_argument('--model-scale-gate-fired', action='store_true')
    p.add_argument('--small-model-count', type=int)
    p.add_argument('--diagnostic-gate-fired', action='store_true')
    p.add_argument('--diagnostic-count', type=int)
    p.add_argument('--advisory-only', action='store_true')

    p = sub.add_parser('distill-cards')
    p.add_argument('--root', default='.')
    p.add_argument('--max-cards', type=int, default=24)

    p = sub.add_parser('add-card')
    p.add_argument('--root', default='.')
    p.add_argument('--card-id', required=True)
    p.add_argument('--kind', required=True, choices=('EMPIRICAL_INSIGHT', 'ANOMALY_PROBLEM'))
    p.add_argument('--statement', required=True)
    p.add_argument('--scope', default='agent_observation')
    p.add_argument('--exp-ids', default='')

    a = parser.parse_args(argv)
    if a.command == 'analyze':
        snap = analyze(a.root)
        if a.json:
            print(json.dumps(snap, ensure_ascii=False, indent=2))
        else:
            print(render_ledger_text(snap))
        return 0
    if a.command == 'check-dup':
        return cmd_check_dup(a.root, a.family, a.config_json)
    if a.command == 'reserve':
        entry = _ev.reserve_launch(a.root, a.launch_id, a.attempt)
        entry['env'] = {'LEMVO_' + k.upper(): entry[k] for k in ('project_uid', 'run_uid', 'attempt_uid')}
        print(json.dumps(entry, ensure_ascii=False))
        return 0
    if a.command == 'log-experiment':
        return cmd_log_experiment(a)
    if a.command == 'portfolio-set':
        return cmd_portfolio_set(a)
    if a.command == 'record-failure-taxonomy':
        return cmd_record_taxonomy(a)
    if a.command == 'mark-macro-review':
        doc = mark_macro_review(
            a.root, a.turn_id, a.exp_count,
            sandbox_gate_fired=bool(a.sandbox_gate_fired),
            toy_count=a.toy_count,
            model_scale_gate_fired=bool(a.model_scale_gate_fired),
            small_model_count=a.small_model_count,
            diagnostic_gate_fired=bool(a.diagnostic_gate_fired),
            diagnostic_count=a.diagnostic_count,
            advisory_only=bool(a.advisory_only),
        )
        print(json.dumps(doc, ensure_ascii=False))
        return 0
    if a.command == 'distill-cards':
        return cmd_distill_cards(a)
    if a.command == 'add-card':
        return cmd_add_card(a)
    if a.command == 'direction-add':
        doc = upsert_direction(
            a.root,
            a.direction_id,
            title=a.title,
            priority=a.priority,
            status=a.status,
            core_hypothesis=a.core_hypothesis,
            entry_probe=a.entry_probe,
            success_signal=a.success_signal,
            exit_criteria=a.exit_criteria,
            probe_budget=a.probe_budget,
            linked_families=a.family or None,
            source_refs=a.source_ref or None,
            add_lessons=a.lesson or None,
            reopen_when=a.reopen_when,
            topic=a.topic,
            public_query=a.public_query,
            set_active=bool(a.set_active),
        )
        print(json.dumps(doc, ensure_ascii=False))
        return 0
    if a.command == 'direction-update':
        doc = upsert_direction(
            a.root,
            a.direction_id,
            title=a.title,
            priority=a.priority,
            status=a.status,
            core_hypothesis=a.core_hypothesis,
            entry_probe=a.entry_probe,
            success_signal=a.success_signal,
            exit_criteria=a.exit_criteria,
            probe_budget=a.probe_budget,
            add_families=a.add_family or None,
            add_source_refs=a.add_source_ref or None,
            add_lessons=a.lesson or None,
            reopen_when=a.reopen_when,
            public_query=a.public_query,
            set_active=bool(a.set_active),
        )
        print(json.dumps(doc, ensure_ascii=False))
        return 0
    if a.command == 'direction-pivot':
        doc = pivot_direction(
            a.root,
            from_id=a.from_id,
            to_id=a.to_id,
            from_status=a.from_status,
            to_status=a.to_status,
            reason=a.reason,
            lessons=a.lesson,
            reopen_when=a.reopen_when,
            insightpro_checked=bool(a.insightpro_checked),
            insightpro_status=a.insightpro_status,
            expected_revision=a.frontier_revision,
        )
        print(json.dumps(doc, ensure_ascii=False))
        return 0
    if a.command == 'direction-list':
        snap = analyze(a.root)
        df = snap.get('direction_frontier') or {'exists': False}
        if a.json:
            print(json.dumps(df, ensure_ascii=False, indent=2))
        else:
            if not df.get('exists'):
                print('No .lemvo-directions.json frontier initialized.')
            else:
                print('Active direction: %s | pivot_suggested=%s' % (
                    df.get('active_direction_id'), df.get('pivot_suggested'),
                ))
                for d in (df.get('directions') or []):
                    print('  - [P%s | %s | runs=%d/%d] %s: %s' % (
                        d.get('priority'), d.get('status'), d.get('completed_runs', 0),
                        d.get('probe_budget', 3), d.get('id'), d.get('title'),
                    ))
        return 0
    parser.print_help()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
