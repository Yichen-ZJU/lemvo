"""Isolated CPU tests: no model calls, no GPU, no production state."""
import concurrent.futures
import importlib.util
import json
import os
from pathlib import Path
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from urllib.parse import quote

HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("demo_under_test", HERE / "server.py")
demo_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo_module)

FAKE = """#!{python}
import json, os, pathlib, sys, time
if '--help' in sys.argv:
    print('exec --approve-for-me --json -C -o')
    raise SystemExit(0)
p = pathlib.Path(sys.argv[sys.argv.index('-C')+1])
mode = sys.argv[sys.argv.index('--fake-mode')+1]
with (p.parent/'calls.txt').open('a') as f:f.write(p.name+'\\n')
print(json.dumps({{'type':'item.started','item':{{'type':'command_execution','command':'CPU fake experiment'}}}}),flush=True)
if mode == 'slow':
    time.sleep(2.5)
if mode == 'fail':
    print('simulated CLI failure',file=sys.stderr)
    raise SystemExit(9)
if mode == 'partial':
    (p/'results.json').write_text('{{"accuracy":')
    (p/'findings.md').write_text('Incomplete')
    raise SystemExit(0)
(p/'research-events.jsonl').write_text(json.dumps({{'stage':'inner','message':'Real CPU fixture result','at':time.time()}})+'\\n')
(p/'results.json').write_text(json.dumps({{'test':{{'accuracy':0.8}}}}))
(p/'findings.md').write_text('CPU fixture, no model was called.')
print(json.dumps({{'type':'turn.completed'}}),flush=True)
"""

