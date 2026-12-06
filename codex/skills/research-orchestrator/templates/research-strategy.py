#!/usr/bin/env python3
"""Research strategy telemetry, intervention-tier tracking, and macro-review gate.

This module provides deterministic multi-source experiment consolidation,
comparable metric-scoped anchor tracking, family saturation analysis,
config duplicate detection, portfolio incubation tracking, failure-taxonomy
persistence, and plateau/incrementalism detection for Lemvo v2.2.
Python 3.6+ stdlib only.
"""
import argparse
import datetime
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile


VERSION = 2
LEGACY_SNAPSHOT_SCHEMA_VERSION = 1
STRATEGY_STATE = '.lemvo-strategy-state.json'
STRATEGY_POLICY = '.lemvo-strategy-policy.json'
PORTFOLIO_FILE = '.lemvo-portfolio.json'
JOBS_HISTORY_FILE = '.lemvo-jobs-history.jsonl'
EXPERIMENTS_LOG = 'logs/experiments.jsonl'
RESULTS_TSV = 'results.tsv'
TAXONOMY_LOG = 'logs/failure-taxonomy.jsonl'
VALID_TIERS = ('T0', 'T1', 'T2', 'T3')
VALID_REVIEW_MODES = ('advisory', 'gate')
DEFAULT_POLICY = {
    'enabled': True,
    'macro_review_threshold': 5,
    'macro_review_mode': 'advisory',
    'incubation_budget': 3,
    'family_saturation_runs': 4,
    'max_consecutive_toy_runs': 6,
    'max_consecutive_diagnostic_runs': 8,
    'max_small_model_runs': 5,
    'allow_synthetic_campaign': False,
    'allow_small_model_campaign': False,
    'target_min_model_b': None,
    'noise_band': None,
    'direction': 'maximize',
}

_NON_COMPLETED_STATES = (
    'crash', 'timeout', 'metric-error', 'metric_error', 'eng_failure',
    'failed', 'dispatched', 'trained_unevaluated', 'no-op', 'blocked',
)
_LIFECYCLE_PENDING_STATES = frozenset((
    'running', 'pending', 'dispatched', 'queued', 'active', 'in_progress', 'loading', 'training',
))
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
_DIAGNOSTIC_KEYS = frozenset((
    'elapsed_seconds', 'wall_sec', 'train_loss', 'logged_train_loss',
    'peak_allocated_gib', 'families', 'rows_judged', 'optimizer_steps',
    'optimizer_steps_expected', 'lora_r', 'lora_alpha', 'grad_accum', 'lr',
    'seed', 'max_steps', 'limit', 'train_steps', 'train_rows', 'infer_rows',
    'exposure_rows', 'exposure_sequences', 'adapter_witness_delta_norm',
    'conclusion_unchanged', 'cycle', 'iteration',
))
_PRIORITY_METRIC_KEYS = (
    'metric', 'primary_metric', 'four_grid', 'val_score', 'accuracy',
    'change_pair_accuracy', 'all_four_accuracy', 'invariant_pair_accuracy',
    'f1', 'auroc', 'val_bpb', 'loss', 'score', 'value',
)
_METRIC_SUFFIXES = (
    '_accuracy', '_score', '_f1', '_auc', '_auroc', '_bpb',
    '_rmse', '_mae', '_rate', '_pass_rate', '_acc',
)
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
    line = json.dumps(obj, ensure_ascii=False) + '\n'
    with open(str(lock_path), 'a+', encoding='utf-8') as lfh:
        fcntl.flock(lfh.fileno(), fcntl.LOCK_EX)
        try:
            with open(str(p), 'a', encoding='utf-8') as fh:
                fh.write(line)
                fh.flush()
                os.fsync(fh.fileno())
        finally:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)


def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError, UnicodeError):
        return default


