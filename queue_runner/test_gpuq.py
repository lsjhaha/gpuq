"""Standalone queue tests using an isolated state directory and simulated GPUs."""
import json
import os
from pathlib import Path
import runpy
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest


class Standalone(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.script = self.root / "gpuq"
        shutil.copyfile(Path(__file__).with_name("gpuq"), self.script)
        probe = self.root / "nvidia-smi"
        probe.write_text("#!/bin/sh\necho '0, A100, 90, 6000, 81920'\necho '1, A100, 0, 1, 81920'\n")
        probe.chmod(0o755)
        self.env = dict(os.environ, PATH=str(self.root))

    def cli(self, *args, fail=False):
        proc = subprocess.run([sys.executable, self.script, *args], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, cwd=self.root, env=self.env, timeout=10)
        if fail:
            self.assertNotEqual(proc.returncode, 0)
            self.assertNotIn('Traceback', proc.stderr)
        else:
            self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_preview_and_arguments(self):
        argv = ["python", "train.py", "--name", "two words", "$special"]
        flags = ["add", "--json", "--gpus", "1", "--queue", "test"]
        data = json.loads(self.cli(*flags, "--dry-run", "--", *argv))
        self.assertFalse(data["submitted"])
        self.assertEqual(json.loads(self.cli("list","--json")), [])
        job = json.loads(self.cli(*flags, "--", *argv))["job"]
        self.assertEqual(job["id"],1)
        self.assertEqual(job["cwd"],str(self.root))
        self.assertEqual(shlex.split(job["command"]),argv)
        self.assertEqual(job["gpus"],[1])
        self.assertEqual(json.loads(self.cli("show","1","--json")),job)
        self.assertEqual(json.loads(self.cli("list","--json","--queue","test","--limit","1"))[0]["id"],1)
        self.assertEqual(json.loads(self.cli("list","--json","--status","failed")),[])

    def test_read_only_watch_and_legacy_command(self):
        self.cli("add","--command","echo hi","--gpus","0","--schedule-at","2039-01-01 12:00")
        self.cli("add","--command","echo next","--gpus","0")
        state=self.root/".gpuq/state.json"
        before=state.read_bytes()
        row=json.loads(self.cli("watch","--count","1","--json"))
        self.assertEqual(row["counts"], {"queued":2})
        self.assertEqual(row["next"],2)
        self.assertTrue(row["gpu_blockers"])
        self.assertIn("2039-01-01",self.cli("why","1"))
        self.assertIn("util=90%", self.cli("why","2","--json"))
        self.assertEqual(state.read_bytes(),before)
        self.assertIsNone(row["daemon"])

    def test_bad_input_does_not_submit(self):
        for args in (["add"],["add","--json"],["add","--gpus","8","--","true"],
                     ["add","--command","one","--","two"],["watch","--interval","0"]):
            self.cli(*args,fail=True)
        self.assertEqual(json.loads(self.cli("list","--all","--json")),[])

    def test_command_logging_and_failed_working_directory(self):
        job=json.loads(self.cli("add","--command","echo $(echo once >> counter)","--json"))["job"]
        build=runpy.run_path(str(self.script))["build_wrapper_script"]
        log=self.root/"log"
        status=self.root/"exit"
        script=build(job,self.root,log,status)
        subprocess.run(["bash",script],cwd=self.root,env=dict(self.env, PATH="/usr/bin:/bin"),check=True,timeout=20)
        self.assertEqual((self.root/"counter").read_text(),"once\n")
        job["cwd"]=str(self.root/"gone")
        script=build(job,self.root,log,status)
        result=subprocess.run(["bash",script],cwd=self.root,env=dict(self.env, PATH="/usr/bin:/bin"),capture_output=True,timeout=10)
        self.assertNotEqual(result.returncode,0)
        self.assertNotEqual(status.read_text().strip(),"0")
