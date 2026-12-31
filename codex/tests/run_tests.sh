#!/usr/bin/env bash
# One-command regression suite (T01): queue state machine, runtime/idle suites, companion & installer scenarios.
set -e
cd "$(dirname "$0")/.."
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ ! -d "$REPO_ROOT/console" ] && [ -d "$REPO_ROOT/../console" ]; then
  REPO_ROOT="$(cd "$REPO_ROOT/.." && pwd)"
fi

# Screen-based tests run sequentially so screen sessions never collide.
python3 tests/queue_state_test.py
python3 tests/queue_integration_test.py  # real screen/process chain (E04 guard), skips if no screen
python3 tests/queue_namespace_test.py     # real screen namespace coexistence (E05), skips if no screen

# Drift / syntax verification before parallel runtime tests.
if [ -f "$REPO_ROOT/scripts/check-runtime-drift.py" ]; then
  python3 "$REPO_ROOT/scripts/check-runtime-drift.py"
fi

TESTS=(
  tests/v40_p0_evidence_view_test.py
  tests/v40_projection_integrity_test.py
  tests/v40_receipt_projection_test.py
  tests/v40_experience_store_test.py
  tests/v40_lens_experience_test.py
  tests/v40_experience_handoff_test.py
  tests/v40_method_fusion_test.py
  tests/v40_premise_test.py
  tests/v40_candidate_first_test.py
  tests/v40_evolution_test.py
  tests/supervisor_research_test.py
  tests/supervisor_telemetry_test.py
  tests/shared_measurements_test.py
  tests/research_material_test.py
  tests/research_investment_test.py
  tests/async_patrol_test.py
  tests/design_observer_test.py
  tests/lens_local_challenge_test.py
  tests/supervisor_literature_test.py
  tests/mandate419_test.py
  tests/lens_focus419_test.py
  tests/supervisor_global419_test.py
  tests/supervisor_delivery_test.py
  tests/claude_argv_test.py
  tests/job_accounting_test.py
  tests/job_delivery_test.py
  tests/batch_delivery_test.py
  tests/batch_adapter_test.py
  tests/batch_events_test.py
  tests/batch_projection_test.py
  tests/batch_sources_test.py
  tests/wait_review_detail_test.py
  tests/lens_supervisor_test.py
  tests/batch_outcomes_test.py
  tests/observer_scope_test.py
  tests/v41_writing_test.py
  tests/v402_experience_test.py
  tests/v402_passage_test.py
  tests/v402_peers_test.py
  tests/v402_scout_test.py
  tests/v384_lens_and_runtime_test.py
  tests/v382_upgrade_test.py
  tests/v382_continuity_test.py
  tests/v38_harvest_test.py
  tests/v38_dispatch_test.py
  tests/v38_usage_test.py
  tests/v38_wait_test.py
  tests/v38_quota_test.py
  tests/lemvo_v37_test.py
  tests/lemvo_v371_identity_test.py
  tests/lemvo_v371_events_test.py
  tests/lemvo_v371_handoff_test.py
  tests/lemvo_v371_parallel_delivery_test.py
  tests/lemvo_v371_evidence_delivery_test.py
  tests/lemvo_v371_brief_test.py
  tests/ideation_blindtest_fixture_test.py
  tests/construction_context_test.py
  tests/runtime_policy_test.py
  tests/runtime_liveness_test.py
  tests/runtime_scalability_test.py
  tests/runtime_inflight_test.py
  tests/runtime_contract_test.py
  tests/runtime_workunit_test.py
  tests/runtime_dispatch_test.py
  tests/runtime_handoff_order_test.py
  tests/runtime_job_events_test.py
  tests/event_runtime_install_test.py
  tests/runtime_event_adapter_test.py
  tests/execution_owner_lock_test.py
  tests/native_event_runtime_test.py
  tests/runtime_idle_settlement_test.py
  tests/research_strategy_test.py
  tests/lemvo_v31_ideation_test.py
  tests/lemvo_v32_loop_test.py
  tests/lemvo_v35_test.py
  tests/lemvo_v36_test.py
  tests/paper_search_test.py
)
for opt in tests/arbor_construction_test.py tests/pro_context_test.py tests/team_classification_test.py tests/gpu_pool_test.py; do
  [ -f "$opt" ] && TESTS+=("$opt")
done
if [ -f "$REPO_ROOT/console/tests/test_console.py" ]; then
  TESTS+=("$REPO_ROOT/console/tests/test_console.py")
fi
if [ -f "$REPO_ROOT/desktop/tests/test_dispatch.py" ]; then
  TESTS+=("$REPO_ROOT/desktop/tests/test_dispatch.py")
fi
if [ -f "$REPO_ROOT/desktop/tests/test_install.py" ]; then
  TESTS+=("$REPO_ROOT/desktop/tests/test_install.py")
fi

JOBS="${LEMVO_TEST_JOBS:-4}"
python3 - "$JOBS" "${TESTS[@]}" <<'PYRUN'
import concurrent.futures, subprocess, sys, time

workers = max(1, int(sys.argv[1]))
tests = sys.argv[2:]
failures = []
t0 = time.monotonic()

def run_one(path):
    s = time.monotonic()
    res = subprocess.run([sys.executable, path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    return path, res.returncode, time.monotonic() - s, res.stdout

with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
    futs = [pool.submit(run_one, p) for p in tests]
    for fut in concurrent.futures.as_completed(futs):
        path, rc, dt, out = fut.result()
        status = 'PASS' if rc == 0 else f'FAIL(rc={rc})'
        print(f'[{status}] {path} ({dt:.2f}s)', flush=True)
        if rc != 0:
            failures.append((path, rc, out))

if failures:
    for path, rc, out in failures:
        print(f'=== FAILURE OUTPUT: {path} (rc={rc}) ===', file=sys.stderr)
        print(out, file=sys.stderr)
    raise SystemExit(1)
print(f'Parallel Python tests passed ({len(tests)} suites in {time.monotonic() - t0:.2f}s, workers={workers})')
PYRUN

bash tests/installer_test.sh
echo "== ALL TEST SUITES PASSED =="