def _to_float(val):
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return f if math.isfinite(f) else None
    if isinstance(val, str):
        s = val.strip()
        m = re.match(r'^(-?\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)$', s)
        if m:
            num, den = float(m.group(1)), float(m.group(2))
            if den > 0 and math.isfinite(num / den):
                return num / den
        try:
            f = float(s)
            return f if math.isfinite(f) else None
        except ValueError:
            return None
    return None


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
    pol.update(hints)
    file_pol = load_json(root / STRATEGY_POLICY, None)
    if isinstance(file_pol, dict):
        if isinstance(file_pol.get('enabled'), bool):
            pol['enabled'] = file_pol['enabled']
        for int_key, lo in (('macro_review_threshold', 0), ('incubation_budget', 1), ('family_saturation_runs', 1), ('max_consecutive_toy_runs', 1), ('max_consecutive_diagnostic_runs', 1), ('max_small_model_runs', 1)):
            v = file_pol.get(int_key)
            if isinstance(v, int) and not isinstance(v, bool) and v >= lo:
                pol[int_key] = v
        if isinstance(file_pol.get('allow_synthetic_campaign'), bool):
            pol['allow_synthetic_campaign'] = file_pol['allow_synthetic_campaign']
        if isinstance(file_pol.get('allow_small_model_campaign'), bool):
            pol['allow_small_model_campaign'] = file_pol['allow_small_model_campaign']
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
    pol['_explicit_direction'] = explicit_direction
    return pol


def _parse_tsv_records(tp, source_label='results.tsv'):
    rows = []
    if not tp.is_file():
        return rows
    try:
        lines = tp.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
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
    st = str(record.get('status') or record.get('outcome') or '').strip().lower()
    if st in _LIFECYCLE_PENDING_STATES and _extract_metric(record) is None:
        return True
    return False


def _merge_lifecycle_pair(older, newer):
    merged = dict(older)
    for k, v in newer.items():
        if k == 'config' and isinstance(older.get('config'), dict) and isinstance(v, dict):
            comb = dict(older['config'])
            comb.update(v)
            merged['config'] = comb
        elif v is not None:
            merged[k] = v
    return merged


def _retraction_targets(record):
    targets = []
    for k in ('retracts', 'retracted_exp_id', 'retracted_exp_ids', 'invalidates'):
        v = record.get(k)
        if isinstance(v, str) and v.strip():
            targets.append(v.strip())
        elif isinstance(v, (list, tuple)):
            for item in v:
                if isinstance(item, str) and item.strip():
                    targets.append(item.strip())
    if not targets:
        ident = _exp_identifier(record)
        if ident and ident != 'unnamed':
            targets.append(ident)
        rid = str(record.get('run_id') or '').strip()
        if rid and rid not in targets:
            targets.append(rid)
    return targets


