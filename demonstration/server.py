#!/usr/bin/env python3
"""Standalone, loopback-only Lemvo research demonstration (Python 3.10+, Linux)."""
from __future__ import annotations
import argparse
import contextlib
import fcntl
import hmac
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
STAGES = {"goal", "literature", "data", "baseline", "inner", "outer", "results"}
RUN_ID = re.compile(r"run-\d{8}-\d{6}-[0-9a-f]{6,8}")
DEFAULT_GOAL = "我要研究模糊图片下的手写数字识别，找相关论文、下载公开数据、迭代方法并展示结果。"

def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix="."+path.name, dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)

def load(path, default=None, limit=2*1024*1024):
    try:
        with Path(path).open("rb") as f:
            data = f.read(limit+1)
        if len(data) > limit:
            return default
        value=json.loads(data)
        return default if isinstance(default,dict) and not isinstance(value,dict) else value
    except (ValueError, OSError):
        return default

def artifact(project, name):
    path=(project/name).resolve()
    path.relative_to(project.resolve())
    if path.exists() and not path.is_file():
        raise ValueError("Not a regular artifact")
    return path

def artifact_json(project, name, default=None):
    try:
        return load(artifact(project,name),default)
    except (ValueError,OSError):
        return default

def artifact_text(project, name, limit=24000):
    try:
        with artifact(project,name).open("r",encoding="utf-8",errors="replace") as f:
            return f.read(limit)
    except (ValueError,OSError):
        return ""

def artifact_records(project, name):
    try:
        yield from records(artifact(project,name))
    except (ValueError,OSError):
        return

def records(path, limit=1024*1024):
    try:
        with Path(path).open("rb") as f:
            f.seek(0, 2)
            offset = max(0, f.tell()-limit)
            f.seek(offset)
            data = f.read(limit)
        if offset:
            data = data.partition(b"\n")[2]
        for line in data.decode("utf-8", errors="replace").splitlines():
            try:
                item = json.loads(line)
                if isinstance(item, dict):
                    yield item
            except ValueError:
                pass
    except OSError:
        return

@contextlib.contextmanager
def lock(path, nonblocking=False):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with p.open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX | (fcntl.LOCK_NB if nonblocking else 0))
        try:
            yield f
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)

def identity(pid):
    try:
        fields = Path("/proc/%d/stat" % int(pid)).read_text().rsplit(")", 1)[1].split()
        return None if fields[0] == "Z" else fields[19]
    except (OSError, ValueError, TypeError, IndexError):
        return None

def alive(info, prefix=""):
    return bool(info.get(prefix+"pid_start")) and identity(info.get(prefix+"pid")) == str(info[prefix+"pid_start"])

def find_skill(value=None):
    candidates = [Path(value).expanduser()] if value else [
        Path(os.environ.get("CODEX_HOME", str(Path.home()/".codex")))/"skills/research-orchestrator/SKILL.md",
        Path.home()/".agents/skills/research-orchestrator/SKILL.md",
        Path.home()/".claude/skills/research-orchestrator/SKILL.md",
    ]
    for p in candidates:
        if p.is_file():
            return p.resolve()
    raise ValueError("Installed research-orchestrator/SKILL.md not found; use --skill-path /absolute/path/SKILL.md")

def build_command(args, project):
    cli = shlex.split(args.codex)
    if not cli or not shutil.which(cli[0]):
        raise ValueError("Codex CLI not found: "+args.codex)
    help_result = subprocess.run(cli+["exec", "--help"], capture_output=True, text=True, timeout=20)
    if help_result.returncode:
        raise ValueError("codex exec --help failed; check --codex and the installed CLI")
    text = help_result.stdout + help_result.stderr
    if "--approve-for-me" in text:
        approval = ["--approve-for-me"]
    elif "--full-auto" in text:
        approval = ["--full-auto"]
    else:
        raise ValueError("This Codex CLI has no supported noninteractive workspace-write mode. Update Codex; no unsafe fallback is used.")
    return cli+["exec", "-C", str(project)]+approval+[
        "-c", "sandbox_workspace_write.network_access=true",
        "-c", 'web_search="live"', "--json", "-o", str(project/"final-message.md"), "-"]

