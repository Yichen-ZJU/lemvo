#!/usr/bin/env bash
# lemvo-run v6 — wait/reply closure, construction accounting, scoped instructions
#  C1 原子 owner 锁：锁目录在临时目录完整初始化后原子 rename 发布（不存在
#     "mkdir 成功但 PID 未写完"窗口）；缺/坏 PID 一律不判死 owner（宽限期内
#     等待，超宽限才隔离）；退出清理核对锁身份，绝不误删他人锁；PID 复用
#     防护（记录 /proc starttime 并核对）。
#  C2 guided 常驻等待 + 双向切换：guided 控制器不退出；switch unattended
#     无 owner 自动拉起（nohup）；等待作业期间同样读取模式请求。
#  C3 steer 不可变队列：同目录隐藏临时文件写完 + 原子 rename 发布 q-ID；
#     写失败不发布；调用者原始文件只读；失败/中断不归档未确认消息。
#  C4 作业终态六态分离：running / ended / succeeded / failed / timed_out /
#     unknown（+stale）；合法 JSON 但根/元素形状错 = CORRUPT 非 DONE；
#     result JSON 按 run_id/status/exit_code 判定（非 JSON 哨兵文件向后兼容
#     视为成功）；超时回执保留 run_id+进程身份+输出路径；作业历史入
#     .lemvo-jobs-history.jsonl，登记文件一律保留不静默删。
#  C5 启动先对账 + 未结算轮恢复：活作业等待不调模型；turns/ 内未结算轮
#     （adapter 存活→接管观察；孤儿引擎→等结束后回收；双亡→--recover 幂等
#     结算，不重跑实验）；已结束未消费 → 回执注入分析。
#  C6 阻塞原因映射：引擎结构化 reason（HOLD*→WAITING_USER、BLOCKED*→
#     BLOCKED、CAMPAIGN_DONE→COMPLETED），按 reason 转状态，不空转耗轮。
#  E1 start/advance 共用 step：入队→对账→组装本批 steer+回执→派发→本批
#     成功后才确认（advance 也注入回执；活作业时指导先入队再返回等待）。
#  控制动作词汇（.lemvo-control.jsonl）：continue / waiting_jobs / needs_user /
#     completed / paused / runtime_error —— 与 result.json next_action 同词汇。
#     paused（r29-fix2）= 运行器暂停（轮预算用完等），不表示课题完成。
# 架构不变：控制器（零模型调用）→ autoloop 单轮原语 → 引擎。
# 状态机：RUNNING / WAITING_JOB / WAITING_USER / BLOCKED / COMPLETED
# 用法：
#   lemvo-run.sh start   <projdir> [--engine codex|claude] [--max-turns N|unlimited]
#   lemvo-run.sh supervise <projdir> [start options]  # foreground crash recovery for unattended projects
#   lemvo-run.sh advance <projdir> [steer文件]     # owner 活跃=提交请求；无 owner=锁下单轮
#   lemvo-run.sh switch  <projdir> guided|unattended  # 双向；切 unattended 时无 owner 自动拉起
#   lemvo-run.sh steer   <projdir> <消息文件>       # 入不可变队列（原子发布）
#   lemvo-run.sh purge   <projdir>                  # 毒会话/空转救援：归档会话与轮证据、清 SID、
#                                                   # 保留 STATE/预算/产物；活 owner 须先停
#   lemvo-run.sh fork-branch <projdir> [target_dir] # 在原章程下新建洁净分支工作区（旧工作区保留收回执）
#   lemvo-run.sh status  <projdir>
set -uo pipefail
CMD="${1:-}"; PROJ="${2:-}"
INVOKED_ENTRY="$0"
SELF_REAL="$(readlink -f "$0" 2>/dev/null || python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$0")"
LEMVO_HOME_DIR="${LEMVO_HOME:-$HOME/.lemvo}"
LEMVO_HOME_REAL="$(readlink -f "$LEMVO_HOME_DIR" 2>/dev/null || python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$LEMVO_HOME_DIR" 2>/dev/null || printf '%s' "$LEMVO_HOME_DIR")"
CANONICAL_ENTRY="$LEMVO_HOME_DIR/lemvo-run.sh"
if [ "${LEMVO_PIN_RELEASE:-0}" != "1" ] && [ "${LEMVO_AUTO_FORWARDED:-0}" != "1" ]; then
  case "$SELF_REAL" in
    "$LEMVO_HOME_DIR/releases/"*|"$LEMVO_HOME_REAL/releases/"*|"$HOME/.claude/skills/research-orchestrator/templates/"*|"$HOME/.codex/skills/research-orchestrator/templates/"*|/data2/yyc/codex-home/skills/research-orchestrator/templates/*)
      if [ -f "$LEMVO_HOME_DIR/current/templates/lemvo-run.sh" ]; then
        _CUR_REAL="$(readlink -f "$LEMVO_HOME_DIR/current/templates/lemvo-run.sh" 2>/dev/null || python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$LEMVO_HOME_DIR/current/templates/lemvo-run.sh")"
        _TARGET_ENTRY="$CANONICAL_ENTRY"; [ -f "$_TARGET_ENTRY" ] || _TARGET_ENTRY="$LEMVO_HOME_DIR/current/templates/lemvo-run.sh"
        if [ -n "$_CUR_REAL" ] && [ "$_CUR_REAL" != "$SELF_REAL" ] && [ -f "$(dirname "$_CUR_REAL")/runtime-support.py" ] && bash -n "$_CUR_REAL" 2>/dev/null; then
          [ "$CMD" != "doctor" ] && echo "[lemvo] auto-forwarding $(basename "$(dirname "$(dirname "$SELF_REAL")")") -> current ($(basename "$(dirname "$(dirname "$_CUR_REAL")")"))" >&2
          export LEMVO_AUTO_FORWARDED=1
          exec bash "$_TARGET_ENTRY" "$@"
        fi
      fi
      ;;
  esac
fi
HERE="$(cd "$(dirname "$SELF_REAL")" && pwd -P)"
SELF="$HERE/$(basename -- "$SELF_REAL")"
RUNTIME_SUPPORT="$HERE/runtime-support.py"
RUNTIME_CONTRACT="$HERE/runtime-contract.py"
JOB_EVENTS="$HERE/job-events.py"
RUNTIME_IDLE="$HERE/runtime-idle.py"
[ -f "$RUNTIME_SUPPORT" ] || { echo "Missing runtime-support.py: install the complete research-orchestrator skill."; exit 64; }
[ -f "$RUNTIME_CONTRACT" ] || { echo "Missing runtime-contract.py: install the complete runtime bundle."; exit 64; }
[ -f "$JOB_EVENTS" ] || { echo "Missing job-events.py: install the complete runtime bundle."; exit 64; }
[ -f "$RUNTIME_IDLE" ] || { echo "Missing runtime-idle.py: install the complete runtime bundle."; exit 64; }
AUTOLOOP="${AUTOLOOP_SCRIPT:-$HERE/autoloop-reference.sh}"
MODE_F=.lemvo-mode; ENGINE_F=.lemvo-engine; STATUS_F=.lemvo-status
LOCKD=.lemvo-owner.lock; QUEUE=.lemvo-steer-queue; ARCHIVE=.lemvo-steer-archive
JOBS=.lemvo-jobs.json; JOBS_HIST=.lemvo-jobs-history.jsonl; RECEIPTS=.lemvo-receipts
REQ_ADV=.lemvo-advance-request; RUNLOG=.lemvo-run.log; CONTROL_LOG=.lemvo-control.jsonl
TURNSD=turns
POLL="${LEMVO_POLL_SEC:-15}"; TURN_GAP_SEC="${TURN_GAP_SEC:-5}"
MAX_TURNS_DEFAULT="${MAX_TURNS:-unlimited}"
TRANSIENT_MAX="${ENGINE_FAIL_MAX:-0}"; ENGINE_FAIL_MAX="${ENGINE_FAIL_MAX:-3}"
LOCK_GRACE="${LEMVO_LOCK_GRACE:-60}"

say() { echo "[$(date +%F\ %H:%M:%S)] $*"; }
log() { say "$*" >> "$RUNLOG" 2>/dev/null; say "$*"; }
CTL_LAST=""
set_status() {  # $1=状态[|细节]（或 $1=状态 $2=细节）；中央解析 state|detail——
                # R5：调用方单参 "RUNNING|turn-1" 与双参 "RUNNING" turn-1 等价，
                # 控制日志记录准确的 state/action 对，不把正常态记成 runtime_error
  local raw="${1:-}" st det
  st="${raw%%|*}"; det=""
  case "$raw" in *\|*) det="${raw#*|}";; esac
  [ -n "${2:-}" ] && det="$2"
  echo "${st}|${det}|turn=$(cat .lemvo-turn-count 2>/dev/null || echo 0)|$(date -u +%FT%TZ)" > "$STATUS_F"
  local act
  case "$st" in
    RUNNING) act=continue;;
    WAITING_JOB) act=waiting_jobs;;
    HANDED_OFF) act=handed_off;;
    WAITING_USER|BLOCKED|STALLED) act=needs_user;;
    COMPLETED) act=completed;;
    PAUSED) act=paused;;   # r29-fix2：运行器暂停（如 max-turns）——非课题完成
    *) act=runtime_error;;
  esac
  if [ "${st}${det}" != "$CTL_LAST" ]; then
    CTL_LAST="${st}${det}"
    printf '{"ts":"%s","state":"%s","detail":"%s","action":"%s","turn":%s}\n' \
      "$(date -u +%FT%TZ)" "$st" "$det" "$act" "$(cat .lemvo-turn-count 2>/dev/null || echo 0)" >> "$CONTROL_LOG" 2>/dev/null
    case "$st" in
      WAITING_USER|COMPLETED|PAUSED|BLOCKED|STALLED)
        _GP_DIR="${LEMVO_GPU_POOL_STATE:-$HOME/.local/state/lemvo/gpu-pool}"
        if [ "${LEMVO_GPU_POOL_AUTOSYNC:-1}" != "0" ] && [ -f "$_GP_DIR/daemon.json" ]; then
          python3 "$RUNTIME_SUPPORT" gpu-pool-sync idle >/dev/null 2>&1 || true
        fi;;
    esac
  fi
}

usage() { sed -n '2,/^set -uo pipefail/{/^#/p;}' "$SELF" | sed 's/^# \{0,1\}//'; exit 64; }
[ -n "$CMD" ] && [ -n "$PROJ" ] || usage
cd "$PROJ" || { echo "项目目录不存在: $PROJ"; exit 64; }
PROJ="$(pwd -P)"

pid_start() {  # /proc/PID/stat 第 22 字段（ starttime ）；strip 掉 comm 后第 20
  sed 's/.*) //' "/proc/$1/stat" 2>/dev/null | cut -d' ' -f20
}
pid_live_identity() {
  [ -n "${1:-}" ] && [ -n "${2:-}" ] || return 1
  [ "$(pid_start "$1")" = "$2" ] || return 1
  [ "$(sed 's/.*) //' "/proc/$1/stat" 2>/dev/null | cut -d' ' -f1)" != "Z" ]
}

# ── C1：原子 owner 锁（临时目录完整初始化 → rename 发布；身份核对）──
owner_alive() {  # 0=存活 1=已死/无锁（可接管） 2=初始化中/身份未知（不抢）
  [ -d "$LOCKD" ] || return 1
  local pid st
  pid=$(cat "$LOCKD/pid" 2>/dev/null || echo "")
  case "$pid" in ''|*[!0-9]*) return 2;; esac   # 缺/坏 PID：不判死 owner（C1）
  [ "$pid" -gt 0 ] || return 2
  kill -0 "$pid" 2>/dev/null || return 1
  grep -aq "lemvo-run" "/proc/$pid/cmdline" 2>/dev/null || return 1   # -a：/proc cmdline 含 NUL，ugrep/部分 grep 缺 -a 时全判不匹配
  st=$(cat "$LOCKD/starttime" 2>/dev/null || true)   # PID 复用防护
  if [ -n "$st" ] && [ "$st" != "$(pid_start "$pid")" ]; then return 1; fi
  return 0
}
execution_lease_release() {
  # Signal only this controller's verified CPU lease, never a model/job process.
  if pid_live_identity "${EXEC_LEASE_PID:-}" "${EXEC_LEASE_START:-}"; then
    kill "$EXEC_LEASE_PID" 2>/dev/null || true
    wait "$EXEC_LEASE_PID" 2>/dev/null || true
  fi
  [ -n "${EXEC_LEASE_READY:-}" ] && rm -f "$EXEC_LEASE_READY"
  EXEC_LEASE_PID=""; EXEC_LEASE_START=""; EXEC_LEASE_READY=""
}
execution_lease_take() {
  local token i
  # No shared lock FD is ever opened in Bash: even ordinary sleep/Python children
  # must not keep a killed controller's dispatch lease alive.
  mkdir -p .runtime-events || return 1
  token="$$-$(date +%s%N)"
  EXEC_LEASE_READY=".runtime-events/execution-lease-$token.json"
  python3 "$RUNTIME_SUPPORT" execution-lease "$$" "$(pid_start $$)" "$EXEC_LEASE_READY" "$token" >/dev/null 2>&1 &
  EXEC_LEASE_PID=$!; EXEC_LEASE_START="$(pid_start "$EXEC_LEASE_PID")"
  for ((i=0; i<250; i++)); do
    [ -f "$EXEC_LEASE_READY" ] && break
    kill -0 "$EXEC_LEASE_PID" 2>/dev/null || break
    sleep .02
  done
  if grep -q '"state": "acquired"' "$EXEC_LEASE_READY" 2>/dev/null; then return 0; fi
  execution_lease_release
  say "项目已有科研执行 owner（native 或 Lemvo controller）或 lease 未启动——不并行派发"
  return 1
}
owner_take() {
  local st td
  execution_lease_take || return 1
  owner_alive; st=$?
  if [ "$st" -eq 0 ]; then return 1; fi
  if [ "$st" -eq 2 ]; then
    local age
    age=$(( $(date +%s) - $(stat -c %Y "$LOCKD" 2>/dev/null || date +%s) ))
    if [ "$age" -gt "$LOCK_GRACE" ]; then
      mv "$LOCKD" "$LOCKD.stale-$(date +%s%N)" 2>/dev/null && log "owner 锁无 PID 且超宽限 ${LOCK_GRACE}s——隔离"
    else
      log "owner 锁初始化中（缺 PID，宽限内）——不抢锁"; return 1
    fi
  else
    mv "$LOCKD" "$LOCKD.stale-$(date +%s%N)" 2>/dev/null && log "已核死 owner 锁隔离（PID 死亡/身份不符）"
  fi
  td="$LOCKD.take-$$-$(date +%s%N)"
  rm -rf "$td"
  mkdir "$td" || return 1
  echo $$ > "$td/pid"; date -u +%FT%TZ > "$td/started"
  pid_start $$ > "$td/starttime" 2>/dev/null; hostname > "$td/host" 2>/dev/null
  if mv -T "$td" "$LOCKD" 2>/dev/null; then return 0; fi   # 原子发布（rename 语义：目标已存在即失败，双发窗口关闭）
  rm -rf "$td"; return 1
}
owner_release() {  # 只清自己名下的锁（核对身份，防旧进程清新 owner 的锁）
  [ "$(cat "$LOCKD/pid" 2>/dev/null || echo)" = "$$" ] && rm -rf "$LOCKD"
  execution_lease_release
}
owner_pid() { [ -d "$LOCKD" ] && cat "$LOCKD/pid" 2>/dev/null || echo 0; }

mode_now() { cat "$MODE_F" 2>/dev/null || echo guided; }
engine_now() { cat "$ENGINE_F" 2>/dev/null || echo codex; }

# ── 引擎/轮在途身份（round-23：PID+starttime 双核验，无身份不作为凭据）──
engine_pid_alive() {
  local f=.autoloop-engine.pid pid st
  read -r pid st 2>/dev/null < "$f" || return 1
  case "$pid" in ''|*[!0-9]*) return 1;; esac
  [ -n "$st" ] || return 1   # 旧格式（裸 PID）无身份——不认，防误伤他项目进程
  kill -0 "$pid" 2>/dev/null || return 1
  [ "$(pid_start "$pid" 2>/dev/null)" = "$st" ] || return 1
  grep -aqE "codex|claude" "/proc/$pid/cmdline" 2>/dev/null   # -a：同 owner_alive，NUL cmdline 在 ugrep 下无 -a 不匹配
}
turn_inflight() {  # .autoloop-turn-active = turn_id|adapter_pid|adapter_start
  local tid apid ast
  if [ ! -f .autoloop-turn-active ]; then
    engine_pid_alive && return 0
    return 1
  fi
  IFS='|' read -r tid apid ast < .autoloop-turn-active 2>/dev/null || { rm -f .autoloop-turn-active; return 1; }
  if pid_live_identity "$apid" "$ast"; then
    return 0   # adapter 仍在整轮结算中（模型结束≠结算结束）
  fi
  engine_pid_alive && return 0   # adapter 亡而孤儿引擎尚在——同样在途
  rm -f .autoloop-turn-active
  return 1
}

# ── C3：原子入队（隐藏临时文件 → rename 发布；失败不发布）──
enqueue_steer() {  # $1=内容来源文件（只读复制） $2=标签；输出发布路径
  local src="$1" tag="${2:-msg}" pub
  shift 2
  [ -f "$src" ] || return 1
  mkdir -p "$QUEUE"
  pub=$(python3 "$RUNTIME_CONTRACT" enqueue "$src" "$tag" "$@") || return 1
  local qlist
  qlist=$(mktemp); echo "$pub" > "$qlist"
  python3 "$RUNTIME_SUPPORT" delivery queued "$qlist" >&2
  rm -f "$qlist"
  echo "$pub"
}

# ── 子命令 ──
case "$CMD" in
  pause) touch .lemvo-paused; exit $?;;
  unpause) rm -f .lemvo-paused; exit $?;;
  supervise)
    shift 2
    exec python3 "$RUNTIME_SUPPORT" supervise "$SELF" "$@";;
  stage-ready) [ ! -f .lemvo-paused ]; exit $?;;
  track)
    shift 2
    python3 "$RUNTIME_CONTRACT" track "$@"; exit $?;;
  renew)
    python3 "$RUNTIME_SUPPORT" renew-turn "${3:-1800}"; exit $?;;
  doctor)
    python3 "$RUNTIME_SUPPORT" doctor "$SELF" "$INVOKED_ENTRY"; exit $?;;
  repair-prep)
    [ -n "${3:-}" ] && [ -n "${4:-}" ] || { echo 'repair-prep <project> <incident-archive> <reason> [--apply]'; exit 64; }
    python3 "$RUNTIME_SUPPORT" repair-prep "$3" "$4" "${5:-}"; exit $?;;
  retry-recovery)
    [ -n "${3:-}" ] || exit 64
    owner_alive && { echo 'Stop the controller before retrying a reviewed historical turn.'; exit 1; }
    python3 "$RUNTIME_SUPPORT" recovery-mark "$3" pending operator-retry; exit $?;;
  delegation)
    case "${3:-}" in auto|inline) echo "$3" > .lemvo-delegation;; *) echo "delegation: auto|inline"; exit 64;; esac
    say "delegation=$3 (effective at the next turn; running experiments continue)"; exit 0;;
  switch)
    case "${3:-}" in
      guided) echo guided > "$MODE_F"; log "已请求切 guided（轮边界生效；控制器保持驻留等请求）";;
      unattended)
        echo unattended > "$MODE_F"
        owner_alive; local_st=$?
        if [ "$local_st" -eq 0 ]; then
          say "已切 unattended——驻留控制器将自动恢复推进（含等待作业期间）"
        elif [ "$local_st" -eq 2 ]; then
          say "owner 锁初始化中——不重复拉起，稍后用 status 复查"
        else
          say "无活跃控制器——自动拉起（nohup，日志 $RUNLOG）"
          SPAWN_ENTRY="$SELF"
          case "$SELF_REAL" in
            "$LEMVO_HOME_DIR/releases/"*|"$LEMVO_HOME_REAL/releases/"*|"$HOME/.claude/skills/research-orchestrator/templates/"*|"$HOME/.codex/skills/research-orchestrator/templates/"*|/data2/yyc/codex-home/skills/research-orchestrator/templates/*)
              if [ "${LEMVO_PIN_RELEASE:-0}" != "1" ]; then
                if [ -f "$CANONICAL_ENTRY" ]; then SPAWN_ENTRY="$CANONICAL_ENTRY"; elif [ -f "$LEMVO_HOME_DIR/current/templates/lemvo-run.sh" ]; then SPAWN_ENTRY="$LEMVO_HOME_DIR/current/templates/lemvo-run.sh"; fi
              fi;;
          esac
          nohup bash "$SPAWN_ENTRY" start "$PROJ" --resume >> "$RUNLOG" 2>&1 &
          say "控制器已拉起 pid=$!"
        fi;;
      *) usage;;
    esac; exit 0;;
  steer)
    SRC="${3:?用法: lemvo-run.sh steer <projdir> <消息文件>}"
    [ -f "$SRC" ] || { echo "指导文件不存在: $SRC"; exit 64; }
    PUB=$(enqueue_steer "$SRC" "steer" "${@:4}") || { echo "指导入队失败（未发布）"; exit 1; }
    say "指导已入队（$(basename "$PUB")，原子发布；调用者文件未动）"; exit 0;;
  status)
    echo "mode=$(mode_now) engine=$(engine_now) owner_pid=$(owner_pid) alive=$(owner_alive && echo yes || echo no)"
    [ -f "$STATUS_F" ] && echo "status=$(cat "$STATUS_F")"
    echo "steer_pending=$(ls "$QUEUE"/q-*.md 2>/dev/null | wc -l) receipts_unconsumed=$(grep -l '"consumed": false' "$RECEIPTS"/*.json 2>/dev/null | wc -l)"
    echo "turn_inflight=$(turn_inflight && echo yes || echo no)"
    [ -f .lemvo-inflight.json ] && { echo 'last_inflight_observation:'; cat .lemvo-inflight.json; }
    [ -f .lemvo-wait-state.json ] && { echo 'wait_contract:'; cat .lemvo-wait-state.json; }
    [ -f "$CONTROL_LOG" ] && echo "last_control=$(tail -1 "$CONTROL_LOG" 2>/dev/null)"
    [ -f "$JOBS" ] && { echo "active jobs:"; cat "$JOBS"; }
    exit 0;;
esac

# ── C4：作业终态判定（六态；形状错=CORRUPT；result JSON 严格判定）──
drain_deliveries() {
  [ -d .lemvo-delivery ] || return 0
  local item
  for item in .lemvo-delivery/*.pending; do
    [ -f "$item" ] || continue
    turn_inflight && return 0
    python3 -I -B "$HERE/job-delivery.py" drain || log "Delivery deferred"
    break
  done
}
jobs_reconcile_once() {  # EVENTS: unconsumed branch terminal, even with live siblings.
  python3 "$JOB_EVENTS" reconcile --stamp-started "$JOBS" .lemvo-jobstates.json "$RECEIPTS"
}
stamp_jobs_started() {
  python3 "$JOB_EVENTS" stamp-started "$JOBS" >/dev/null 2>&1 || true
}
write_receipts() {  # Repeated all-terminal reconciliation must not duplicate events.
  python3 "$JOB_EVENTS" publish .lemvo-jobstates.json "$RECEIPTS"
}
pending_receipt_paths() {  # Read only; also used to wake a settled idle worker.
  python3 "$RUNTIME_SUPPORT" receipts-pending "$RECEIPTS" 20
}
consume_receipts_snapshot() {  # 未消费回执 → 合并消息路径；只取前 20 且只确认这 20
  local f out
  local -a paths
  f=$(pending_receipt_paths) || return 1
  [ -n "$f" ] || return 0
  out=$(mktemp) || return 1
  printf '%s\n' "$f" > "$out.list" || return 1
  mapfile -t paths < "$out.list" || return 1
  python3 "$RUNTIME_SUPPORT" receipts-format "$out" "${paths[@]}" || { rm -f "$out" "$out.list"; return 1; }
  echo "$out"
}
mark_receipts_consumed() {  # 只确认 $1 清单内的（本批成功后才确认）
  local listf="${1:-}"
  [ -z "$listf" ] && return 0
  python3 "$RUNTIME_SUPPORT" receipts-consume "$listf"
}
confirm_receipt_batch() {
  local turn_dir="$1"
  if [ -s "$turn_dir/job-batch.list" ]; then
    mark_receipts_consumed "$turn_dir/job-batch.list" || return 1
  fi
  if [ -s "$turn_dir/work-result.json" ] && grep -q '"handled_events"' "$turn_dir/work-result.json"; then
    python3 "$JOB_EVENTS" confirm-observed "$turn_dir" "$RECEIPTS" >/dev/null || return 1
  fi
  return 0
}

# ── steer 队列快照（只扫已原子发布的不可变文件）──
steer_snapshot() {
  python3 "$RUNTIME_CONTRACT" snapshot
}
steer_archive_consumed() {  # 仅归档本轮快照清单内的（轮中提交的留队列；失败不归档）
  local listf="${1:-}"
  [ -z "$listf" ] && return 0
  mkdir -p "$ARCHIVE"
  while IFS= read -r f; do
    [ -f "$f" ] && mv "$f" "$ARCHIVE/$(basename "$f")"
  done < "$listf"
}

# ── 对账门（返回 0=可推进；1=有活作业）──
reconcile_gate() {
  ST=$(jobs_reconcile_once) || ST=CORRUPT
  case "$ST" in
    EVENTS)
      export LEMVO_RESOURCE_WAKE="$(python3 "$RUNTIME_SUPPORT" receipts-wake-kind "$RECEIPTS" 2>/dev/null || echo job-terminal)";;  # Preserve mixed live registrations.
    PENDING*) say "有作业在跑（${ST#PENDING }）——本轮不推进，等待完成"; return 1;;
    TIMEOUT) write_receipts timeout; mv "$JOBS" "$JOBS.pending-receipt-$(date +%s)" 2>/dev/null;;
    ENDED)   write_receipts ended;   mv "$JOBS" "$JOBS.pending-receipt-$(date +%s)" 2>/dev/null;;
    CORRUPT) mv "$JOBS" "$JOBS.corrupt-$(date +%s)" 2>/dev/null
             CORRUPT_NOTE=$(mktemp)
             echo "作业登记 .lemvo-jobs.json 损坏/形状错已隔离——请重建作业清单并核对在跑训练（勿重跑同 run_id）" > "$CORRUPT_NOTE"
             enqueue_steer "$CORRUPT_NOTE" "sys-corrupt" >/dev/null; rm -f "$CORRUPT_NOTE";;
    DONE) if [ -f "$JOBS" ]; then write_receipts done; mv "$JOBS" "$JOBS.pending-receipt-$(date +%s)" 2>/dev/null;
              log "作业全部成功——回执已写，登记保留待引擎消费"; fi;;
  esac
  return 0
}

# ── 未结算轮恢复（C5/R2/R3：接管观察 → 孤儿回收 → 幂等结算，不重跑实验）──
recover_turns() {
  local td action plan needs_more=0
  [ -d "$TURNSD" ] || return 0
  plan=$(mktemp)
  LEMVO_RECOVERY_OWNER=$$ python3 "$RUNTIME_SUPPORT" recovery-plan > "$plan" || { rm -f "$plan"; return 1; }
  while IFS='|' read -r action td; do
    case "$action" in
      wait) set_status "WAITING_JOB|adopt-turn"; rm -f "$plan"; return 1;;
      more) needs_more=1; continue;;
      recover)
        log "回收未结算轮 $td（单次尝试，不重跑实验）"
        if ! timeout "${LEMVO_RECOVERY_CALL_SEC:-30}" bash "$AUTOLOOP" --recover "$PROJ" "$td" >> "$RUNLOG" 2>&1; then
          python3 "$RUNTIME_SUPPORT" recovery-mark "$td" needs-review recover-failed-or-timeout
          log "回收失败：$td 已标 needs-review，不在每次启动重试；证据保留"
          continue
        fi;;
      ack)
        if [ -s "$td/context-plan.json" ] && [ ! -e "$td/work-settlement.json" ]; then
          python3 "$HERE/work-unit.py" recover-stop "$td" || { rm -f "$plan"; return 1; }
        fi;;
      *) continue;;
    esac
    # A failed state write leaves the successful turn pending for another CPU retry.
    python3 "$RUNTIME_IDLE" settle "$td" >/dev/null || { rm -f "$plan"; return 1; }
    [ -f "$td/steer-published.list" ] && {
        python3 "$RUNTIME_SUPPORT" delivery delivered "$td/steer-published.list" "$(basename "$td")"
        steer_archive_consumed "$td/steer-published.list"
      }
    [ -f "$td/steer-superseded.list" ] && {
        python3 "$RUNTIME_SUPPORT" delivery superseded "$td/steer-superseded.list" "$(basename "$td")"
        steer_archive_consumed "$td/steer-superseded.list"
      }
    confirm_receipt_batch "$td" || { rm -f "$plan"; return 1; }
    python3 "$RUNTIME_SUPPORT" recovery-mark "$td" settled confirmed || { rm -f "$plan"; return 1; }
  done < "$plan"
  rm -f "$plan"
  [ "$needs_more" -eq 0 ]
}

# ── turn 目录与清单（持久 turn manifest，R1-R3 + 结果闭环）──
campaign_id() { echo "$(hostname 2>/dev/null || echo unknown-host):$(basename "$(cd "$PROJ" && pwd)")"; }
begin_turn() {  # 设置全局 TD/TURN_ID，写 manifest 骨架；导出给 adapter
  echo "${TURN:-0}" > .lemvo-turn-count
  TURN_ID="t$(date -u +%Y%m%dT%H%M%SZ)-$$-$TURN"
  TD="$TURNSD/$TURN_ID"
  mkdir -p "$TD"
  export LEMVO_TURN_DIR="$TD" LEMVO_TURN_ID="$TURN_ID" LEMVO_OWNER_PID=$$
  export LEMVO_ENGINE_TAG="$(engine_now)"
  if [ "$CMD" = start ] && [ -n "${LEMVO_GUARD_ID:-}" ]; then
    LEMVO_GUARD_REMAINING=$(remaining_turns "$TURN")
    export LEMVO_GUARD_REMAINING
  fi
  python3 "$RUNTIME_SUPPORT" turn-manifest-begin "$TD" "$TURN_ID" "$PROJ" "$$" "$LEMVO_ENGINE_TAG" || return 4
}
confirm_turn() {  # 本批成功后：归档 steer、确认回执、合并 job/steer 引用、settled
  # Use the same order as recovery. Commit the wait before the settled marker.
  python3 "$RUNTIME_IDLE" settle "$TD" >/dev/null || return 1
  [ -n "${MSG_FILE:-}" ] && python3 "$RUNTIME_SUPPORT" delivery delivered "$MSG_FILE.slist" "${TURN_ID:-}"
  [ -n "${MSG_FILE:-}" ] && steer_archive_consumed "$MSG_FILE.slist"
  confirm_receipt_batch "$TD" || return 1
  if [ -n "${TD:-}" ] && [ -f "$TD/steer-superseded.list" ]; then
    python3 "$RUNTIME_SUPPORT" delivery superseded "$TD/steer-superseded.list" "${TURN_ID:-}"
    steer_archive_consumed "$TD/steer-superseded.list"
  fi
  python3 "$RUNTIME_SUPPORT" turn-result-confirm "$TD"
}

# ── E1：共用 step —— 组装本批 steer+回执（advance 与主循环同一路径）──
assemble_step_message() {  # 设置 MSG_FILE（可空）与 TD 引用清单
  MSG_FILE=""
  USER_MSG_SOURCE=""
  local SNAP RCPT
  SNAP=$(steer_snapshot) || return 4
  RCPT=$(consume_receipts_snapshot) || return 4
  if [ -n "${TD:-}" ]; then
    : > "$TD/job-batch.list" || return 4
    if [ -n "$RCPT" ]; then
      cp "$RCPT" "$TD/receipt-input.md" || return 4
      cp "$RCPT.list" "$TD/job-batch.list" || return 4
    fi
  fi
  if [ -n "$SNAP" ] && [ -n "$RCPT" ]; then
    MSG_FILE=$(mktemp) || return 4
    cat "$RCPT" "$SNAP" > "$MSG_FILE" || return 4
    cp "$RCPT.list" "$MSG_FILE.rlist" && cp "$SNAP.list" "$MSG_FILE.slist" || return 4
  elif [ -n "$SNAP" ]; then
    MSG_FILE="$SNAP"; cp "$SNAP.list" "$MSG_FILE.slist" && : > "$MSG_FILE.rlist" || return 4
  elif [ -n "$RCPT" ]; then
    MSG_FILE="$RCPT"; cp "$RCPT.list" "$MSG_FILE.rlist" && : > "$MSG_FILE.slist" || return 4
  fi
  if [ -n "$TD" ] && [ -n "$MSG_FILE" ]; then
    cp "$MSG_FILE" "$TD/input.md" || return 4
    if [ -n "$SNAP" ]; then
      cp "$SNAP" "$TD/steer-message.md" || return 4
      USER_MSG_SOURCE="$TD/steer-message.md"
    fi
    [ -s "$MSG_FILE.slist" ] && cp "$MSG_FILE.slist" "$TD/steer-published.list"
    [ -n "$SNAP" ] && [ -s "$SNAP.superseded.list" ] && cp "$SNAP.superseded.list" "$TD/steer-superseded.list"
    python3 "$RUNTIME_SUPPORT" delivery submitted "$MSG_FILE.slist" "${TURN_ID:-}"
  fi
}
# Check only when a model would actually be dispatched, before prepare can run
# optional model helpers. No turn, steer snapshot or receipt acknowledgement on wait.
quota_acquire() {
  local state
  unset LEMVO_QUOTA_PROBE
  QUOTA_TOKEN=""
  export LEMVO_ENGINE_TAG="$(engine_now)"
  [ -d "${LEMVO_QUOTA_DIR:-$HOME/.local/state/lemvo/service-quota}" ] || return 0
  state=$(python3 "$RUNTIME_SUPPORT" service-quota acquire "$$") || { set_status "BLOCKED|quota-state"; exit 4; }
  case "$state" in
    "") return 0;;
    probe:*) QUOTA_TOKEN="${state#probe:}"; export LEMVO_QUOTA_PROBE=1; return 0;;
    *) set_status "WAITING_JOB|service-quota-$state"; return 1;;
  esac
}

dispatch_step() {  # 派发单轮；捕获引擎 stdout 解析结构化 reason；rc 透传
  local logf rc _gp_dir
  if [ -n "${QUOTA_TOKEN:-}" ]; then
    python3 "$RUNTIME_SUPPORT" service-quota bind "$QUOTA_TOKEN" "$TD" >/dev/null || exit 4
  fi
  _gp_dir="${LEMVO_GPU_POOL_STATE:-$HOME/.local/state/lemvo/gpu-pool}"
  if [ "${LEMVO_GPU_POOL_AUTOSYNC:-1}" != "0" ] && [ -f "$_gp_dir/auto-paused.json" ]; then
    python3 "$RUNTIME_SUPPORT" gpu-pool-sync active >/dev/null 2>&1 || true
  fi
  set_status "RUNNING|turn-${TURN:-adv}"
  logf=$(mktemp)
  # Receipts are runtime events; only a delivered steer batch is new user input.
  # Only a controller dispatch owns the next reconciliation. A native CLI or a
  # standalone adapter using the same installed hooks must keep its own waits.
  export LEMVO_MANAGED_ROOT="$PROJ"
  export LEMVO_MESSAGE_KIND=runtime
  export LEMVO_CURRENT_MESSAGE_PATH="${USER_MSG_SOURCE:-}"
  if [ -n "${MSG_FILE:-}" ] && [ -s "$MSG_FILE.slist" ]; then export LEMVO_MESSAGE_KIND=user; fi
  if [ -n "${MSG_FILE:-}" ]; then
    bash "$AUTOLOOP" "$PROJ" "$MSG_FILE" > "$logf" 2>&1
  else
    bash "$AUTOLOOP" "$PROJ" > "$logf" 2>&1
  fi
  rc=$?
  if [ -n "${QUOTA_TOKEN:-}" ]; then
    python3 "$RUNTIME_SUPPORT" service-quota finish "$QUOTA_TOKEN" "$rc" >/dev/null || exit 4
    unset LEMVO_QUOTA_PROBE
  fi
  REASON=$(grep -m1 -oE 'LEMVO_RC_REASON=[A-Za-z_|]+' "$logf" 2>/dev/null | cut -d= -f2)
  sed 's/^/[engine] /' "$logf" >> "$RUNLOG" 2>/dev/null
  cat "$logf"
  rm -f "$logf"
  return $rc
}

# ── purge（BUG-3 救援：毒会话/空转后的干净重启点；不重置预算与产物）──
if [ "$CMD" = "purge" ]; then
  if owner_alive; then
    if [ "${3:-}" != "--stop-runtime" ]; then
      echo "owner active; use purge --stop-runtime for an explicit reset (training is preserved)"; exit 1
    fi
    OPID="$(owner_pid)"; OST="$(pid_start "$OPID")"
    kill "$OPID" || exit 1
    for _ in $(seq 1 100); do
      [ "$(pid_start "$OPID")" != "$OST" ] && break
      sleep .1
    done
    if owner_alive; then echo "Owner did not stop; no archive performed."; exit 1; fi
  fi
  owner_take || { echo "Reset could not acquire owner lock."; exit 1; }
  trap owner_release EXIT
  python3 "$RUNTIME_SUPPORT" new-epoch || exit 4
  TS=$(date -u +%Y%m%dT%H%M%S%NZ)
  ARC="poisoned-archive-$TS"
  # 在飞 adapter/engine：按 engine.json 的 pid+starttime 核验后才杀（防误杀）
  TA=.autoloop-turn-active
  RESET_PIDS=()
  PROTECTED_ALIVE=0
  if [ -f "$TA" ]; then
    APID=$(cut -d'|' -f2 "$TA"); AST=$(cut -d'|' -f3 "$TA")
    if [ -n "$APID" ] && kill -0 "$APID" 2>/dev/null && [ "$(pid_start "$APID" 2>/dev/null)" = "$AST" ]; then
      APROT=$(python3 "$RUNTIME_SUPPORT" attached-jobs "$APID" 2>/dev/null || true)
      if [ -n "$APROT" ]; then
        echo "保留进程 adapter pid=$APID：存在附着活训练作业 ($APROT)，按承诺不中断训练"
        PROTECTED_ALIVE=1
      else
        kill "$APID" 2>/dev/null && echo "已终止在飞 adapter pid=$APID（身份核验通过）"
        RESET_PIDS+=("$APID:$AST")
      fi
    fi
  fi
  for TD in turns/*/; do
    EJ="${TD}engine.json"
    [ -f "$EJ" ] || continue
    EP=$(python3 "$RUNTIME_SUPPORT" engine-json-pids "$EJ" 2>/dev/null || true)
    EPID=$(printf '%s\n' "$EP" | sed -n 1p); EPST=$(printf '%s\n' "$EP" | sed -n 2p)
    if [ -n "$EPID" ] && kill -0 "$EPID" 2>/dev/null && [ "$(pid_start "$EPID" 2>/dev/null)" = "$EPST" ]; then
      EPROT=$(python3 "$RUNTIME_SUPPORT" attached-jobs "$EPID" 2>/dev/null || true)
      if [ -n "$EPROT" ]; then
        echo "保留进程 engine pid=$EPID：存在附着活训练作业 ($EPROT)，按承诺不中断训练"
        PROTECTED_ALIVE=1
      else
        kill "$EPID" 2>/dev/null && echo "已终止孤儿引擎 pid=$EPID（身份核验通过）"
        RESET_PIDS+=("$EPID:$EPST")
      fi
    fi
  done
  # Never signal attached live training jobs or move paths while active writers stay alive.
  if [ "$PROTECTED_ALIVE" -ne 0 ]; then
    echo "Attached live training jobs depend on active CLI writer; preserved training without killing CLI or moving active turns. Retry purge after jobs settle."
    exit 1
  fi
  for _ in $(seq 1 100); do
    WRITERS_ALIVE=0
    for IDENTITY in "${RESET_PIDS[@]}"; do
      pid_live_identity "${IDENTITY%%:*}" "${IDENTITY#*:}" && WRITERS_ALIVE=1
    done
    [ "$WRITERS_ALIVE" -eq 0 ] && break
    sleep .1
  done
  if [ "$WRITERS_ALIVE" -ne 0 ]; then echo "Runtime writer still alive; reset fenced but evidence not moved."; exit 1; fi
  mkdir -p "$ARC"
  for X in turns .lemvo-context.json .lemvo-last-work-result.json .lemvo-idle-state.json .lemvo-service-retry.json .lemvo-strategy-state.json .lemvo-recovery.sqlite3 .lemvo-receipts .lemvo-active-blueprint.json .lemvo-commitment-state.json .lemvo-supervisor-state.json .lemvo-supervisor-decisions.jsonl .lemvo-supervisor-gate.json .lemvo-jobs-progress-history.json .lemvo-ideation-tournaments.jsonl .autoloop-session-id .autoloop-summary.md \
           .autoloop-stall-count .autoloop-poison-count .autoloop-turn-active .autoloop-engine.pid; do
    [ -e "$X" ] && mv "$X" "$ARC/"
  done
  # 账本保留但归档副本（预算连续性不动 research-state.yaml）
  [ -f .autoloop-prep-ledger.jsonl ] && cp .autoloop-prep-ledger.jsonl "$ARC/"
  printf '{"type":"purge","ts":"%s","archive":"%s","note":"session/turns archived; budget & state kept"}\n' \
    "$TS" "$ARC" >> .autoloop-prep-ledger.jsonl 2>/dev/null || true
  echo "$(date -u +%FT%TZ) purge → $ARC（SID/轮证据/计数归档；STATE 与预算未动）" >> campaign_log.txt 2>/dev/null || true
  echo "purge 完成：$ARC；purge 事件在 .autoloop-prep-ledger.jsonl（不自动生成 session-poisoned 事件，准备计数未重置）"
  exit 0