def _consolidate_records(records):
    """Merge in-progress dispatch rows, apply retroactive retractions, and dedup cross-source mirrors."""
    out = []
    pending_by_key = {}
    prior_by_key = {}

    def _register_prior(idx, rec):
        src = rec.get('_source', '')
        ident = _exp_identifier(rec)
        rid = str(rec.get('run_id') or '').strip()
        if ident and ident != 'unnamed':
            prior_by_key.setdefault((src, 'id', ident), []).append(idx)
            prior_by_key.setdefault(('any', 'id', ident), []).append(idx)
        if rid:
            prior_by_key.setdefault((src, 'run', rid), []).append(idx)
            prior_by_key.setdefault(('any', 'run', rid), []).append(idx)

    for rec in records:
        src = rec.get('_source', '')
        ident = _exp_identifier(rec)
        rid = str(rec.get('run_id') or '').strip()
        is_pend = _is_lifecycle_pending(rec)
        is_diag = _is_diagnostic_or_smoke(rec)
        is_ret = _is_retracted(rec)
        key_id = (src, 'id', ident) if ident and ident != 'unnamed' else None
        key_run = (src, 'run', rid) if rid else None

        if is_ret:
            targets = _retraction_targets(rec)
            matched_indices = []
            seen_idx = set()
            for t in targets:
                for k in ((src, 'id', t), (src, 'run', t), ('any', 'id', t), ('any', 'run', t)):
                    for idx in prior_by_key.get(k, ()):
                        if idx not in seen_idx and out[idx] is not None:
                            seen_idx.add(idx)
                            matched_indices.append(idx)
            if matched_indices:
                for idx in matched_indices:
                    if _is_lifecycle_pending(out[idx]):
                        merged = _merge_lifecycle_pair(out[idx], rec)
                        merged['retracted'] = True
                        out[idx] = merged
                    else:
                        updated = dict(out[idx])
                        updated['retracted'] = True
                        for meta_k in ('retraction_reason', 'retracted_by', 'retracted_utc', 'verdict', 'detail'):
                            if rec.get(meta_k) and (meta_k != 'verdict' or rec.get(meta_k)):
                                if meta_k == 'detail' and updated.get('detail'):
                                    updated['retraction_detail'] = rec[meta_k]
                                else:
                                    updated[meta_k] = rec[meta_k]
                        out[idx] = updated
                if key_id:
                    pending_by_key.pop(key_id, None)
                if key_run:
                    pending_by_key.pop(key_run, None)
                # Suppress follow-up retraction-only shell if it only references already matched runs
                if ident in targets or (rid and rid in targets) or _extract_metric(rec) is None:
                    continue

        if is_pend:
            idx = len(out)
            out.append(rec)
            _register_prior(idx, rec)
            if key_id:
                pending_by_key[key_id] = idx
            if key_run:
                pending_by_key[key_run] = idx
            continue

        if is_diag:
            idx = len(out)
            out.append(rec)
            _register_prior(idx, rec)
            continue

        matched_idx = None
        if key_run and key_run in pending_by_key:
            matched_idx = pending_by_key[key_run]
        elif key_id and key_id in pending_by_key:
            matched_idx = pending_by_key[key_id]

        if matched_idx is not None and out[matched_idx] is not None:
            moved = _merge_lifecycle_pair(out[matched_idx], rec)
            if is_ret:
                moved['retracted'] = True
            pending_by_key.pop(key_id, None)
            pending_by_key.pop(key_run, None)
            out[matched_idx] = None
            idx = len(out)
            out.append(moved)
            _register_prior(idx, moved)
        else:
            idx = len(out)
            out.append(rec)
            _register_prior(idx, rec)

    consolidated = [r for r in out if r is not None]
    jsonl_ids = set()
    jsonl_rids = set()
    jsonl_by_tok = {}
    for r in consolidated:
        if 'experiments.jsonl' in str(r.get('_source', '')):
            eid = _exp_identifier(r)
            if eid != 'unnamed':
                jsonl_ids.add(eid)
                if len(eid) >= 12:
                    jsonl_by_tok.setdefault(eid, []).append(r)
            if r.get('run_id'):
                rid_s = str(r['run_id'])
                jsonl_rids.add(rid_s)
                if len(rid_s) >= 12:
                    jsonl_by_tok.setdefault(rid_s, []).append(r)
    long_toks = sorted(jsonl_by_tok.keys(), key=len, reverse=True)
    final = []
    for r in consolidated:
        if r.get('_source') == 'results.tsv':
            eid = _exp_identifier(r)
            rid = str(r.get('run_id') or '')
            if (eid != 'unnamed' and eid in jsonl_ids) or (rid and rid in jsonl_rids):
                continue
            desc = str(r.get('detail') or r.get('description') or '')
            matched_mirror = False
            if desc and long_toks:
                tsv_ts = str(r.get('timestamp') or '').strip()
                tsv_m = _extract_metric(r)
                for tok in long_toks:
                    if tok not in desc:
                        continue
                    if not re.search(r'(?:^|[^A-Za-z0-9_])' + re.escape(tok) + r'(?:$|[^A-Za-z0-9_])', desc):
                        continue
                    for jrec in jsonl_by_tok[tok]:
                        jts = str(jrec.get('recorded_utc') or jrec.get('timestamp') or '').strip()
                        jm = _extract_metric(jrec)
                        if (tsv_ts and jts and tsv_ts == jts) or (
                            tsv_m is not None and jm is not None and abs(tsv_m - jm) <= 1e-5
                        ):
                            matched_mirror = True
                            break
                    if matched_mirror:
                        break
            if matched_mirror:
                continue
        final.append(r)
    return final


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
        # Python 3.6 compatible containment check (no Path.is_relative_to)
        cand_str = os.path.normcase(str(cand_res))
        root_str = os.path.normcase(str(root_res))
        if cand_str != root_str and not cand_str.startswith(root_str + os.sep):
            return None
        st = cand_res.stat()
        if not cand_res.is_file() or st.st_size > max_bytes:
            return None
        obj = json.loads(cand_res.read_text(encoding='utf-8', errors='replace'))
        return obj if isinstance(obj, dict) else None
    except (OSError, ValueError, UnicodeError):
        return None


