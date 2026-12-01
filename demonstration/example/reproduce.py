#!/usr/bin/env python3
"""Download public UCI data and rerun the recorded fixed CPU experiment (no model)."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile
import json

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir",required=True)
    args=parser.parse_args()
    out=Path(args.output_dir).expanduser().resolve()
    if out.exists() and any(out.iterdir()):
        parser.error("--output-dir must be a new or empty directory")
    out.mkdir(parents=True,exist_ok=True)
    data=out/"data";data.mkdir()
    url="https://archive.ics.uci.edu/static/public/80/optical+recognition+of+handwritten+digits.zip"
    archive=data/"optdigits.zip"
    with urllib.request.urlopen(url,timeout=90) as response,archive.open("wb") as f:
        shutil.copyfileobj(response,f)
    with zipfile.ZipFile(archive) as z:
        for name in ("optdigits.tra","optdigits.tes"):
            matches=[member for member in z.namelist() if Path(member).name==name]
            if len(matches)!=1:
                raise ValueError("Missing or ambiguous dataset member: "+name)
            (data/name).write_bytes(z.read(matches[0]))
    script=out/"run_experiment.py"
    shutil.copyfile(Path(__file__).with_name("run_experiment.py"),script)
    subprocess.run([sys.executable,str(script)],cwd=out,check=True)
    result=json.loads((out/"results.json").read_text())
    print(json.dumps({"output":str(out),"dataset_bytes":archive.stat().st_size,"test":result["official_test"]},ensure_ascii=False))
    return 0

if __name__=="__main__":
    raise SystemExit(main())