fi

# ── fork-branch（在原章程下新开洁净分支工作区；旧工作区不动以继续接收旧作业回执）──
launch_fork_branch_child() {
  local pdir="$1" fdir="$2" eng="$3" fmode="$4" maxt="$5" wait_first="${6:-0}"
  [ -d "$fdir" ] || return 1
  nohup bash "$SELF" start "$fdir" --engine "$eng" --mode "$fmode" --max-turns "$maxt" >> "$fdir/.lemvo-run.log" 2>&1 &
  local cpid=$!
  python3 "$RUNTIME_SUPPORT" await-branch "$fdir" "$cpid" || return 1
  if [ "$wait_first" = "1" ]; then
    local _w=0
    while [ "$_w" -lt 25 ]; do
      if ls "$fdir"/turns/*/work-unit.json >/dev/null 2>&1; then break; fi
      if grep -q '"active_first_turn_dispatched"' "$fdir/.lemvo-branch-provenance.json" 2>/dev/null; then break; fi
      sleep .2
      _w=$((_w + 1))
    done
  fi
  echo "$cpid"
}

if [ "$CMD" = "fork-branch" ]; then
  WU_SCRIPT="$HERE/work-unit.py"
  [ -f "$WU_SCRIPT" ] || { echo "Missing work-unit.py"; exit 64; }
  shift 2
  TARGET_DIR=""; BRANCH_NAME=""; FB_REASON=""; FB_QUESTION=""
  FB_START=0; FB_ENG=""; FB_MODE=""; FB_MAX=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --target|--name|--reason|--question|--engine|--mode|--max-turns)
        if [ $# -lt 2 ] || [ -z "$2" ] || [[ "$2" = --* ]]; then echo "Missing value for $1"; exit 64; fi;;
    esac
    case "$1" in
      --start) FB_START=1; shift;;
      --target) TARGET_DIR="${2:-}"; shift 2;;
      --name) BRANCH_NAME="${2:-}"; shift 2;;
      --reason) FB_REASON="${2:-}"; shift 2;;
      --question) FB_QUESTION="${2:-}"; shift 2;;
      --engine) FB_ENG="${2:-}"; shift 2;;
      --mode) FB_MODE="${2:-}"; shift 2;;
      --max-turns) FB_MAX="${2:-}"; shift 2;;
      --*) echo "Unknown fork-branch option: $1"; exit 64;;
      *)
        if [ -z "$TARGET_DIR" ]; then TARGET_DIR="$1"
        elif [ -z "$BRANCH_NAME" ]; then BRANCH_NAME="$1"
        fi
        shift;;
    esac
  done
  ARGS=(fork-branch "$PROJ")
  [ -n "$TARGET_DIR" ] && ARGS+=(--target "$TARGET_DIR")
  [ -n "$BRANCH_NAME" ] && ARGS+=(--name "$BRANCH_NAME")
  [ -n "$FB_REASON" ] && ARGS+=(--reason "$FB_REASON")
  [ -n "$FB_QUESTION" ] && ARGS+=(--question "$FB_QUESTION")
  WORK_OUT=$(python3 "$WU_SCRIPT" "${ARGS[@]}") || exit $?
  printf '%s\n' "$WORK_OUT"
  FORK_DIR=$(printf '%s\n' "$WORK_OUT" | sed -n 's/^BRANCH_WORKSPACE=//p' | head -n 1)
  if [ "$FB_START" -eq 1 ] && [ -n "$FORK_DIR" ] && [ -d "$FORK_DIR" ]; then
    [ -n "$FB_ENG" ] || { [ -f "$PROJ/.lemvo-engine" ] && FB_ENG=$(cat "$PROJ/.lemvo-engine" 2>/dev/null) || true; }
    [ -n "$FB_ENG" ] || FB_ENG=codex
    [ -n "$FB_MODE" ] || { [ -f "$PROJ/.lemvo-mode" ] && FB_MODE=$(cat "$PROJ/.lemvo-mode" 2>/dev/null) || true; }
    [ -n "$FB_MODE" ] || FB_MODE=unattended
    [ -n "$FB_MAX" ] || FB_MAX="$MAX_TURNS_DEFAULT"
    CPID=$(launch_fork_branch_child "$PROJ" "$FORK_DIR" "$FB_ENG" "$FB_MODE" "$FB_MAX" 1) || {
      echo "HANDOFF_STATUS=pending_ownership"; exit 1
    }
    echo "CHILD_CONTROLLER_PID=$CPID"
    HSTAT=$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("handoff_status","controller_launched"))' "$FORK_DIR/.lemvo-branch-provenance.json" 2>/dev/null || echo "controller_launched")
    echo "HANDOFF_STATUS=$HSTAT"
  else
    echo "HANDOFF_STATUS=created_awaiting_first_turn"
    [ -n "$FORK_DIR" ] && echo "NEXT_START_CMD=bash $SELF start $FORK_DIR"
  fi
  exit 0
fi

# ── advance（owner 活跃=提交请求；无 owner=锁下与主循环同一步骤）──
if [ "$CMD" = "advance" ]; then
  if [ -f .lemvo-paused ]; then echo "paused; unpause before advance"; exit 0; fi
  MSG="${3:-}"
  if owner_alive; then
    touch "$REQ_ADV"
    [ -n "$MSG" ] && [ -f "$MSG" ] && bash "$SELF" steer "$PROJ" "$MSG"
    say "owner 活跃（pid=$(owner_pid)）——推进请求已提交，未并行启动模型"
    exit 0
  fi
  owner_take || { echo "拿锁失败（初始化中或他人持有）"; exit 1; }
  trap owner_release EXIT
  export LEMVO_RC_MODE=structured
  mkdir -p "$QUEUE" "$RECEIPTS" "$ARCHIVE"
  # 附带P2：指导先入队，再对账——活作业时消息不丢、返回等待
  if [ -n "$MSG" ] && [ -f "$MSG" ]; then enqueue_steer "$MSG" "adv" >/dev/null; MSG=""; fi
  recover_turns || { set_status "WAITING_JOB|recovery-pending"; exit 0; }
  drain_deliveries
  reconcile_gate || { set_status "WAITING_JOB|advance-reconcile"; exit 0; }
  if turn_inflight; then
    set_status "WAITING_JOB|engine-inflight-advance"
    say "上一轮仍在途（turn-active/engine pid 在）——不并行推进"; exit 0
  fi
  TURN=0; TURN_ID=""; TD=""
  export LEMVO_RESOURCE_WAKE=user-advance
  quota_acquire || exit 0
  begin_turn || exit 4
  assemble_step_message || { set_status "BLOCKED|instruction-contract"; exit 4; }
  dispatch_step; rc=$?
  if [ $rc -eq 0 ]; then confirm_turn || { set_status "BLOCKED|idle-contract"; exit 4; }; fi
  if [ $rc -eq 7 ]; then python3 "$RUNTIME_SUPPORT" preflight-close "$TD" WAITING_RESOURCE; python3 "$RUNTIME_SUPPORT" wait-register; fi
  exit $rc
fi
[ "$CMD" = "start" ] || usage
shift 2   # start/resume 语义相同（--resume 兼容旧调用，在剩余参数中忽略）

MAX_TURNS="$MAX_TURNS_DEFAULT"; ENGINE=""; MODE_ARG=""; DELEGATION=""
# r29: 取值参数必须带值——缺值立即 rc64 用法错误，避免解析死循环
need_value() { [ $# -ge 2 ] && [ -n "$2" ] && case "$2" in --*) return 1;; *) return 0;; esac; return 1; }
while [ $# -gt 0 ]; do
  case "$1" in
    --engine) need_value "$@" || { echo "用法错误: --engine 缺少值"; exit 64; }; ENGINE="$2"; shift 2;;
    --max-turns) need_value "$@" || { echo "用法错误: --max-turns 缺少值"; exit 64; }; MAX_TURNS="$2"; shift 2;;
    --mode) need_value "$@" || { echo "用法错误: --mode 缺少值（guided|unattended）"; exit 64; }; MODE_ARG="$2"; shift 2;;
    --delegation) need_value "$@" || exit 64; DELEGATION="$2"; case "$DELEGATION" in auto|inline) ;; *) exit 64;; esac; shift 2;;
    --resume) shift;;
    *) shift;;
  esac
done
if [ "$MAX_TURNS" != unlimited ] && ! [[ "$MAX_TURNS" =~ ^(0|[1-9][0-9]{0,9})$ ]]; then
  echo "Invalid --max-turns (expected N or unlimited)"; exit 64
fi
export LEMVO_RC_MODE=structured

# ── C1：原子拿锁；退出核对身份清理 ──
# r29: 模式与引擎配置在成功拿锁后才应用——被拒的重复 start 不得改动活控制器配置
owner_take || { echo "已有活跃控制器（pid=$(owner_pid)）或锁初始化中——本进程不另开循环"; exit 0; }
trap owner_release EXIT
mkdir -p "$QUEUE" "$ARCHIVE" "$RECEIPTS" "$TURNSD"
[ -n "$DELEGATION" ] && echo "$DELEGATION" > .lemvo-delegation
python3 "$RUNTIME_SUPPORT" doctor "$SELF" "$INVOKED_ENTRY" > .lemvo-takeover-inventory.json
cp .lemvo-takeover-inventory.json .lemvo-runtime-at-start.json
python3 "$RUNTIME_SUPPORT" takeover-summary .lemvo-takeover-inventory.json

[ -n "$ENGINE" ] && echo "$ENGINE" > "$ENGINE_F"
export ENGINE="$(engine_now)"

# ── r28/r29：模式单一来源接线——显式 --mode 优先；否则保留 .lemvo-mode 已有合法值；不覆盖 ──
CUR_MODE="$(cat "$MODE_F" 2>/dev/null || echo "")"
if [ -n "$MODE_ARG" ]; then
  case "$MODE_ARG" in
    guided|unattended) echo "$MODE_ARG" > "$MODE_F"; log "启动模式（--mode 指定）: $MODE_ARG";;
    *) log "忽略无效 --mode '$MODE_ARG'（须 guided|unattended），保留 '$CUR_MODE'";;
  esac
elif [ "$CUR_MODE" = "guided" ] || [ "$CUR_MODE" = "unattended" ]; then
  log "启动模式（保留已有）: $CUR_MODE"
else
  echo unattended > "$MODE_F"
  log "启动模式（默认）: unattended（无既有合法值）"
fi
log "=== 控制器启动：engine=$ENGINE max-turns=$MAX_TURNS mode=$(mode_now) pid=$$ host=$(hostname 2>/dev/null || echo unknown) ==="

# ── C5：启动先对账——未结算轮恢复优先，活作业等待，不重跑实验 ──
recover_turns || true
if [ -f .lemvo-branch-provenance.json ]; then
  python3 "$RUNTIME_SUPPORT" branch-accept "$$" || { set_status "BLOCKED|branch-ack"; exit 4; }
fi

# Never substitute a successful fork() for the child accepting execution ownership.
# Only retry an unclaimed branch. No model, turn count or parent research during retries.
transfer_branch() {
  local workspace="$1" remaining="$2" state cpid
  state=$(python3 "$RUNTIME_SUPPORT" branch-state "$workspace") || state=invalid
  case "$state" in
    accepted|finished) return 0;;
    retry)
      [ "$(mode_now)" = unattended ] && [ "${LEMVO_AUTO_START_FORK:-1}" != 0 ] || return 2
      if [ "$remaining" = 0 ]; then set_status "PAUSED|max-turns"; exit 0; fi
      if cpid=$(launch_fork_branch_child "$PROJ" "$workspace" "$(engine_now)" unattended "$remaining" 0); then
        log "Child accepted branch $workspace (pid=$cpid)"
        return 0
      fi;;
    starting) :;;
    *) set_status "BLOCKED|child-$state"; return 2;;
  esac
  set_status "WAITING_JOB|pending-child-ownership"
  return 1
}

remaining_turns() {
  if [ "$MAX_TURNS" = unlimited ]; then echo unlimited; else echo $((MAX_TURNS - $1)); fi
}

eligible_guidance() {
  local available
  compgen -G "$QUEUE/q-*.md" >/dev/null || return 1
  available=$(python3 "$RUNTIME_CONTRACT" has-guidance) || { set_status "BLOCKED|instruction-contract"; exit 4; }
  [ "$available" = yes ]
}

wait_pause() {
  local duration start now
  duration=$(python3 "$RUNTIME_SUPPORT" resource-wait-poll "$POLL" 2>/dev/null || echo "$POLL")
  log "WAITING_RESOURCE poll_after=${duration}s (no model/turn)"
  start=$SECONDS
  while :; do
    sleep "$POLL"
    [ -f "$REQ_ADV" ] || [ "$(mode_now)" = guided ] || eligible_guidance && break
    [ -f STOP ] || [ -f HOLD ] || [ -f CAMPAIGN-DONE ] || [ -f BLOCKED-USER ] && break
    now=$((SECONDS-start))
    awk -v n="$now" -v d="$duration" 'BEGIN {exit !(n>=d)}' && break
    # Accelerated CPU tests use subsecond polls; normal production uses 15 s slices.
    awk -v d="$duration" 'BEGIN {exit !(d<1)}' && break
  done
}

maybe_reexec_current() {
  [ "${LEMVO_PIN_RELEASE:-0}" != "1" ] || return 0
  case "$SELF_REAL" in
    "$LEMVO_HOME_DIR/releases/"*|"$LEMVO_HOME_REAL/releases/"*|"$HOME/.claude/skills/research-orchestrator/templates/"*|"$HOME/.codex/skills/research-orchestrator/templates/"*|/data2/yyc/codex-home/skills/research-orchestrator/templates/*) ;;
    *) return 0;;
  esac
  turn_inflight && return 0
  [ -f "$LEMVO_HOME_DIR/current/templates/lemvo-run.sh" ] || return 0
  local cur_real rem_turns target_entry
  cur_real="$(readlink -f "$LEMVO_HOME_DIR/current/templates/lemvo-run.sh" 2>/dev/null || python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$LEMVO_HOME_DIR/current/templates/lemvo-run.sh")"
  [ -n "$cur_real" ] && [ "$cur_real" != "$SELF_REAL" ] && [ -f "$(dirname "$cur_real")/runtime-support.py" ] && bash -n "$cur_real" 2>/dev/null || return 0
  target_entry="$CANONICAL_ENTRY"; [ -f "$target_entry" ] || target_entry="$LEMVO_HOME_DIR/current/templates/lemvo-run.sh"
  rem_turns=$(remaining_turns "$TURN")
  log "检测到 ~/.lemvo/current 已升级至 $(basename "$(dirname "$(dirname "$cur_real")")")——在安全轮边界无损热切换至最新版控制器"
  trap - EXIT
  owner_release
  export LEMVO_AUTO_FORWARDED=0
  exec bash "$target_entry" start "$PROJ" --engine "$(engine_now)" --mode "$(mode_now)" --max-turns "$rem_turns" --resume
}

TURN=0; FAILS=0; PROTO_NOSID=0
echo 0 > .lemvo-turn-count
while :; do
  if [ -f .lemvo-paused ]; then
    set_status "PAUSED|manual"; sleep "$POLL"; continue
  fi
  maybe_reexec_current
  unset LEMVO_RESOURCE_WAKE LEMVO_IDLE_DELIVERED_CONDITION
  # 模式与终态
  [ -f CAMPAIGN-DONE ] && { set_status "COMPLETED|campaign-done"; log "项目已完成——退出（不重开终态）"; exit 0; }
  TURN=$((TURN + 1))
  # r29-fix2：max-turns 是运行器暂停（轮预算用完），不是课题完成——
  # 无产物也绝不记 COMPLETED（COMPLETED 只留给引擎报告的 campaign-done）。
  # 续跑：再次 start/advance 即可（轮数重新计数，状态/预算保留）。
  if [ "$MAX_TURNS" != unlimited ] && [ "$TURN" -gt "$MAX_TURNS" ]; then
    set_status "PAUSED|max-turns"; log "max-turns 到达——运行器暂停（课题未声明完成；续跑请再 start/advance）"; exit 0
  fi

  if ! recover_turns; then
    set_status "WAITING_JOB|recovery-pending"; sleep "$POLL"; TURN=$((TURN - 1)); continue
  fi

  if [ -s .lemvo-service-retry.json ] && [ "$(mode_now)" = unattended ]; then
    retry_in=$(python3 "$RUNTIME_SUPPORT" service-retry remaining) || { set_status "BLOCKED|retry-state"; exit 4; }
    if [ "$retry_in" -gt 0 ]; then
      set_status "WAITING_JOB|service-backoff"
      sleep "$(awk -v p="$POLL" -v r="$retry_in" 'BEGIN {print (p < r ? p : r)}')"
      TURN=$((TURN - 1)); continue
    fi
  fi

  # C5：每轮先对账（活作业与未消费回执优先，不先调模型）
  drain_deliveries
  if [ -f .lemvo-wait.json ] && [ -s .lemvo-idle-state.json ] && [ "$(<"$MODE_F")" = unattended ]; then
    ST=$(python3 "$RUNTIME_IDLE" reconcile-wait) || { set_status "BLOCKED|wait-state-error"; exit 4; }
  else
    ST=$(jobs_reconcile_once) || ST=CORRUPT
  fi
  case "$ST" in
    WAIT_EDGE\ *)
      if eligible_guidance || [ -f "$REQ_ADV" ]; then
        export LEMVO_RESOURCE_WAKE=guidance-while-jobs-running
      else
        read -r _ LEMVO_RESOURCE_WAKE LEMVO_IDLE_DELIVERED_CONDITION <<< "$ST"
        export LEMVO_RESOURCE_WAKE LEMVO_IDLE_DELIVERED_CONDITION
      fi;;
    EVENTS)
      export LEMVO_RESOURCE_WAKE="$(python3 "$RUNTIME_SUPPORT" receipts-wake-kind "$RECEIPTS" 2>/dev/null || echo job-terminal)"
      log "A job runtime event ($LEMVO_RESOURCE_WAKE) is ready; preserve live sibling registrations and deliver once";;
    PENDING*)
      # C2：等待作业期间同样读取模式请求（切 guided 则转等人态）
      if [ "$(mode_now)" = "guided" ]; then set_status "WAITING_USER|jobs-running"; else set_status "WAITING_JOB|${ST#PENDING }"; fi
      if eligible_guidance || [ -f "$REQ_ADV" ]; then
        export LEMVO_RESOURCE_WAKE=guidance-while-jobs-running
      else
        sleep "$POLL"; TURN=$((TURN - 1)); continue
      fi;;
    TIMEOUT)
      write_receipts timeout; log "作业超时——回执保留身份，唤醒引擎处理（未删登记）"
      mv "$JOBS" "$JOBS.pending-receipt-$(date +%s)" 2>/dev/null;;
    ENDED)
      write_receipts ended; log "有作业非成功结束——回执唤醒引擎分析失败（不自动重跑实验）"
      mv "$JOBS" "$JOBS.pending-receipt-$(date +%s)" 2>/dev/null;;
    CORRUPT)
      mv "$JOBS" "$JOBS.corrupt-$(date +%s)" 2>/dev/null
      log "作业登记损坏/形状错——隔离后唤醒引擎重建（不记 DONE）"
      CORRUPT_NOTE=$(mktemp)
      echo "作业登记 .lemvo-jobs.json 损坏/形状错已隔离——请重建作业清单并核对在跑训练（勿重跑同 run_id）" > "$CORRUPT_NOTE"
      enqueue_steer "$CORRUPT_NOTE" "sys-corrupt" >/dev/null; rm -f "$CORRUPT_NOTE";;
    DONE)
      if [ -f "$JOBS" ]; then write_receipts done; mv "$JOBS" "$JOBS.pending-receipt-$(date +%s)" 2>/dev/null;
          log "作业全部成功——回执已写，登记保留待引擎消费"; fi;;
    '') : ;;
  esac

  # guided: one explicit advance or newly queued guidance, then wait again.
  if [ "$(mode_now)" = "guided" ]; then
    ELIGIBLE=$(python3 "$RUNTIME_CONTRACT" has-guidance) || { set_status "BLOCKED|instruction-contract"; exit 4; }
    if [ -f "$REQ_ADV" ] || [ "$ELIGIBLE" = yes ]; then
      rm -f "$REQ_ADV"; set_status "RUNNING|advance-or-guidance"
      export LEMVO_RESOURCE_WAKE=user-advance
    else
      set_status "WAITING_USER|guided-idle"; sleep "$POLL"; TURN=$((TURN - 1)); continue
    fi
  fi

  # v3：整轮在途互斥（模型结束≠结算结束；异常重启防重复调用）
  if turn_inflight; then
    set_status "WAITING_JOB|engine-inflight-$(cat .autoloop-turn-active 2>/dev/null | cut -d'|' -f1)"
    sleep "$POLL"; TURN=$((TURN - 1)); continue
  fi

  # One wait contract. Human replies get one interpretation turn; STOP/PAUSED
  # never disappear merely because a new message or advance request arrived.
  if [ -f "$REQ_ADV" ]; then rm -f "$REQ_ADV"; export LEMVO_RESOURCE_WAKE=user-advance; fi
  GATE_FILE=$(mktemp)
  python3 "$RUNTIME_CONTRACT" state-shell > "$GATE_FILE" || { rm -f "$GATE_FILE"; set_status "BLOCKED|wait-contract"; exit 4; }
  . "$GATE_FILE"; rm -f "$GATE_FILE"
  if [ "$GATE_KIND" = done ]; then set_status "COMPLETED|campaign-done"; exit 0; fi
  if [ "$GATE_KIND" = hard ]; then
    set_status "PAUSED|${GATE_REASON}"; sleep "$POLL"; TURN=$((TURN - 1)); continue
  fi
  if [ "$GATE_KIND" = human ]; then
    ELIGIBLE=$(python3 "$RUNTIME_CONTRACT" has-guidance) || { set_status "BLOCKED|instruction-contract"; exit 4; }
    if [ "$ELIGIBLE" != yes ] && [ "${LEMVO_RESOURCE_WAKE:-}" != user-advance ]; then
      # Only a new, settled stop proposal can leave a ticket. Re-enter normal gates
      # after a handoff. No polling of the model on an ordinary human wait.
      if [ -s .lemvo-wait-review.pending.json ] && [ "$(mode_now)" = unattended ] &&
         [ "$(python3 "$HERE/work-unit.py" review-pending-wait)" = resumed ]; then
        log "Supervisor reviewed deferred stop; checking normal dispatch conditions"
        TURN=$((TURN - 1)); continue
      fi
      set_status "WAITING_USER|${WAIT_QUESTION_ID}"; sleep "$POLL"; TURN=$((TURN - 1)); continue
    fi
  fi

  # Persistent branch handoff guard: once dispatch ownership moved to a launched clean-branch child,
  # the parent harvests remaining parent job receipts only and stops launching competing work turns.
  if [ -f .lemvo-branch-handoff.json ] && [ -z "${LEMVO_RESOURCE_WAKE:-}" ]; then
    _HANDED_WS=$(python3 - .lemvo-branch-handoff.json "$RECEIPTS" <<'PY' 2>/dev/null || true
import glob, json, os, sys
try:
    d = json.load(open(sys.argv[1], encoding='utf-8'))
except Exception:
    d = {}
rcpt_dir = sys.argv[2] if len(sys.argv) > 2 else '.lemvo-receipts'
has_unconsumed = False
if os.path.isdir(rcpt_dir):
    for rp in glob.glob(os.path.join(rcpt_dir, '*.json')):
        try:
            rdoc = json.load(open(rp, encoding='utf-8'))
            if isinstance(rdoc, dict) and not rdoc.get('consumed'):
                has_unconsumed = True
                break
        except Exception:
            pass
if (
    isinstance(d, dict)
    and d.get('workspace')
    and str(d.get('dispatch_owner') or 'child') == 'child'
    and str(d.get('handoff_status') or '') in ('created_awaiting_first_turn', 'controller_launched', 'owner_accepted', 'active_first_turn_dispatched')
    and not has_unconsumed
):
    print(d['workspace'])
PY
    )
    if [ -n "${_HANDED_WS:-}" ]; then
      _PARENT_GUIDANCE=$(python3 "$RUNTIME_CONTRACT" has-guidance 2>/dev/null || echo no)
      if [ "$_PARENT_GUIDANCE" != yes ] && [ "${LEMVO_AUTO_START_FORK:-1}" != 0 ]; then
        transfer_branch "$_HANDED_WS" "$(remaining_turns $((TURN - 1)))"
        case "$?" in
          1) sleep "${LEMVO_BRANCH_RETRY_SEC:-$POLL}"; TURN=$((TURN - 1)); continue;;
          2) exit 4;;
        esac
        set_status "HANDED_OFF|${_HANDED_WS}"
        log "后续派发已移交新分支 (${_HANDED_WS})，原分支无待收作业/回执——父控制器安全退出"
        exit 0
      fi
    fi
  fi

  # The worker has exited. Ordinary CPU code owns its wait until a real event.
  # Do this BEFORE the legacy timed resource reassessment so a 900-second
  # timer cannot reopen an unchanged, explicitly idle work unit.
  IDLE_FILE=$(mktemp)
  if [ -n "${LEMVO_RESOURCE_WAKE:-}" ]; then
    python3 "$RUNTIME_IDLE" check-shell --wake "$LEMVO_RESOURCE_WAKE" > "$IDLE_FILE"
  else
    python3 "$RUNTIME_IDLE" check-shell --auto-wake > "$IDLE_FILE"
  fi
  IDLE_RC=$?
  if [ "$IDLE_RC" -eq 3 ]; then rm -f "$IDLE_FILE"; set_status "BLOCKED|instruction-contract"; exit 4; fi
  if [ "$IDLE_RC" -ne 0 ]; then rm -f "$IDLE_FILE"; set_status "BLOCKED|idle-contract"; exit 4; fi
  . "$IDLE_FILE"; rm -f "$IDLE_FILE"
  if [ "$IDLE_ACTION" = wait ]; then
    set_status "WAITING_JOB|event-idle-no-model"
    sleep "$POLL"; TURN=$((TURN - 1)); continue
  fi
  if [ -z "${LEMVO_RESOURCE_WAKE:-}" ] && [ "$IDLE_REASON" != not-armed ]; then
    export LEMVO_RESOURCE_WAKE="$IDLE_REASON"
    export LEMVO_IDLE_DELIVERED_CONDITION="$IDLE_CONDITION"
  fi

  # Resource waiting is a polling state, not a permanent pre-dispatch veto.
  # No turn manifests or model calls are created for ordinary waiting ticks.
  if [ -z "${LEMVO_RESOURCE_WAKE:-}" ]; then
    WAKE=$(python3 "$RUNTIME_SUPPORT" wait-check WAITING_RESOURCE) || { set_status "BLOCKED|wait-state-error"; exit 4; }
    if [ "$WAKE" = "wait" ]; then
      set_status "WAITING_JOB|waiting-resource"
      wait_pause; TURN=$((TURN - 1)); continue
    fi
    [ "$WAKE" != "ready" ] && export LEMVO_RESOURCE_WAKE="$WAKE"
  fi

  if [ -f .lemvo-paused ]; then TURN=$((TURN - 1)); continue; fi
  if ! quota_acquire; then
    if [ "${LEMVO_RESOURCE_WAKE:-}" = "user-advance" ]; then touch "$REQ_ADV"; fi
    sleep "$POLL"; TURN=$((TURN - 1)); continue
  fi
  begin_turn || exit 4
  assemble_step_message || { set_status "BLOCKED|instruction-contract"; exit 4; }
  dispatch_step; rc=$?

  if [ "$rc" -ne 8 ] && [ -f .lemvo-service-retry.json ]; then
    python3 "$RUNTIME_SUPPORT" service-retry clear || exit 4
  fi
  case $rc in
    0) FAILS=0
       if [ "$REASON" = "PROTOCOL_NO_SID" ]; then
         PROTO_NOSID=$((PROTO_NOSID + 1))
         log "冷启动未取得有效会话身份（$PROTO_NOSID/3）——已记协议警告"
         [ "$PROTO_NOSID" -ge 3 ] && { set_status "BLOCKED|protocol-no-sid"; log "连续 $PROTO_NOSID 轮无会话身份——退出待人查"; exit 9; }
       else
         PROTO_NOSID=0
       fi
       confirm_turn || { set_status "BLOCKED|idle-contract"; exit 4; };;
    2) if [ "$REASON" = STALL_NO_ARTIFACT ]; then
         set_status "STALLED|no-progress"; log "执行无进展——等待具体下一动作（不是科研否定）"
       else set_status "BLOCKED|budget-decision"; log "预算决策点——控制器停止等人"; fi
       exit 2;;
    6) case "$REASON" in
         *CAMPAIGN_DONE*) set_status "COMPLETED|campaign-done"; log "引擎报告项目完成"; exit 0;;
         *) python3 "$RUNTIME_SUPPORT" preflight-close "$TD" "${REASON:-HOLD}"
            set_status "WAITING_USER|blocked-state(${REASON:-HOLD})"; sleep "$POLL"; TURN=$((TURN - 1)); continue;;
       esac;;
    7) python3 "$RUNTIME_SUPPORT" preflight-close "$TD" WAITING_RESOURCE
       python3 "$RUNTIME_SUPPORT" wait-register
       set_status "WAITING_JOB|waiting-resource"; sleep "$POLL"; TURN=$((TURN - 1)); continue;;
    8) FAILS=$((FAILS + 1))
       service_kind=$(cat "$TD/service-kind" 2>/dev/null || echo unknown)
       if [ "$service_kind" = quota ]; then
         python3 "$RUNTIME_SUPPORT" service-retry clear || exit 4
         quota_state=$(python3 "$RUNTIME_SUPPORT" service-quota check) || exit 4
         [ -n "$quota_state" ] || { set_status "BLOCKED|quota-state"; exit 8; }
         set_status "WAITING_JOB|service-quota-$quota_state"
         FAILS=0; TURN=$((TURN - 1)); continue
       fi
       if [ "$service_kind" != temporary ]; then
         python3 "$RUNTIME_SUPPORT" service-retry clear
         set_status "BLOCKED|service-$service_kind"; exit 8
       fi
       wait_sec=$(python3 "$RUNTIME_SUPPORT" service-retry record "$TD") || { set_status "BLOCKED|retry-state"; exit 4; }
       if [ "$TRANSIENT_MAX" -gt 0 ]; then
         retry_count=$(python3 "$RUNTIME_SUPPORT" service-retry count) || exit 4
         if [ "$retry_count" -ge "$TRANSIENT_MAX" ]; then
           python3 "$RUNTIME_SUPPORT" service-retry clear
           set_status "BLOCKED|service-$service_kind"; exit 8
         fi
       fi
       FAILS=0
       log "Transient service error. Keep session, receipts and guidance. Retry after ${wait_sec}s."
       set_status "WAITING_JOB|service-backoff"; TURN=$((TURN - 1)); continue;;
    9) FAILS=$((FAILS + 1))
       [ "$FAILS" -ge "$ENGINE_FAIL_MAX" ] && { set_status "BLOCKED|protocol-errors"; log "协议/结构化错误连续 $FAILS——退出待人"; exit $rc; }
       log "协议/结构化错误（rc=9）——退避重试"; sleep 60; TURN=$((TURN - 1)); continue;;
    3|4|5) set_status "BLOCKED|rc$rc"; log "单轮失败 rc=$rc——退出待查"; exit $rc;;
    *) if [ "$REASON" = "RESUME_RECOVERED" ]; then
         log "冷启动恢复完成（会话不存在，SID 已清）——下一轮冷启动重试，不计连续失败"
         TURN=$((TURN - 1)); continue
       fi
       FAILS=$((FAILS + 1))
       [ "$FAILS" -ge "$ENGINE_FAIL_MAX" ] && { set_status "BLOCKED|engine-fails"; log "引擎连续失败 $FAILS——退出"; exit $rc; }
       log "引擎轮失败 rc=$rc（$FAILS/$ENGINE_FAIL_MAX）——退避重试"; sleep 60; TURN=$((TURN - 1)); continue;;
  esac
  if [ "$rc" -eq 0 ] && [ -f .lemvo-branch-handoff.json ] && [ "$(mode_now)" = "unattended" ] && [ "${LEMVO_AUTO_START_FORK:-1}" != "0" ]; then
    _FORK_WS=$(python3 - .lemvo-branch-handoff.json <<'PY' 2>/dev/null || true
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding='utf-8'))
except Exception:
    d = {}
if isinstance(d, dict) and d.get('handoff_status') == 'created_awaiting_first_turn' and d.get('workspace'):
    print(d['workspace'])
PY
    )
    if [ -n "${_FORK_WS:-}" ] && [ -d "$_FORK_WS" ]; then
      transfer_branch "$_FORK_WS" "$(remaining_turns "$TURN")"
      case "$?" in
        1) sleep "${LEMVO_BRANCH_RETRY_SEC:-$POLL}"; continue;;
        2) exit 4;;
      esac
      _PJST=$(jobs_reconcile_once 2>/dev/null || echo NONE)
      if [ "$_PJST" != EVENTS ] && { [ ! -f "$JOBS" ] || [ "$_PJST" = "NONE" ]; }; then
        set_status "HANDED_OFF|${_FORK_WS}"
        log "新分支已接手派发且原分支无在途作业——父控制器完成移交并退出"
        exit 0
      fi
    fi
  fi
  # 登记文件保留为历史（pending-receipt-* 不删——C4：回执与恢复凭据）
  sleep "$TURN_GAP_SEC"
done