def load_job_history(root=Path('.')):
    """Read deduplicated succeeded terminal jobs from .lemvo-jobs-history.jsonl."""
    root = Path(root)
    jp = root / JOBS_HISTORY_FILE
    if not jp.is_file():
        return []
    ordered = []
    idx_by_key = {}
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
                if not isinstance(obj, dict):
                    continue
                if str(obj.get('event') or '').strip().lower() != 'terminal':
                    continue
                if str(obj.get('status') or '').strip().lower() != 'succeeded':
                    continue
                key = str(obj.get('run_id') or obj.get('name') or '').strip()
                if not key:
                    continue
                if key in idx_by_key:
                    ordered[idx_by_key[key]] = obj
                else:
                    idx_by_key[key] = len(ordered)
                    ordered.append(obj)
    except OSError:
        return []
    return ordered


def _job_to_telemetry_record(root, job):
    rid = str(job.get('run_id') or job.get('name') or 'job').strip()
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


def load_experiments(root=Path('.')):
    root = Path(root)
    records = []
    seen_paths = set()

    def _add_jsonl(p, label):
        rp = str(p.resolve()) if p.exists() else str(p)
        if rp in seen_paths:
            return
        seen_paths.add(rp)
        records.extend(_parse_jsonl_records(p, label))

    def _add_tsv(p, label):
        rp = str(p.resolve()) if p.exists() else str(p)
        if rp in seen_paths:
            return
        seen_paths.add(rp)
        records.extend(_parse_tsv_records(p, label))

    _add_jsonl(root / EXPERIMENTS_LOG, 'experiments.jsonl')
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


def _extract_from_mapping(d, declared_metrics=(), collected=None):
    if not isinstance(d, dict):
        return None, None
    ordered_keys = []
    for k in tuple(declared_metrics) + _PRIORITY_METRIC_KEYS:
        if k not in ordered_keys:
            ordered_keys.append(k)

    primary_val = None
    primary_name = None

    def _read_scalar_or_nested_val(v):
        f = _to_float(v)
        if f is not None:
            return f
        if isinstance(v, dict) and 'value' in v:
            return _to_float(v.get('value'))
        return None

    for k in ordered_keys:
        if k in d and k.lower() not in _DIAGNOSTIC_KEYS:
            val = _read_scalar_or_nested_val(d.get(k))
            if val is not None:
                if collected is not None and k not in collected:
                    collected[k] = val
                if primary_val is None:
                    primary_val = val
                    primary_name = k

    for k, v in d.items():
        kl = str(k).lower()
        if kl in _DIAGNOSTIC_KEYS:
            continue
        if kl in ('paired_vs_base', 'paired_vs_sft', 'bootstrap', 'paired_ci', 'ci_95', 'ci'):
            continue
        val = _read_scalar_or_nested_val(v)
        if val is not None and (k in ordered_keys or kl.endswith(_METRIC_SUFFIXES)):
            if collected is not None and k not in collected:
                collected[k] = val
            if primary_val is None:
                primary_val = val
                primary_name = k

    return primary_val, primary_name


