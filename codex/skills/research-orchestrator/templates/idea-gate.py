#!/usr/bin/env python3
"""Deterministic ideation & paper-matrix checkpoint verifier (Python 3.6+ stdlib).

Verifies structured `idea-decision.json` submissions against:
  1. Non-conservatism & anti-reskinned-T1 structural checks
  2. Bottleneck-layer to intervention-layer causal alignment
  3. Minimum viable training/evaluation dose (signal-to-noise check)
  4. Constructive delta_vs_neighbor (prior pitfall avoidance without novelty veto)
  5. SHA-256 immutable `.lemvo-evidence/ledger.jsonl` & `snapshots/` verification
     (with honest offline fallback when InsightPro API outage was logged)
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import lemvo_common as _lc
_ev = _lc.load_sibling(__file__, 'research-evidence.py')

VALID_DECISIONS = (
    'EXPLOIT_BOUNDED',
    'INCUBATE_T2_T3',
    'CAUSAL_DIAGNOSE',
    'PIVOT_ARCHITECTURE',
    'ENTER_PAPER_MATRIX',
)
VALID_LAYERS = (
    'input_view_or_crop',
    'internal_representation_or_attention',
    'training_data_scale_or_objective',
    'multi_stage_architecture',
    'decoding_distribution_calibration',
    'evaluation_or_benchmark_matrix',
)

EVIDENCE_DIR_NAME = '.lemvo-evidence'
SNAPSHOTS_SUBDIR = 'snapshots'
LEDGER_NAME = 'ledger.jsonl'

_SCALAR_ONLY_RE = re.compile(
    r'\b(?:lr|learning[-_ ]?rate|alpha|beta|gamma|lambda|weight|coef|coefficient|threshold|temp(?:erature)?|'
    r'epoch|batch[-_ ]?size|soup|seed|floor|multiplier|scale[-_ ]?factor|hyperparam(?:eter)?)\b|'
    r'权重|超参|阈值|学习率|温度',
    re.I,
)
_STRUCTURAL_OP_RE = re.compile(
    r'\b(?:crop|zoom|two[-_ ]?stage|multi[-_ ]?stage|region|bbox|bounding[-_ ]?box|attention|hidden|state|'
    r'activation|layer|head|architectur\w*|module|encoder|decoder|projector|tokenizer|vision|visual[-_ ]?token|'
    r'grpo|ppo|rlvr|reinforce\w*|reward|distill\w*|verifier|search|rerank\w*|tree|dataset|examples|corpus|'
    r'training[-_ ]?data|pipeline|objective|loss|calibrat\w*|prior|contrast|kv[-_ ]?cache|routing|adapter|'
    r'gate|backbone|benchmark|re[-_ ]?encod\w*|rollout|policy)\b|'
    r'架构|表征|注意力|隐状态|两阶段|多阶段|裁剪|缩放|重编码|数据集|数据规模|目标函数|强化学习|奖励|先验校准|对齐',
    re.I,
)
_PROMPT_WRAPPER_RE = re.compile(
    r'\b(?:prompt[-_ ]?(?:only|wrapper|template)?|json[-_ ]?(?:self|propos\w*|verif\w*|schema)|'
    r'self[-_ ]?(?:check|reflect\w*|chat|verify|audit)|chain[-_ ]?of[-_ ]?thought|cot[-_ ]?prompt|'
    r'ask (?:the )?(?:same )?model)\b|自问自答|提示词套壳|JSON\s*自检',
    re.I,
)
_PROMPT_PHYSICAL_INTERVENTION_RE = re.compile(
    r'\b(?:crop|zoom|re[-_ ]?encod\w*|attention|hidden|logit|activation|head|layer|weight|lora|'
    r'fine[-_ ]?tun\w*|rl|grpo|prior[-_ ]?calibrat\w*|kv[-_ ]?cache)\b|'
    r'裁剪|缩放|重编码|注意力|隐状态|权重|微调|校准',
    re.I,
)


def _load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError, UnicodeError):
        return default


def _nonempty_str(val, min_len=1):
    return isinstance(val, str) and len(val.strip()) >= min_len


def _load_verified_ledger(root):
    ledger_path = Path(root) / EVIDENCE_DIR_NAME / LEDGER_NAME
    snaps_dir = Path(root) / EVIDENCE_DIR_NAME / SNAPSHOTS_SUBDIR
    entries = set()
    papers = set()
    domains = set()
    arxivs = set()
    api_errors = []
    if not ledger_path.is_file():
        return {
            'ledger_exists': False,
            'verified_entry_ids': entries,
            'verified_paper_ids': papers,
            'verified_domain_ids': domains,
            'verified_arxiv_ids': arxivs,
            'api_errors': api_errors,
            'sha_mismatches': [],
        }
    sha_mismatches = []
    try:
        lines = ledger_path.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        lines = []
    for line in lines:
        s = line.strip()
        if not s or not s.startswith('{'):
            continue
        try:
            row = json.loads(s)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        if row.get('status') == 'error' or str(row.get('status') or '').startswith('err'):
            api_errors.append(str(row.get('error') or row.get('path') or 'api_error'))
            continue
        if row.get('status') != 200:
            continue
        sha = str(row.get('sha256') or '').strip()
        if not sha:
            continue
        snap = snaps_dir / ('%s.json' % sha)
        if not snap.is_file():
            sha_mismatches.append('missing snapshot for %s' % sha)
            continue
        try:
            actual_sha = hashlib.sha256(snap.read_bytes()).hexdigest()
        except OSError:
            sha_mismatches.append('unreadable snapshot %s' % sha)
            continue
        if actual_sha != sha:
            sha_mismatches.append('sha256 mismatch for %s' % sha)
            continue
        for eid in (row.get('entry_ids_returned') or ()):
            entries.add(str(eid).strip())
        for pid in (row.get('paper_ids_returned') or ()):
            papers.add(str(pid).strip())
        for did in (row.get('domain_ids_returned') or ()):
            domains.add(str(did).strip())
        for ax in (row.get('arxiv_ids_returned') or ()):
            arxivs.add(str(ax).strip())
    return {
        'ledger_exists': True,
        'verified_entry_ids': entries,
        'verified_paper_ids': papers,
        'verified_domain_ids': domains,
        'verified_arxiv_ids': arxivs,
        'api_errors': api_errors,
        'sha_mismatches': sha_mismatches,
    }


def _check_anti_reskinned_t1(cand, bottleneck_layer, errors):
    op_diff = str(cand.get('operator_diff') or '').strip()
    layer = str(cand.get('intervention_layer') or '').strip()
    has_scalar = bool(_SCALAR_ONLY_RE.search(op_diff))
    has_structural = bool(_STRUCTURAL_OP_RE.search(op_diff))
    if has_scalar and not has_structural:
        errors.append(
            'selected_candidate.operator_diff looks like a scalar hyperparameter/weight tweak (T1) '
            'without a structural/architectural/data/objective operator change'
        )
    if bottleneck_layer in ('input_view_or_crop', 'internal_representation_or_attention'):
        is_prompt_only = bool(_PROMPT_WRAPPER_RE.search(op_diff)) and not bool(_PROMPT_PHYSICAL_INTERVENTION_RE.search(op_diff))
        if is_prompt_only and layer not in ('multi_stage_architecture', 'input_view_or_crop'):
            errors.append(
                'Prompt/JSON self-chat wrapper does not address physical bottleneck layer %s' % bottleneck_layer
            )


def _to_float_num(val):
    return _ev.finite(val)


def _is_truthy(val):
    if val is True:
        return True
    if isinstance(val, str):
        return val.strip().lower() in ('true', '1', 'yes')
    return False


_BAD_WINNING_RUN_STATUSES = frozenset((
    'running', 'pending', 'queued', 'dispatched', 'in_progress', 'loading', 'training',
    'planned', 'unstarted', 'draft', 'failed', 'crash', 'timeout', 'oom', 'error',
    'metric_error', 'metric-error', 'eng_failure', 'blocked', 'no-op', 'evaluation_pending',
    'retracted', 'invalidated', 'superseded',
))
_EFF_PAIR_KEYS = (
    ('baseline_latency', 'latency'),
    ('baseline_latency_ms', 'latency_ms'),
    ('baseline_latency_s', 'latency_s'),
    ('baseline_seconds', 'candidate_seconds'),
    ('global_mean_seconds', 'selective_mean_seconds'),
    ('baseline_p99_ms', 'p99_ms'),
    ('baseline_memory', 'memory'),
    ('baseline_cost', 'cost'),
    ('baseline_flops', 'flops'),
)


def _inspect_efficiency_delta(rec):
    has_eff_win = False
    has_eff_reg = False
    met_d = rec.get('metrics')
    res_d = rec.get('result')
    for src in (met_d, res_d, rec):
        if not isinstance(src, dict):
            continue
        for b_k, c_k in _EFF_PAIR_KEYS:
            b_v = _to_float_num(src.get(b_k))
            c_v = _to_float_num(src.get(c_k))
            if b_v is not None and c_v is not None and b_v > 0 and c_v > 0:
                if c_v <= b_v * 0.85:
                    has_eff_win = True
                elif c_v > b_v * 1.05:
                    has_eff_reg = True
        for rk in ('latency_reduction_pct', 'cost_reduction_pct'):
            rv = _to_float_num(src.get(rk))
            if rv is not None and rv >= 15.0:
                has_eff_win = True
    # Share timing interpretation with strategy, including unit conversions
    # and projections. A measured slowdown takes precedence over a prose claim.
    if not has_eff_reg and not has_eff_win:
        strategy = _lc.load_sibling(__file__, 'research-strategy.py')
        has_eff_win = bool(strategy._extract_charter_and_cost(rec).get('efficiency_desc'))
    return has_eff_win, has_eff_reg


def _load_exp_ledger_state(root):
    exp_path = Path(root) / 'logs' / 'experiments.jsonl'
    if not exp_path.is_file():
        return {}, False
    records = {}
    has_rows = False
    try:
        lines = exp_path.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return {}, False
    for line in lines:
        s = line.strip()
        if not s or not s.startswith('{'):
            continue
        try:
            row = json.loads(s)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        has_rows = True
        row_keys = []
        for k in ('exp_id', 'run_id', 'name'):
            v = str(row.get(k) or '').strip().lower()
            if v and v not in row_keys:
                row_keys.append(v)
        if not row_keys:
            continue
        raw_st = str(row.get('status') or '').strip().lower()
        is_ret = _is_truthy(row.get('retracted')) or raw_st in ('retracted', 'invalidated', 'superseded', 'withdrawn')
        # Aliases share a lifecycle. A later withdrawal by run_id also retracts
        # the matching exp_id, without merging unrelated runs by display name.
        if row.get('run_id') or row.get('exp_id'):
            row_keys = [str(row[k]).strip().lower() for k in ('exp_id', 'run_id') if row.get(k)]
        merged = {}
        for rk in row_keys:
            prev = records.get(rk)
            if prev is not None:
                merged.update(prev)
                is_ret = is_ret or bool(prev.get('_retracted'))
        merged.update(row)
        if is_ret:
            merged['_retracted'] = True
        for rk in row_keys + [str(merged[k]).strip().lower() for k in ('exp_id', 'run_id') if merged.get(k)]:
            records[rk] = merged
    return records, has_rows


def _validate_winning_comparator_run(run_id, ledger_records):
    key = str(run_id or '').strip().lower()
    rec = ledger_records.get(key)
    if rec is None:
        return 'paper_matrix.winning_comparator_runs cites unknown run absent from logs/experiments.jsonl: %s' % run_id
    if rec.get('_retracted') or _ev.invalid(rec):
        return 'paper_matrix.winning_comparator_runs cites retracted/invalidated run: %s' % run_id
    st = str(rec.get('status') or '').strip().lower()
    if st in _BAD_WINNING_RUN_STATUSES or any(t in st for t in ('retract', 'invalidat', 'supersed', 'running', 'pending', 'fail', 'crash', 'timeout')):
        return 'paper_matrix.winning_comparator_runs run %s has non-winning status=%r' % (run_id, rec.get('status'))
    outcome = str(rec.get('outcome') or rec.get('verdict') or '').strip()
    if any(re.match(r'^(?:discard(?:ed)?|reject(?:ed)?(?!\s+(?:the\s+)?null\b)|failed|abort(?:ed)?|oom)(?:$|[\s_:-])',
                    str(rec.get(k) or '').strip(), re.I) for k in ('verdict', 'outcome')):
        return 'paper_matrix.winning_comparator_runs run %s has negative/discarded outcome (%r)' % (run_id, outcome)
    m_val = _ev.finite(_ev.field(rec, 'metric'))
    if m_val is None and _ev.field(rec, 'metric') is None:
        m_val = _ev.finite(_ev.obj(_ev.field(rec, 'metrics')).get(_ev.field(rec, 'metric_name') or 'primary'))
    b_val = _ev.finite(_ev.field(rec, 'baseline_metric', 'comparator_metric'))
    r_dir = str(rec.get('direction') or 'maximize').strip().lower()
    ref_id = _ev.reference_id(rec).lower()
    if ref_id:
        ref = ledger_records.get(ref_id)
        if (not ref or ref is rec or ref.get('_retracted') or _ev.invalid(ref) or not _ev.compatible(rec, ref)
                or str(ref.get('status') or '').strip().lower() in _BAD_WINNING_RUN_STATUSES):
            return 'run %s cites a missing, withdrawn, incomplete or incompatible comparator' % run_id
        b_val = _ev.finite(_ev.field(ref, 'metric'))
        if b_val is None:
            return 'run %s comparator has no finite measurement' % run_id
    delta = _ev.finite(_ev.field(rec, 'delta'))
    if m_val is not None and b_val is not None:
        delta = (b_val - m_val) if r_dir == 'minimize' else (m_val - b_val)
    has_eff_win, has_eff_reg = _inspect_efficiency_delta(rec)
    if m_val is None and (_ev.field(rec, 'metric') is not None or not has_eff_win):
        return 'paper_matrix.winning_comparator_runs run %s lacks measured numeric metric' % run_id
    if delta is not None and delta < 0 and not has_eff_win:
        return 'paper_matrix.winning_comparator_runs run %s degraded primary metric without efficiency win (delta=%.4g)' % (run_id, delta)
    # A standalone observation belongs in the results table. Only the
    # specific "winning comparator" label requires evidence of a difference.
    if not has_eff_win and (delta is None or delta <= 0 or _ev.explicit_negative(outcome)):
        return 'run %s has no measured comparator gain. Keep the observation in the results table.' % run_id
    return None


def _check_minimum_viable_dose(dose, errors):
    if not isinstance(dose, dict):
        errors.append('selected_candidate/decision missing minimum_viable_dose object')
        return
    eval_n = dose.get('eval_units_min')
    if not isinstance(eval_n, int) or isinstance(eval_n, bool) or eval_n < 1:
        errors.append('minimum_viable_dose.eval_units_min must be a positive integer >= 1')
    if not _nonempty_str(dose.get('rationale'), 10):
        errors.append('minimum_viable_dose.rationale must be >= 10 characters explaining statistical power')
    is_train = bool(dose.get('is_training')) or (dose.get('train_examples_min') is not None)
    if is_train:
        train_n = dose.get('train_examples_min')
        bench_n = dose.get('benchmark_eval_size') or 0
        if not isinstance(train_n, int) or isinstance(train_n, bool) or train_n <= 0:
            errors.append('minimum_viable_dose.train_examples_min must be a positive integer for training interventions')
        elif isinstance(bench_n, int) and bench_n >= 1000 and train_n < 250:
            if not _nonempty_str(dose.get('dose_override_reason'), 15):
                errors.append(
                    'Micro-dose training mismatch: train_examples_min=%d against benchmark_eval_size=%d (<250 train rows) '
                    'without justified dose_override_reason' % (train_n, bench_n)
                )


def _check_evidence_refs(obj, decision, root, allow_offline_fallback, errors, warnings, strict_legacy=False):
    if decision not in ('INCUBATE_T2_T3', 'PIVOT_ARCHITECTURE', 'ENTER_PAPER_MATRIX'):
        return
    ledger = _load_verified_ledger(root)
    if ledger['sha_mismatches']:
        errors.extend(ledger['sha_mismatches'])
    refs = obj.get('evidence_refs')
    if not isinstance(refs, dict):
        if strict_legacy:
            errors.append('evidence_refs object is required for %s' % decision)
        else:
            warnings.append('evidence_refs omitted for %s; relying on internal empirical anomaly/observation' % decision)
        return

    entry_ids = [str(x).strip() for x in (refs.get('insightpro_entry_ids') or []) if str(x).strip()]
    paper_ids = [str(x).strip() for x in (refs.get('insightpro_paper_ids') or []) if str(x).strip()]
    lit_files = [str(x).strip() for x in (refs.get('literature_files') or []) if str(x).strip()]

    for eid in entry_ids:
        if eid not in ledger['verified_entry_ids']:
            errors.append(
                'Cited InsightPro entry_id %s is not present in SHA-256 verified %s/%s' % (
                    eid, EVIDENCE_DIR_NAME, LEDGER_NAME
                )
            )
    for pid in paper_ids:
        pid_norm = pid.lstrip('arxiv:').strip()
        if pid not in ledger['verified_paper_ids'] and pid_norm not in ledger['verified_arxiv_ids']:
            errors.append(
                'Cited InsightPro paper_id %s is not present in SHA-256 verified %s/%s' % (
                    pid, EVIDENCE_DIR_NAME, LEDGER_NAME
                )
            )

    min_lit_chars = 40 if strict_legacy else 15
    valid_lit = []
    missing_lit = []
    for lf in lit_files:
        lp = (Path(root) / lf) if not Path(lf).is_absolute() else Path(lf)
        try:
            ltxt = lp.read_text(encoding='utf-8', errors='replace').strip() if lp.is_file() else ''
        except OSError:
            ltxt = ''
        if len(ltxt) >= min_lit_chars:
            valid_lit.append(lf)
        else:
            missing_lit.append(lf)
    if missing_lit:
        errors.append('Cited local literature_files missing or empty: %s' % ', '.join(missing_lit))

    if not entry_ids and not paper_ids:
        if valid_lit:
            if not (allow_offline_fallback or ledger['api_errors']):
                warnings.append('Backed by local literature_files (%s) without InsightPro lookups' % ', '.join(valid_lit))
            else:
                warnings.append('Using offline literature_files fallback (%s) because InsightPro API was unavailable' % ', '.join(valid_lit))
        elif not missing_lit:
            if strict_legacy:
                errors.append(
                    'evidence_refs must cite >=1 verified InsightPro entry_id/paper_id or valid non-empty local literature_files (>=40 chars)'
                )
            else:
                warnings.append('No external literature refs cited for %s; internal empirical evidence accepted' % decision)


def verify_idea_decision(decision_path, root=Path('.'), mode='idea_checkpoint',
                         t1_locked=False, allow_offline_fallback=False, strict_legacy=False):
    root = Path(root)
    dp = Path(decision_path)
    errors = []
    warnings = []
    if not dp.is_file():
        return {
            'ok': False,
            'decision': None,
            'errors': ['Missing structured idea decision file: %s' % dp],
            'warnings': warnings,
            'normalized': None,
        }
    obj = _load_json(dp, None)
    if not isinstance(obj, dict):
        return {
            'ok': False,
            'decision': None,
            'errors': ['Invalid JSON object in %s' % dp],
            'warnings': warnings,
            'normalized': None,
        }

    decision = str(obj.get('decision') or '').strip()
    if decision not in VALID_DECISIONS:
        errors.append('decision must be one of %s, got %r' % (VALID_DECISIONS, decision))
    min_summary_len = 20 if strict_legacy else 10
    if not _nonempty_str(obj.get('summary'), min_summary_len):
        errors.append('summary must be a non-empty explanation (>= %d chars)' % min_summary_len)

    rubric_out = errors if strict_legacy else warnings
    if (mode == 'hard_pivot' or t1_locked) and decision == 'EXPLOIT_BOUNDED':
        rubric_out.append('EXPLOIT_BOUNDED is discouraged when mode=hard_pivot or T1 quota is locked')

    if mode == 'paper_matrix' or decision == 'ENTER_PAPER_MATRIX':
        if decision != 'ENTER_PAPER_MATRIX':
            errors.append('mode=paper_matrix requires decision=ENTER_PAPER_MATRIX')
        pm = obj.get('paper_matrix')
        win_runs = []
        if not isinstance(pm, dict):
            errors.append('ENTER_PAPER_MATRIX requires paper_matrix object')
        else:
            raw_wins = pm.get('winning_comparator_runs')
            if not isinstance(raw_wins, list) or not raw_wins:
                errors.append('paper_matrix.winning_comparator_runs must list >=1 verified passing run')
            else:
                win_runs = [str(w).strip() for w in raw_wins if str(w).strip()]
                if not win_runs:
                    errors.append('paper_matrix.winning_comparator_runs must contain non-empty run IDs')
                else:
                    ledger_records, has_exp_log = _load_exp_ledger_state(root)
                    if not has_exp_log:
                        errors.append(
                            'paper_matrix.winning_comparator_runs cannot be verified without logs/experiments.jsonl entries'
                        )
                    else:
                        for w in win_runs:
                            w_err = _validate_winning_comparator_run(w, ledger_records)
                            if w_err:
                                errors.append(w_err)
            cb = pm.get('cross_benchmarks_plan')
            if isinstance(cb, list):
                cb_clean = [str(x).strip().lower() for x in cb if str(x).strip()]
                if len(cb_clean) != len(set(cb_clean)):
                    errors.append('paper_matrix.cross_benchmarks_plan contains duplicate benchmark names')

            dp = pm.get('direct_parent_comparator')
            mc = pm.get('missing_critical_comparison')
            has_claim_plan = bool(
                (isinstance(dp, dict) and _nonempty_str(json.dumps(dp), 8) or _nonempty_str(dp, 6))
                and _nonempty_str(mc, 10)
            )
            if not has_claim_plan:
                if not _nonempty_str(pm.get('second_backbone_plan'), 10):
                    errors.append('paper_matrix must provide claim-focused (direct_parent_comparator + missing_critical_comparison) OR legacy second_backbone_plan')
                if not isinstance(cb, list) or len(cb) < 2:
                    errors.append('paper_matrix.cross_benchmarks_plan must specify >=2 unique benchmarks when claim-focused fields omitted')
                sb = pm.get('sota_baselines_from_cards')
                if not isinstance(sb, list) or len(sb) < 2:
                    errors.append('paper_matrix.sota_baselines_from_cards must list >=2 matched literature baselines when claim-focused fields omitted')
                ab = pm.get('ablation_plan')
                if not ab or (isinstance(ab, str) and len(ab.strip()) < 10) or (isinstance(ab, list) and len(ab) < 1):
                    errors.append('paper_matrix.ablation_plan must be non-empty when claim-focused fields omitted')
        em_path = root / 'paper/EVIDENCE_MATRIX.md'
        try:
            em_body = em_path.read_text(encoding='utf-8', errors='replace').strip() if em_path.is_file() else ''
        except OSError:
            em_body = ''
        if len(em_body) < 120 or ('|' not in em_body and '##' not in em_body):
            errors.append('ENTER_PAPER_MATRIX requires substantive paper/EVIDENCE_MATRIX.md (>= 120 chars with markdown headers/table)')
        elif win_runs and not any(w.lower() in em_body.lower() for w in win_runs):
            errors.append('paper/EVIDENCE_MATRIX.md must explicitly cite at least one winning_comparator_runs ID')
        _check_evidence_refs(obj, decision, root, allow_offline_fallback, errors, warnings, strict_legacy=strict_legacy)

    elif decision in ('INCUBATE_T2_T3', 'PIVOT_ARCHITECTURE'):
        bd = obj.get('bottleneck_diagnosis')
        bottleneck_layer = ''
        stalled_layers = []
        if not isinstance(bd, dict):
            rubric_out.append('bottleneck_diagnosis object omitted for %s' % decision)
        else:
            bottleneck_layer = str(bd.get('bottleneck_layer') or '').strip()
            if bottleneck_layer and bottleneck_layer not in VALID_LAYERS:
                rubric_out.append('bottleneck_diagnosis.bottleneck_layer outside standard layers %s' % (VALID_LAYERS,))
            elif strict_legacy and bottleneck_layer not in VALID_LAYERS:
                rubric_out.append('bottleneck_diagnosis.bottleneck_layer must be one of %s' % (VALID_LAYERS,))
            if not _nonempty_str(bd.get('evidence'), 12):
                rubric_out.append('bottleneck_diagnosis.evidence should summarize observed empirical failure evidence')
            raw_stalled = bd.get('stalled_unaligned_layers') or []
            if isinstance(raw_stalled, list):
                stalled_layers = [str(x).strip() for x in raw_stalled if str(x).strip()]

        cands = obj.get('candidates_evaluated')
        if not isinstance(cands, list) or len(cands) < 2:
            rubric_out.append('candidates_evaluated has < 2 distinct candidates')
        elif mode == 'hard_pivot':
            if not any(isinstance(c, dict) and str(c.get('intervention_tier') or '').upper() == 'T3' for c in cands):
                rubric_out.append('mode=hard_pivot typically compares a T3 candidate in candidates_evaluated')

        sel = obj.get('selected_candidate')
        if not isinstance(sel, dict):
            rubric_out.append('selected_candidate object omitted')
        else:
            if not _nonempty_str(sel.get('family_id'), 2):
                rubric_out.append('selected_candidate.family_id is recommended')
            tier = str(sel.get('intervention_tier') or '').upper()
            if tier not in ('T2', 'T3'):
                rubric_out.append('selected_candidate.intervention_tier is %r (not T2/T3)' % tier)
            if not _nonempty_str(sel.get('challenged_assumption'), 15):
                rubric_out.append('selected_candidate.challenged_assumption < 15 chars')
            if not _nonempty_str(sel.get('operator_diff'), 20 if strict_legacy else 8):
                rubric_out.append('selected_candidate.operator_diff is short')
            ilayer = str(sel.get('intervention_layer') or '').strip()
            if strict_legacy and ilayer not in VALID_LAYERS:
                rubric_out.append('selected_candidate.intervention_layer must be one of %s' % (VALID_LAYERS,))
            if ilayer and ilayer in stalled_layers:
                rubric_out.append(
                    'Bottleneck-layer mismatch: selected_candidate.intervention_layer=%s overlaps a previously stalled layer' % ilayer
                )
            if not _nonempty_str(sel.get('falsifiable_prediction'), 15):
                rubric_out.append('selected_candidate.falsifiable_prediction < 15 chars')
            if not _nonempty_str(sel.get('failure_conditions'), 15):
                rubric_out.append('selected_candidate.failure_conditions < 15 chars')
            _check_anti_reskinned_t1(sel, bottleneck_layer, rubric_out)

            delta = sel.get('delta_vs_neighbor') if isinstance(sel.get('delta_vs_neighbor'), dict) else obj.get('delta_vs_neighbor')
            if not isinstance(delta, dict):
                rubric_out.append('delta_vs_neighbor omitted')
            else:
                for dk in ('closest_prior_work', 'borrowed_mechanism', 'concrete_delta', 'prior_pitfall_avoided'):
                    if not _nonempty_str(delta.get(dk), 6):
                        rubric_out.append('delta_vs_neighbor.%s is short/omitted' % dk)

            dose = sel.get('minimum_viable_dose') if isinstance(sel.get('minimum_viable_dose'), dict) else obj.get('minimum_viable_dose')
            _check_minimum_viable_dose(dose, rubric_out)

        _check_evidence_refs(obj, decision, root, allow_offline_fallback, errors, warnings, strict_legacy=strict_legacy)

    elif decision == 'CAUSAL_DIAGNOSE':
        if not _nonempty_str(obj.get('discriminating_prediction') or obj.get('falsifiable_prediction'), 15):
            rubric_out.append('CAUSAL_DIAGNOSE should state discriminating_prediction (>= 15 chars)')

    ok = len(errors) == 0
    return {
        'ok': ok,
        'decision': decision,
        'errors': errors,
        'warnings': warnings,
        'normalized': obj if ok else None,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command')
    pv = sub.add_parser('verify')
    pv.add_argument('decision_json')
    pv.add_argument('--root', default='.')
    pv.add_argument('--mode', default='idea_checkpoint', choices=('idea_checkpoint', 'hard_pivot', 'paper_matrix'))
    pv.add_argument('--t1-locked', action='store_true')
    pv.add_argument('--allow-offline-fallback', action='store_true')
    pv.add_argument('--strict-legacy', action='store_true')
    pv.add_argument('--json', action='store_true')

    args = parser.parse_args(argv)
    if args.command != 'verify':
        parser.print_help()
        return 64
    res = verify_idea_decision(
        args.decision_json,
        root=args.root,
        mode=args.mode,
        t1_locked=bool(args.t1_locked),
        allow_offline_fallback=bool(args.allow_offline_fallback),
        strict_legacy=bool(args.strict_legacy),
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print('IDEA_GATE=%s decision=%s errors=%d warnings=%d' % (
            'PASS' if res['ok'] else 'FAIL', res.get('decision'), len(res['errors']), len(res['warnings']),
        ))
        for e in res['errors']:
            print('  ERROR:', e)
        for w in res['warnings']:
            print('  WARN:', w)
    return 0 if res['ok'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