class Demo:
    def __init__(self, args):
        self.args = args
        self.state = Path(args.state_dir).expanduser().resolve()
        config=load(self.state/"config.json",{})
        root=args.project_root or config.get("project_root")
        self.root = Path(root).expanduser().resolve() if root else self.state/"runs"
        self.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        token_path = self.state/"token.json"
        with lock(self.state/"token.lock"):
            value = load(token_path)
            if not isinstance(value, dict) or not isinstance(value.get("token"), str):
                value = {"token":secrets.token_urlsafe(32)}
                atomic(token_path, value)
        self.token = value["token"]

    def project(self, run=None):
        if not run:
            run = load(self.state/"active.json", {}).get("id")
        if not run:
            return None, {}
        if not isinstance(run, str) or not RUN_ID.fullmatch(run):
            raise ValueError("Invalid run id")
        p = (self.root/run).resolve()
        p.relative_to(self.root)
        if not p.is_dir():
            raise ValueError("Run not found")
        info = artifact_json(p,"run-info.json", {})
        return p, info

    def start(self, goal):
        if not isinstance(goal, str) or not goal.strip() or len(goal)>4000:
            raise ValueError("Please enter a research goal of 1–4000 characters.")
        with lock(self.state/"launch.lock"):
            if self.status()["state"] == "running":
                raise ValueError("The current research is still running. Select its history or wait for it to finish.")
            skill = find_skill(self.args.skill_path)
            experiment_python = Path(self.args.python).expanduser().resolve()
            if not experiment_python.is_file():
                raise ValueError("Experiment Python not found: "+str(experiment_python))
            for module in ("numpy", "scipy", "sklearn", "matplotlib"):
                result = subprocess.run([str(experiment_python), "-c", "import "+module], capture_output=True, timeout=30)
                if result.returncode:
                    raise ValueError("Missing experiment dependency: "+module+"; rerun install.sh without --no-deps.")
            run = "run-"+time.strftime("%Y%m%d-%H%M%S")+"-"+secrets.token_hex(4)
            project = self.root/run
            project.mkdir(mode=0o700)
            command = build_command(self.args, project)
            task = (HERE/"TASK.md").read_text(encoding="utf-8")
            task = task.replace("{{GOAL}}",goal.strip()).replace("{{SKILL_PATH}}",str(skill)).replace("{{PYTHON}}",str(experiment_python))
            (project/"TASK.md").write_text(task, encoding="utf-8")
            (project/".lemvo-mode").write_text("unattended\n")
            subprocess.run(["git","init","-q",str(project)], check=True, capture_output=True)
            info = {"id":run, "goal":goal.strip(), "started":time.time(), "state":"launching",
                    "command":command, "python":str(experiment_python)}
            atomic(project/"run-info.json",info)
            atomic(self.state/"active.json", {"id":run})
            with (project/"worker.log").open("ab") as log:
                worker = subprocess.Popen([sys.executable,str(HERE/"server.py"),"worker",
                    "--state-dir",str(self.state),"--project-root",str(self.root),"--run-id",run],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
            return self.status(run)

    def status(self, run=None):
        project, info = self.project(run)
        if project is None:
            return {"state":"idle","elapsed":0,"events":[],"files":[],"results":None,"findings":"","goal":DEFAULT_GOAL}
        finish = artifact_json(project,"demo-finish.json",{})
        native = list(artifact_records(project,"native-events.jsonl"))
        valid_result = artifact_json(project,"results.json")
        findings = artifact_text(project,"findings.md")
        valid = isinstance(valid_result,dict) and bool(valid_result) and bool(findings.strip())
        running = alive(info,"worker_") or alive(info)
        launching = info.get("state") == "launching" and time.time()-info.get("started",0)<30
        if finish:
            state = "completed" if finish.get("completed") and valid else "error"
        elif running or launching:
            state = "running"
        elif info.get("imported"):
            state = "completed" if valid else "error"
        else:
            # A server restart never reissues the CLI call. Read terminal evidence from disk.
            completed = any(e.get("type")=="turn.completed" for e in native) and valid
            state = "completed" if completed else "error"
        events = [{"stage":"goal","message":info.get("goal",""),"at":info.get("started",0)}]
        events += [e for e in artifact_records(project,"research-events.jsonl") if e.get("stage") in STAGES and isinstance(e.get("message"),str)]
        actions = []
        for e in native:
            item = e.get("item",{})
            if not isinstance(item,dict):
                continue
            if e.get("type")=="item.completed" and item.get("type")=="agent_message" and isinstance(item.get("text"),str):
                actions.append(item["text"])
            elif e.get("type")=="item.started" and item.get("type")=="command_execution" and isinstance(item.get("command"),str):
                actions.append(item["command"][:2000])
        files=[]
        for p in sorted(project.rglob("*")):
            if ".git" in p.relative_to(project).parts or p.name in {"run-info.json","demo-finish.json"}:
                continue
            if p.is_file() and p.suffix in {".json",".md",".py",".png",".csv",".txt"}:
                try:
                    p.resolve().relative_to(project)
                except ValueError:
                    continue
                files.append(str(p.relative_to(project)))
                if len(files)>=80:
                    break
        elapsed = finish.get("elapsed")
        if elapsed is None:
            elapsed = round(time.time()-info.get("started",time.time()),1)
        return {"id":project.name,"state":state,"project":str(project),"goal":info.get("goal",""),"elapsed":elapsed,
                "events":events,"files":files,"results":valid_result if isinstance(valid_result,dict) else None,
                "findings":findings,"actions":actions[-4:],
                "error":(finish.get("error") or "The CLI run did not finish. Inspect stderr.log and existing artifacts.") if state=="error" else None}

    def history(self):
        active=self.status()
        runs=[]
        for p in sorted(self.root.glob("run-*"),reverse=True)[:100]:
            try:
                info=artifact_json(p,"run-info.json",{})
                finish=artifact_json(p,"demo-finish.json",{})
                # Finished history needs no /proc scan or native transcript reads.
                if finish and finish.get("completed"):
                    state="completed"; elapsed=finish.get("elapsed",0)
                else:
                    status=self.status(p.name);state=status["state"];elapsed=status["elapsed"]
                runs.append({"id":p.name,"goal":info.get("goal",""),"state":state,"started":info.get("started",0),"elapsed":elapsed})
            except (OSError,ValueError):
                continue
        return {"runs":runs,"active_run":active.get("id"),"active_state":active["state"]}

    def file(self, name, run=None):
        project,_=self.project(run)
        if project is None or not isinstance(name,str):
            raise ValueError("No file")
        p=(project/name).resolve()
        p.relative_to(project)
        if not p.is_file() or p.suffix not in {".md",".json",".py",".png",".csv",".txt"} or p.name in {"run-info.json","demo-finish.json"}:
            raise ValueError("File unavailable")
        if p.stat().st_size > 16*1024*1024:
            raise ValueError("File exceeds display limit")
        return p

    def import_example(self):
        with lock(self.state/"launch.lock"):
            example=HERE/"example"
            if not (example/"results.json").is_file():
                raise ValueError("Bundled example not found")
            run="run-20261130-103828-"+secrets.token_hex(4)
            project=self.root/run
            shutil.copytree(example,project)
            info=load(project/"example-info.json",{})
            info.update(id=run,imported=True,state="completed")
            atomic(project/"run-info.json",info)
            atomic(project/"demo-finish.json",{"completed":True,"exit_code":0,"elapsed":info["elapsed"]})
            # Importing a replay must not replace the active live run.
            if self.status()["state"]!="running":
                atomic(self.state/"active.json",{"id":run})
            atomic(self.state/"config.json",{"project_root":str(self.root)})
            return run

def worker(args):
    demo=Demo(args)
    project,info=demo.project(args.run_id)
    try:
        with lock(demo.state/"research.lock", nonblocking=True):
            info.update(worker_pid=os.getpid(),worker_pid_start=identity(os.getpid()))
            atomic(project/"run-info.json",info)
            env=dict(os.environ,OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1",MKL_NUM_THREADS="1")
            env["PATH"]=str(Path(info["python"]).parent)+os.pathsep+env.get("PATH","")
            with (project/"TASK.md").open("rb") as inp, (project/"native-events.jsonl").open("wb") as out, (project/"stderr.log").open("wb") as err:
                child=subprocess.Popen(info["command"],cwd=project,env=env,stdin=inp,stdout=out,stderr=err,start_new_session=True)
            info.update(pid=child.pid,pid_start=identity(child.pid),state="running")
            atomic(project/"run-info.json",info)
            rc=child.wait()
            result=artifact_json(project,"results.json")
            findings=project/"findings.md"
            complete=rc==0 and isinstance(result,dict) and bool(result) and findings.is_file() and bool(findings.read_text(errors="replace").strip())
            atomic(project/"demo-finish.json",{"exit_code":rc,"completed":complete,"elapsed":round(time.time()-info["started"],2)})
    except Exception as exc:
        atomic(project/"demo-finish.json",{"completed":False,"exit_code":1,"elapsed":round(time.time()-info["started"],2),"error":str(exc)})
        return 1
    return 0

class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True

def handler(demo):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def send(self, status, data, content_type="application/json; charset=utf-8"):
            if not isinstance(data,bytes):
                data=json.dumps(data,ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type",content_type)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data: blob:; frame-ancestors 'none'")
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError,ConnectionResetError):
                pass
        def auth(self):
            value=self.headers.get("Authorization","")
            return hmac.compare_digest(value,"Bearer "+demo.token)
        def do_GET(self):
            parts=urlsplit(self.path); path=parts.path;query=parse_qs(parts.query)
            if path=="/healthz":
                return self.send(200,{"ok":True,"service":"lemvo-demonstration"})
            if path in {"/","/demo","/monitor"}:
                return self.send(200,(HERE/"static/research-demo.html").read_bytes(),"text/html; charset=utf-8")
            if path.startswith("/static/"):
                name=path[len("/static/"):]
                if name not in {"research-demo.html","research-demo.js","research-demo.css"}:
                    return self.send(404,{"error":"Not found"})
                p=HERE/"static"/name
                return self.send(200,p.read_bytes(),mimetypes.guess_type(str(p))[0] or "application/octet-stream")
            if not self.auth():
                return self.send(401,{"error":"Use the complete URL printed by lemvo-demonstration url."})
            try:
                run=query.get("run",[None])[0]
                if path=="/api/research-demo":
                    return self.send(200,demo.status(run))
                if path=="/api/research-demo/history":
                    return self.send(200,demo.history())
                if path=="/api/research-demo/file":
                    p=demo.file(query.get("name",[""])[0],run)
                    return self.send(200,p.read_bytes(),mimetypes.guess_type(str(p))[0] or "application/octet-stream")
            except (ValueError,OSError,TypeError):
                return self.send(404,{"error":"Record or file not found."})
            self.send(404,{"error":"Not found"})
        def do_POST(self):
            origin=self.headers.get("Origin")
            # Browsers must post from the forwarded origin, never a third-party page.
            if origin:
                parsed=urlsplit(origin)
                if parsed.scheme!="http" or parsed.netloc!=self.headers.get("Host"):
                    return self.send(403,{"error":"Origin rejected"})
            if not self.auth():
                return self.send(401,{"error":"Authentication required"})
            if urlsplit(self.path).path!="/api/research-demo":
                return self.send(404,{"error":"Not found"})
            try:
                size=int(self.headers.get("Content-Length","0"))
                if not 0<size<=20000:
                    return self.send(400,{"error":"Invalid request size"})
                data=json.loads(self.rfile.read(size))
                if not isinstance(data,dict):
                    raise ValueError("Expected a JSON object")
                return self.send(201,demo.start(data.get("goal")))
            except (ValueError,OSError,subprocess.SubprocessError) as exc:
                return self.send(409,{"error":str(exc)})
    return Handler

def url(args, demo, info):
    return "http://127.0.0.1:%d/demo#token=%s" % (info.get("port",args.port),demo.token)

def serve(args,demo):
    try:
        with lock(demo.state/"service.lock",nonblocking=True):
            server=Server(("127.0.0.1",args.port),handler(demo))
            atomic(demo.state/"config.json",{"project_root":str(demo.root)})
            atomic(demo.state/"server.json",{"pid":os.getpid(),"pid_start":identity(os.getpid()),"port":server.server_port,"started":time.time(),"project_root":str(demo.root)})
            def stop(signum,frame):
                raise KeyboardInterrupt
            signal.signal(signal.SIGTERM,stop)
            try:
                print(url(args,demo,{"port":server.server_port}),flush=True)
                server.serve_forever(poll_interval=.3)
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
                current=load(demo.state/"server.json",{})
                if current.get("pid")==os.getpid():
                    (demo.state/"server.json").unlink(missing_ok=True)
    except (BlockingIOError,OSError) as exc:
        print("Unable to start demonstration: "+str(exc),file=sys.stderr)
        return 1
    return 0

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=["start","serve","status","url","stop","import-example","worker"])
    parser.add_argument("--state-dir",default=str(Path(os.environ.get("XDG_STATE_HOME",str(Path.home()/".local/state")))/"lemvo-demonstration"))
    parser.add_argument("--project-root",help="Separate root for demo runs; never use a live research project")
    parser.add_argument("--port",type=int,default=18771)
    parser.add_argument("--python",default=sys.executable,help="Experiment Python with scientific dependencies")
    parser.add_argument("--codex",default="codex",help="Codex executable/wrapper, optionally with arguments (shell syntax, no shell execution)")
    parser.add_argument("--skill-path",help="Installed research-orchestrator/SKILL.md")
    parser.add_argument("--run-id",help=argparse.SUPPRESS)
    args=parser.parse_args(argv)
    if not 1<=args.port<=65535:
        parser.error("--port must be 1–65535")
    if args.command=="worker":
        return worker(args)
    demo=Demo(args)
    existing=load(demo.state/"server.json",{})
    running=alive(existing)
    if args.command in {"status","url","stop"}:
        if args.command=="stop":
            if running:
                os.kill(existing["pid"],signal.SIGTERM)
                print("Web server stopping. Research workers, results and training are preserved.")
            else:
                print("Web server is not running. Results are preserved.")
            return 0
        if args.command=="url":
            if not running:
                print("Web server is not running; use start first.",file=sys.stderr)
                return 1
            print(url(args,demo,existing));return 0
        print(json.dumps({"server_running":running,"port":existing.get("port"),"project_root":existing.get("project_root",str(demo.root)),"research":demo.status()["state"]},ensure_ascii=False))
        return 0
    if args.command=="import-example":
        print("Imported recorded real run: "+demo.import_example())
        return 0
    if args.command=="serve":
        return serve(args,demo)
    if running:
        if existing.get("project_root")!=str(demo.root):
            print("Server already uses another --project-root. Stop only the web server before changing it.",file=sys.stderr)
            return 1
        print("Reusing the running demonstration server.\n"+url(args,demo,existing));return 0
    command=[sys.executable,str(HERE/"server.py"),"serve","--state-dir",str(demo.state),"--project-root",str(demo.root),"--port",str(args.port),"--python",args.python,"--codex",args.codex]
    if args.skill_path:
        command+=["--skill-path",args.skill_path]
    with (demo.state/"server.log").open("ab") as log:
        child=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    for _ in range(80):
        current=load(demo.state/"server.json",{})
        if alive(current):
            print("Lemvo demonstration is ready.\n"+url(args,demo,current))
            print("Remote server? Forward this port to your laptop with SSH; see README.zh-CN.md.")
            return 0
        if child.poll() is not None:
            print("Server did not start. See "+str(demo.state/"server.log"),file=sys.stderr);return 1
        time.sleep(.1)
    print("Server startup timed out. See "+str(demo.state/"server.log"),file=sys.stderr)
    return 1

if __name__=="__main__":
    raise SystemExit(main())