def _extract_observations(record, declared_metrics=()):
    """Extract primary metric (value, name) plus all readable evaluation endpoints."""
    if not isinstance(record, dict):
        return None, None, {}
    collected = {}
    hint_name = str(record.get('metric_name') or '').strip()
    top_declared = tuple(declared_metrics)
    top_priority = ('metric', 'primary_metric', 'four_grid', 'val_score', 'score', 'value') + top_declared

    primary_val = None
    primary_name = None

    for k in top_priority:
        if k in record and k.lower() not in _DIAGNOSTIC_KEYS:
            v = _to_float(record.get(k))
            if v is not None:
                name = hint_name if (k in ('metric', 'val_score', 'score', 'value') and hint_name) else k
                collected[name] = v
                if primary_val is None:
                    primary_val = v
                    primary_name = name

    for container_key in ('result', 'metrics'):
        c = record.get(container_key)
        if isinstance(c, dict):
            c_val, c_name = _extract_from_mapping(c, top_declared, collected)
            if primary_val is None and c_val is not None:
                primary_val = c_val
                primary_name = hint_name or c_name

    if isinstance(record.get('result'), dict):
        _extract_from_mapping(record['result'], top_declared, collected)
    if isinstance(record.get('metrics'), dict):
        _extract_from_mapping(record['metrics'], top_declared, collected)

    if primary_name is None and primary_val is not None:
        primary_name = hint_name or 'metric'
    return primary_val, primary_name, collected


def _extract_metric(record, declared_metrics=()):
    val, _, _ = _extract_observations(record, declared_metrics=declared_metrics)
    return val


def is_completed(record):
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
    return False


def _is_diagnostic_record(record, fam=None, fid_cls=None, tier=None):
    """Detect completed diagnostic/factorial/audit/probe/retention churn rows."""
    ident = _exp_identifier(record).lower()
    name = str(record.get('name') or '').strip().lower()
    move = str(record.get('move') or '').strip().lower()
    if move == 'diagnose':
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
    if record.get('retracted') is True or record.get('invalidated') is True or record.get('implementation_invalid') is True:
        return True
    st = str(record.get('status') or '').strip().lower()
    if st in ('retracted', 'invalidated', 'implementation_invalid'):
        return True
    verdicts = [str(record.get('verdict') or ''), str(record.get('outcome') or '')]
    if isinstance(record.get('result'), dict):
        verdicts.append(str(record['result'].get('verdict') or ''))
    txt = ' '.join(verdicts).lower()
    return any(tok in txt for tok in (
        'optimization-crippled', 're-scoped', 'implementation_invalid', 'retracted',
    ))


def _is_rejected_or_invalid_baseline(record):
    if _is_retracted(record):
        return True
    for k in ('status', 'outcome', 'verdict'):
        v = str(record.get(k) or '').strip().lower()
        if v == 'rejected' or v.startswith('rejected ') or v.startswith('rejected:') or 'eng_failure' in v or 'invalid' in v:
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
    meta_blob = ' '.join(tokens)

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
                    or re.search(r'(?:^|[-_])(seed\d+|seedvar|seed_var|seed_match|replicate|fold[1-9]\d*)(?:$|[-_])', ident)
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
                    base_comp = comp_name.split('_')[0]
                    return ci[0], ci[1], base_comp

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
    clauses = []
    for k in ('outcome', 'verdict', 'detail', 'notes', 'description'):
        v = record.get(k)
        if v:
            clauses.extend(re.split(r'[;|]|\.\s+', str(v)))
    res = record.get('result')
    if isinstance(res, dict) and res.get('verdict'):
        clauses.extend(re.split(r'[;|]|\.\s+', str(res.get('verdict'))))
    for clause in clauses:
        low = clause.strip().lower()
        if not low:
            continue
        if any(sec in low for sec in _SECONDARY_ENDPOINT_MARKERS):
            continue
        for pat in _NULL_VERDICT_PATTERNS:
            if pat in low:
                if pat == 'null on primary' and 'excludes 0' in low and 'significant' in low:
                    continue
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
    txt = ' '.join(str(record.get(k) or '') for k in ('outcome', 'verdict'))
    return bool(re.search(r'\[(?:close_family|family_closed)\]', txt, re.I))


def _is_explicit_family_reopen(record):
    if record.get('reopen_family') is True:
        return True
    if str(record.get('family_status') or '').strip().lower() == 'active':
        return True
    if str(record.get('family_decision') or '').strip().lower() in ('reopen', 'reopen_family', 'active'):
        return True
    return False


