#!/usr/bin/env python3
"""功能 3 gen_data.py 离线单测（不调用大模型、不触碰真实站点/DataMaker 流水线）。"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import gen_data  # noqa: E402


STATEMENT = """## 题目描述

给定 n 个整数，求和。

## 样例 #1

### 样例输入 #1

```
3
1 2 3
```

### 样例输出 #1

```
6
```

## 样例 #2

### 样例输入 #2

```
1
-5
```

### 样例输出 #2

```
-5
```
"""


class GenDataPureTest(unittest.TestCase):
    def test_parse_samples_from_statement(self):
        pairs = gen_data.parse_samples_from_statement(STATEMENT)
        self.assertEqual(pairs, [("3\n1 2 3\n", "6\n"), ("1\n-5\n", "-5\n")])

    def test_read_samples_dir(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "1.in").write_text("1 2\n", encoding="utf-8")
            (d / "1.out").write_text("3\n", encoding="utf-8")
            (d / "2.in").write_text("4\n", encoding="utf-8")
            (d / "2.out").write_text("4\n", encoding="utf-8")
            pairs = gen_data.read_samples_dir(d)
            self.assertEqual(pairs, [("1 2\n", "3\n"), ("4\n", "4\n")])

    def test_required_agent_files(self):
        self.assertEqual(gen_data.required_agent_files(False),
                         ["std.cpp", "plan.json", "gen.cpp", "validator.cpp"])
        self.assertIn("checker.cpp", gen_data.required_agent_files(True))

    def test_help_runs_without_dmh(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "gen_data.py"), "--help"],
            capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("--statement", proc.stdout)
        self.assertIn("--phase", proc.stdout)
        self.assertNotIn("--model", proc.stdout)


if __name__ == "__main__":
    unittest.main()