def available_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class DemonstrationHTTPTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="lemvo demo test ")
        self.root = Path(self.temp.name)
        self.state = self.root / "private state"
        self.projects = self.root / "research runs"
        self.skill = self.root / "installed skill" / "SKILL.md"
        self.skill.parent.mkdir()
        self.skill.write_text("# Installed orchestrator fixture")
        self.fake = self.root / "fake codex"
        self.fake.write_text(FAKE.format(python=sys.executable))
        self.fake.chmod(0o700)
        self.port = available_port()
        self.base = "http://127.0.0.1:%d" % self.port
        self.process = None
        self.log = (self.root / "server.log").open("ab")
        self.launch_server()

    def launch_server(self, mode="success"):
        command = [sys.executable, str(HERE/"server.py"), "serve",
                   "--state-dir",str(self.state),"--project-root",str(self.projects),
                   "--port",str(self.port),"--python",sys.executable,
                   "--codex",shlex.join([str(self.fake),"--fake-mode",mode]),
                   "--skill-path",str(self.skill)]
        self.process = subprocess.Popen(command, stdout=self.log, stderr=self.log)
        self.wait(lambda: (self.state/"server.json").exists() and self.process.poll() is None)
        self.token=json.loads((self.state/"token.json").read_text())["token"]

    def wait(self, condition, timeout=15):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            try:
                value=condition()
                if value:return value
            except (FileNotFoundError,HTTPError,ConnectionError,OSError,json.JSONDecodeError):
                pass
            time.sleep(.05)
        self.fail("Timed out; server log: "+(self.root/"server.log").read_text(errors="replace")[-3000:])

    def request(self,path="/api/research-demo", data=None, auth=True, origin=None):
        headers={}
        if auth:headers["Authorization"]="Bearer "+self.token
        if origin:headers["Origin"]=origin
        body=None if data is None else json.dumps(data).encode()
        if body:headers["Content-Type"]="application/json"
        request=Request(self.base+path,data=body,headers=headers)
        try:
            with urlopen(request,timeout=30) as response:
                content=response.read()
                return response.status,json.loads(content) if response.headers.get_content_type()=="application/json" else content
        except HTTPError as response:
            return response.code,json.loads(response.read())

    def start(self):
        status,data=self.request(data={"goal":"A CPU fixture research goal"})
        self.assertEqual(status,201,data)
        return data["id"]

    def complete(self):
        return self.wait(lambda: (data if (data:=self.request()[1]).get("state") in {"completed","error"} else None))

    def terminate_server(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            self.process.wait(8)
        self.process=None

    def tearDown(self):
        self.terminate_server()
        # Only wait for this test's bounded, isolated fake workers.
        for p in self.projects.glob("run-*/run-info.json") if self.projects.exists() else []:
            try:
                info=json.loads(p.read_text())
                deadline=time.monotonic()+12
                while demo_module.alive(info,"worker_") and time.monotonic()<deadline:
                    time.sleep(.05)
                for prefix in ("","worker_"):
                    if demo_module.alive(info,prefix):
                        os.kill(info[prefix+"pid"],signal.SIGTERM)
            except (OSError,ValueError,KeyError):
                pass
        self.log.close()
        self.temp.cleanup()

    def test_auth_origin_and_idle_do_not_invoke_cli(self):
        self.assertEqual(self.request(auth=False)[0],401)
        self.assertEqual(self.request("/api/research-demo/history",auth=False)[0],401)
        self.assertEqual(self.request()[1]["state"],"idle")
        self.assertEqual(self.request(data={"goal":"test"},origin="https://evil.example")[0],403)
        self.assertFalse((self.projects/"calls.txt").exists())

    def test_success_and_same_origin(self):
        code,data=self.request(data={"goal":"test"},origin=self.base)
        self.assertEqual(code,201,data)
        final=self.complete()
        self.assertEqual(final["state"],"completed",final)
        self.assertEqual(final["results"]["test"]["accuracy"],.8)
        self.assertEqual(len((self.projects/"calls.txt").read_text().splitlines()),1)
        self.assertIn("results.json",final["files"])

    def test_concurrent_start_only_calls_fake_once(self):
        self.terminate_server()
        self.launch_server("slow")
        def start(_):return self.request(data={"goal":"test"})[0]
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            codes=list(pool.map(start,range(2)))
        # Slow worker ensures both submissions overlap one active run.
        self.assertEqual(sorted(codes),[201,409])
        self.assertEqual(self.complete()["state"],"completed")
        self.assertEqual(len((self.projects/"calls.txt").read_text().splitlines()),1)

    def test_partial_result_is_error(self):
        self.terminate_server()
        self.launch_server("partial")
        self.start()
        final=self.complete()
        self.assertEqual(final["state"],"error")
        self.assertIsNone(final["results"])

    def test_nonzero_cli_is_error(self):
        self.terminate_server()
        self.launch_server("fail")
        self.start()
        final=self.complete()
        self.assertEqual(final["state"],"error")
        finish=json.loads((Path(final["project"])/"demo-finish.json").read_text())
        self.assertEqual(finish["exit_code"],9)

    def test_symlink_and_parent_traversal_do_not_leak(self):
        self.start()
        final=self.complete()
        project=Path(final["project"])
        secret=self.root/"outside.json"
        secret.write_text('{"secret":"DO_NOT_LEAK"}')
        for name in ("findings.md","results.json","research-events.jsonl","native-events.jsonl"):
            p=project/name
            p.unlink(missing_ok=True)
            p.symlink_to(secret)
        status,data=self.request()
        self.assertEqual(status,200)
        self.assertNotIn("DO_NOT_LEAK",json.dumps(data))
        for name in ("findings.md","results.json","../outside.json",str(secret)):
            self.assertEqual(self.request("/api/research-demo/file?name="+quote(name,safe=""))[0],404,name)
        self.assertEqual(self.request("/api/research-demo?run=../../outside")[0],404)

    def test_unexpected_json_shapes_do_not_crash_status(self):
        self.start()
        final=self.complete()
        project=Path(final["project"])
        with (project/"native-events.jsonl").open("a") as f:
            f.write(json.dumps({"type":"item.completed","item":None})+"\n")
            f.write(json.dumps({"type":"item.started","item":["unknown-schema"]})+"\n")
        status,data=self.request()
        self.assertEqual(status,200)
        self.assertEqual(data["state"],"completed")

    def test_service_stop_preserves_worker_and_restart_does_not_reissue(self):
        self.terminate_server()
        self.launch_server("slow")
        run=self.start()
        self.wait(lambda:(self.projects/"calls.txt").exists())
        self.terminate_server()
        self.wait(lambda:(self.projects/run/"demo-finish.json").exists())
        self.launch_server("slow")
        final=self.request()[1]
        self.assertEqual(final["state"],"completed",final)
        self.assertEqual(len((self.projects/"calls.txt").read_text().splitlines()),1)

    def test_occupied_port_does_not_publish_success(self):
        new_state=self.root/"occupied-state"
        result=subprocess.run([sys.executable,str(HERE/"server.py"),"start",
                               "--state-dir",str(new_state),"--port",str(self.port)],
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=15)
        self.assertNotEqual(result.returncode,0,result.stdout)
        self.assertFalse((new_state/"server.json").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
