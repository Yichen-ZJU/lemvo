#!/usr/bin/env bash
# Install the optional, standalone demonstration without changing Lemvo skills.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: bash demonstration/install.sh [--python /path/to/python] [--prefix DIR] [--no-deps]

Requires Linux (or another POSIX host with bash) and Python 3.10+ with venv.
Default data prefix: ${XDG_DATA_HOME:-$HOME/.local/share}/lemvo-demonstration
Default launcher:    $HOME/.local/bin/lemvo-demonstration
With --prefix DIR:   DIR/bin/lemvo-demonstration

--python PATH  Select Python 3.10+; also accepts one executable name on PATH.
--prefix DIR   Install entirely under DIR, useful for isolated testing.
--no-deps      Skip experiment packages. Server/help/replay still work;
               live numerical experiments need the requirements installed.
-h, --help     Show this help.

Installation never starts a model, server, experiment or GPU job.
Each installation gets its own release and virtual environment. Previous
releases remain available and existing processes are not stopped.
EOF
}

need_value() {
  if [[ $# -lt 2 || -z "$2" || "$2" == --* ]]; then
    printf 'Missing value for %s\n' "$1" >&2
    exit 64
  fi
}

python_choice=""
prefix="${XDG_DATA_HOME:-$HOME/.local/share}/lemvo-demonstration"
custom_prefix=0
no_deps=0
while (( $# )); do
  case "$1" in
    --python) need_value "$@"; python_choice="$2"; shift 2 ;;
    --prefix) need_value "$@"; prefix="$2"; custom_prefix=1; shift 2 ;;
    --no-deps) no_deps=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) printf 'Unknown option: %s\n' "$1" >&2; usage >&2; exit 64 ;;
  esac
done

source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
if [[ ! -f "$source_dir/server.py" || ! -d "$source_dir/static" ]]; then
  printf 'Incomplete package: server.py and static/ must be next to install.sh.\n' >&2
  exit 1
fi

check_python() {
  "$1" -c 'import sys,venv; raise SystemExit(0 if sys.version_info >= (3,10) else 1)' >/dev/null 2>&1
}
selected_python=""
if [[ -n "$python_choice" ]]; then
  candidate="$(command -v -- "$python_choice" 2>/dev/null || true)"
  if [[ -z "$candidate" || ! -x "$candidate" ]] || ! check_python "$candidate"; then
    printf 'Requested Python is unavailable or below 3.10: %s\n' "$python_choice" >&2
    exit 1
  fi
  selected_python="$candidate"
else
  for candidate in python3 python "$HOME/anaconda3/bin/python" "$HOME/miniconda3/bin/python"; do
    resolved="$(command -v -- "$candidate" 2>/dev/null || true)"
    if [[ -n "$resolved" && -x "$resolved" ]] && check_python "$resolved"; then
      selected_python="$resolved"
      break
    fi
  done
  if [[ -z "$selected_python" ]]; then
    printf 'Python 3.10+ with venv was not found. Retry with --python /path/to/python.\n' >&2
    exit 1
  fi
fi

prefix="$("$selected_python" -c 'import os,sys; print(os.path.abspath(os.path.expanduser(sys.argv[1])))' "$prefix")"
if (( custom_prefix )); then
  launcher_dir="$prefix/bin"
else
  launcher_dir="$HOME/.local/bin"
fi
launcher="$launcher_dir/lemvo-demonstration"
"$selected_python" - "$source_dir" "$prefix" "$launcher" <<'PY'
from pathlib import Path
import sys
src,prefix,launcher=map(Path,sys.argv[1:])
try:
    prefix.resolve().relative_to(src.resolve())
except ValueError:
    pass
else:
    raise SystemExit("Choose an install prefix outside demonstration/ to avoid copying into itself.")
if launcher.exists() and "LEMVO_DEMONSTRATION_LAUNCHER" not in launcher.read_text(errors="replace"):
    raise SystemExit("Refusing to replace an unrelated executable: "+str(launcher))