def _comparator_matches_anchor(ci_comparator, anchor_exp_id, anchor_family):
    if not ci_comparator:
        return True
    comp = str(ci_comparator).strip().lower()
    if comp in ('anchor', 'best', 'champion', 'matched_comparator'):
        return True
    ah_exp = str(anchor_exp_id or '').strip().lower()
    ah_fam = str(anchor_family or '').strip().lower()
    if not ah_exp and not ah_fam:
        return True
    if comp in ah_exp or comp in ah_fam or ah_exp in comp or (ah_fam and ah_fam in comp):
        return True
    return False


def is_breakthrough(record, best_so_far, noise_band, direction='maximize',
                    declared_metrics=(), anchor_exp_id=None, anchor_family=None):
    if not is_completed(record) or _is_diagnostic_or_smoke(record) or _is_retracted(record):
        return False
    if _has_duplicate_marker(record):
        return False
    if _has_null_verdict(record):
        return False

    metric = _extract_metric(record, declared_metrics=declared_metrics)
    delta = None
    if metric is not None and best_so_far is not None:
        delta = (best_so_far - metric) if direction == 'minimize' else (metric - best_so_far)
        if delta <= 0.0:
            return False

    sig = record.get('significant')
    if sig is False:
        return False

    ci_info = _extract_ci_info(record)
    if ci_info is not None:
        lo, hi, ci_comp = ci_info
        if not _comparator_matches_anchor(ci_comp, anchor_exp_id, anchor_family):
            return False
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
    charter_inv = _charter_model_inventory(root)

    declared_metrics = tuple(pol.get('declared_metrics') or ())
    dirs_by_metric_scope = {}
    for rec in records:
        if _is_diagnostic_or_smoke(rec):
            continue
        rdir = _normalize_direction(rec.get('direction'))
        if rdir is None and isinstance(rec.get('higher_is_better'), bool):
            rdir = 'maximize' if rec.get('higher_is_better') else 'minimize'
        if not rdir:
            continue
        res_d = rec.get('result') if isinstance(rec.get('result'), dict) else {}
        ec = str(rec.get('eval_contract') or res_d.get('eval_contract') or 'default')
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
    incremental_streak = 0
    direction = pol['direction']
    noise_band = pol['noise_band']

    anchors_by_scope = {}
    primary_scope_key = None

    for rec in records:
        exp_id = _exp_identifier(rec)
        if exp_id and exp_id != 'unnamed':
            logged_job_keys.add(exp_id.lower())
        for lk in ('run_id', 'name'):
            lv = str(rec.get(lk) or '').strip().lower()
            if lv:
                logged_job_keys.add(lv)
        tier, tier_src = infer_tier(rec)
        fam, _ = infer_family(rec)
        diag_smoke = _is_diagnostic_or_smoke(rec)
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
        eval_contract = str(rec.get('eval_contract') or res_dict.get('eval_contract') or 'default')
        split = str(rec.get('split') or res_dict.get('split') or 'default')

        metric, metric_name, _ = _extract_observations(rec, declared_metrics=declared_metrics)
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
            'tiers': [],
            'best_metric': None,
            'best_metrics_by_name': {},
            'breakthroughs': 0,
            'recent_outcomes': [],
            'explicit_family_closed': False,
            'status': 'ACTIVE',
            'incubation_remaining': 0,
        })
        if not diag_smoke:
            finfo['runs'] += 1
            if tier not in finfo['tiers']:
                finfo['tiers'].append(tier)

        if _is_explicit_family_closure(rec):
            finfo['explicit_family_closed'] = True
        elif _is_explicit_family_reopen(rec):
            finfo['explicit_family_closed'] = False

        if retracted:
            retracted_experiments += 1
            finfo['retracted_runs'] += 1
            if exp_id not in retracted_ids:
                retracted_ids.append(exp_id)
            continue

        if completed:
            if metric is None:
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
                toy_reasons_recent.append('%s(%s)' % (exp_id, fid_reason))
            else:
                consecutive_toy_runs = 0
                if not diag_rec and tier != 'T0':
                    consecutive_non_diag_real += 1
                if not diag_rec and (tier in ('T2', 'T3') or consecutive_non_diag_real >= 2):
                    effective_toy_streak = 0
                    recent_fidelity_window = []
            if diag_rec:
                consecutive_diagnostic_runs += 1
                diag_reasons_recent.append(exp_id)
            elif fid_cls == 'real_or_standard' and tier in ('T1', 'T2', 'T3'):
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

            if primary_scope_key is None or m_key == pol.get('primary_metric') or m_key == primary_scope_key[2]:
                if finfo['best_metric'] is None:
                    finfo['best_metric'] = metric
                elif rec_dir == 'minimize':
                    finfo['best_metric'] = min(finfo['best_metric'], metric)
                else:
                    finfo['best_metric'] = max(finfo['best_metric'], metric)

            scope_key = (eval_contract, split, m_key, rec_dir)
            if primary_scope_key is None:
                primary_scope_key = scope_key
            elif pol.get('primary_metric') and m_key == pol['primary_metric'] and primary_scope_key[2] != pol['primary_metric']:
                primary_scope_key = scope_key

            cur_anchor = anchors_by_scope.get(scope_key)
            cur_val = cur_anchor['value'] if cur_anchor else None
            cur_exp = cur_anchor['exp_id'] if cur_anchor else None
            cur_fam = cur_anchor['family_id'] if cur_anchor else None

            bt = is_breakthrough(
                rec, cur_val, noise_band, rec_dir,
                declared_metrics=declared_metrics,
                anchor_exp_id=cur_exp,
                anchor_family=cur_fam,
            )
            slot_for_audit = explore_families.get(fam)
            audit_inc_budget = int(slot_for_audit.get('incubation_budget') or pol['incubation_budget']) if slot_for_audit else pol['incubation_budget']
            if (
                not diag_smoke
                and tier == 'T2'
                and not bt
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
            finfo['recent_outcomes'].append({'bt': bt})

            if cur_anchor is None:
                if not _is_rejected_or_invalid_baseline(rec):
                    anchors_by_scope[scope_key] = {'value': metric, 'exp_id': exp_id, 'family_id': fam}
                if tier in ('T2', 'T3') and bt:
                    if fid_cls == 'toy_or_micro' or diag_rec:
                        incremental_streak += 1
                    else:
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
            elif bt:
                finfo['breakthroughs'] += 1
                incremental_streak = 0
                anchors_by_scope[scope_key] = {'value': metric, 'exp_id': exp_id, 'family_id': fam}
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
            'tiers': [slot.get('tier')] if slot.get('tier') in VALID_TIERS else [],
            'best_metric': None,
            'best_metrics_by_name': {},
            'breakthroughs': 0,
            'recent_outcomes': [],
            'explicit_family_closed': False,
            'status': 'ACTIVE',
            'incubation_remaining': 0,
        })

    retired_set = {str(x) for x in (portfolio.get('retired_families') or []) if isinstance(x, str) and x.strip()}
    sat_runs = pol['family_saturation_runs']
    for fam, finfo in families.items():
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
        elif cruns >= sat_runs and not any(x['bt'] for x in recent):
            finfo['status'] = 'SATURATED'
            finfo['incubation_remaining'] = 0
        else:
            finfo['status'] = 'ACTIVE'
            finfo['incubation_remaining'] = 0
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
    job_history_runs = len(job_history)
    unmatched_jobs = [
        j for j in job_history
        if str(j.get('run_id') or '').strip().lower() not in logged_job_keys
        and str(j.get('name') or '').strip().lower() not in logged_job_keys
    ]
    if completed_experiments == 0:
        unlogged_job_runs = job_history_runs
    elif job_history_runs > completed_experiments:
        unlogged_job_runs = min(len(unmatched_jobs), job_history_runs - completed_experiments)
    else:
        unlogged_job_runs = 0

    telemetry_source = 'experiments'
    backfill_jobs = []
    if completed_experiments == 0 and job_history_runs > 0:
        telemetry_source = 'job_history'
        backfill_jobs = list(job_history)
    elif completed_experiments > 0 and unlogged_job_runs >= 3 and job_history_runs >= completed_experiments * 2:
        telemetry_source = 'experiments+job_history'
        backfill_jobs = list(unmatched_jobs[-unlogged_job_runs:])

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

    return {
        'schema': 'lemvo-strategy-snapshot',
        'schema_version': LEGACY_SNAPSHOT_SCHEMA_VERSION,
        'strategy_version': VERSION,
        'total_experiments': total_experiments,
        'completed_experiments': completed_experiments,
        'retracted_experiments': retracted_experiments,
        'unreadable_experiments': unreadable_experiments,
        'retracted_ids': retracted_ids,
        'tier_counts': tier_counts,
        'incremental_streak': incremental_streak,
        'streak_since_last_review': streak_since_last_review,
        'macro_review_threshold': thr,
        'macro_review_mode': pol['macro_review_mode'],
        'noise_band_used': noise_band,
        'direction': primary_scope_key[3] if (not pol.get('_explicit_direction') and primary_scope_key) else direction,
        'primary_metric': primary_scope_key[2] if primary_scope_key else pol.get('primary_metric'),
        'anchor_best': anchor_best,
        'anchors_by_scope': anchors_summary,
        'families': families,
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
        'job_history_runs': job_history_runs,
        'unlogged_job_runs': unlogged_job_runs,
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
            lines.append('  * %s: runs=%d/%d tiers=%s best=%s breakthroughs=%d status=%s%s' % (
                f['family_id'], f['completed_runs'], f['runs'],
                ','.join(f.get('tiers') or ['?']), bm, f.get('breakthroughs', 0), f.get('status'), extra
            ))
    fid = snapshot.get('fidelity_counts') or {}
    unlogged_jobs = int(snapshot.get('unlogged_job_runs') or 0)
    if unlogged_jobs >= 3 or (snapshot.get('completed_experiments', 0) == 0 and int(snapshot.get('job_history_runs') or 0) > 0):
        lines.append('- UNLOGGED JOB TELEMETRY WARNING: unlogged_jobs=%d total_succeeded_jobs=%d formal_completed=%d (telemetry_source=%s; log completed runs to logs/experiments.jsonl)' % (
            unlogged_jobs,
            int(snapshot.get('job_history_runs') or 0),
            int(snapshot.get('completed_experiments') or 0),
            snapshot.get('telemetry_source', 'experiments'),
        ))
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
    if len(lines) > max_lines:
        lines = lines[:max_lines - 1] + ['  ... (full strategy snapshot in turn strategy-snapshot.json)']
    return '\n'.join(lines)


def mark_macro_review(root, turn_id, exp_count=None, sandbox_gate_fired=False, toy_count=None,
                      model_scale_gate_fired=False, small_model_count=None,
                      diagnostic_gate_fired=False, diagnostic_count=None):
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
    atomic_write(root / STRATEGY_STATE, doc)
    return doc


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
    if fp and not args.allow_duplicate:
        for rec in load_experiments(root):
            if _is_lifecycle_pending(rec) and _exp_identifier(rec) == args.exp_id:
                continue
            rfam, _ = infer_family(rec)
            rcfg = rec.get('config') if isinstance(rec.get('config'), dict) else rec.get('params')
            rfp = canonical_fingerprint(rfam, rcfg) if isinstance(rcfg, dict) and rcfg else None
            if rfp == fp:
                print(json.dumps({
                    'error': 'duplicate_config',
                    'fingerprint': fp,
                    'matched_exp_id': _exp_identifier(rec),
                }, ensure_ascii=False), file=sys.stderr)
                return 2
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
    if args.detail is not None:
        rec['detail'] = args.detail
    locked_append_jsonl(root / EXPERIMENTS_LOG, rec)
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

    p = sub.add_parser('log-experiment')
    p.add_argument('--root', default='.')
    p.add_argument('--exp-id', required=True)
    p.add_argument('--family', required=True)
    p.add_argument('--tier', required=True, choices=VALID_TIERS)
    p.add_argument('--config-json', default='{}')
    p.add_argument('--metric', type=float)
    p.add_argument('--outcome')
    p.add_argument('--significant')
    p.add_argument('--ci-low', type=float)
    p.add_argument('--ci-high', type=float)
    p.add_argument('--family-status', choices=('active', 'closed'))
    p.add_argument('--detail')
    p.add_argument('--allow-duplicate', action='store_true')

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
        )
        print(json.dumps(doc, ensure_ascii=False))
        return 0
    parser.print_help()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