PY

mkdir -p -- "$prefix/releases" "$launcher_dir"
release="$(mktemp -d "$prefix/releases/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")"
trap 'rc=$?; if (( rc )); then printf "Installation did not finish; staging release retained for inspection: %s\n" "$release" >&2; fi' EXIT

"$selected_python" - "$source_dir" "$release/app" <<'PY'
from pathlib import Path
import shutil,sys
source,target=map(Path,sys.argv[1:])
shutil.copytree(source,target,ignore=shutil.ignore_patterns(
    ".git","__pycache__","*.pyc",".pytest_cache",".venv","venv"))
PY
if ! "$selected_python" -m venv "$release/venv"; then
  printf 'venv creation failed. Install venv support for the selected Python, or choose another interpreter.\n' >&2
  exit 1
fi
runtime_python="$release/venv/bin/python"
if (( no_deps )); then
  printf '%s\n' 'Skipping experiment dependencies (--no-deps); live experiments are not ready yet.'
else
  "$runtime_python" -m pip install --disable-pip-version-check -r "$release/app/requirements.txt"
  "$runtime_python" -c 'import numpy,scipy,sklearn,matplotlib; print("Experiment packages import successfully.")'
fi
"$runtime_python" -m pip freeze > "$release/environment.freeze.txt"
"$runtime_python" "$release/app/server.py" --help > /dev/null

"$selected_python" - "$prefix" "$release" "$launcher" "$runtime_python" "$no_deps" <<'PY'
from pathlib import Path
import json,os,shlex,sys,tempfile,time
prefix,release,launcher,python=map(Path,sys.argv[1:5])
deps_installed=sys.argv[5]!="1"
text="""#!/usr/bin/env bash
# LEMVO_DEMONSTRATION_LAUNCHER
# Bound to an immutable release; installing a new release does not move this process.
set -euo pipefail
"""
text+="exec "+shlex.quote(str(python))+" "+shlex.quote(str(release/"app/server.py"))+" --python "+shlex.quote(str(python))+' "$@"\n'
fd,tmp=tempfile.mkstemp(prefix=".lemvo-demonstration-",dir=str(launcher.parent))
with os.fdopen(fd,"w") as f:
    f.write(text)
os.chmod(tmp,0o755)
# Convenience links only. Running launchers use the immutable paths above.
for name,target in (("app",release/"app"),("venv",release/"venv"),("current",release)):
    dst=prefix/name
    if dst.exists() and not dst.is_symlink():
        print("Kept existing non-symlink convenience path:",dst,file=sys.stderr)
        continue
    temp=prefix/("."+name+"-"+str(os.getpid()))
    os.symlink(str(target),str(temp))
    os.replace(str(temp),str(dst))
record={"release":str(release),"launcher":str(launcher),"python":str(python),
        "dependencies_installed":deps_installed,"installed_at":time.time()}
temp=prefix/(".install-"+str(os.getpid())+".json")
temp.write_text(json.dumps(record,indent=2)+"\n")
os.replace(str(temp),str(prefix/"installation.json"))
# Publish the executable last, after all release files and metadata are ready.
os.replace(tmp,str(launcher))
PY

printf '\nInstalled optional Lemvo demonstration.\n'
printf 'Launcher: %s\nRelease:  %s\n' "$launcher" "$release"
printf 'Start:    %q start --port 18771\n' "$launcher"
printf 'Status:   %q status\n' "$launcher"
printf 'Replay:   %q import-example\n' "$launcher"
printf 'URL:      %q url\n' "$launcher"
printf 'Stop web: %q stop\n' "$launcher"
printf 'No server/model/experiment was started by this installer.\n'
if [[ ":$PATH:" != *":$launcher_dir:"* ]]; then
  printf 'Use the full launcher path above, or add this directory to PATH: %s\n' "$launcher_dir"
fi
