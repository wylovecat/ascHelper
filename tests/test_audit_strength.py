#!/usr/bin/env python3
"""功能 5 audit_strength.py 离线单测（不连真实爱思创、不调用 DataMaker 流水线）。"""

from __future__ import annotations

import csv
import io
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import audit_strength as aud  # noqa: E402


class AuditStrengthPureTest(unittest.TestCase):
    def test_norm_code_ignores_comments_headers_and_space(self):
        a = "#include <bits/stdc++.h>\n// hi\nint main(){ return 0; }\n"
        b = "#include<bits/stdc++.h>\nint main(){\n return  0;\n}\n"
        self.assertEqual(aud.norm_code(a), aud.norm_code(b))

    def test_cluster_pick_dedupes_near_duplicates_and_keeps_distinct(self):
        long_dup = "int main(){int n;cin>>n;long long s=0;for(int i=0;i<n;i++){int x;cin>>x;s+=x;}cout<<s;}"
        items = [
            {"subId": 1, "code": long_dup},
            {"subId": 2, "code": long_dup + " // same"},
            {"subId": 3, "code": "int main(){return 1;}"},
        ]
        reps = aud.cluster_pick(items, 8)
        ids = {x["subId"] for x in reps}
        self.assertIn(3, ids)
        self.assertEqual(len([x for x in ids if x in (1, 2)]), 1)

    def test_pick_candidates_caps_per_user_and_rows(self):
        rows = [{"id": i, "userId": 10 if i < 4 else 20, "subTime": f"2026-01-0{i}"}
                for i in range(1, 8)]
        got = aud.pick_candidates(rows, k=5)
        self.assertTrue(len(got) <= 5)
        self.assertTrue(all(sum(1 for x in got if x["userId"] == u) <= 2
                            for u in (10, 20)))

    def test_manifest_rows_skip_official_and_failed(self):
        with tempfile.TemporaryDirectory() as td:
            course = Path(td) / "测试课程"
            course.mkdir()
            with open(course / "_清单.tsv", "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=["code", "title", "category", "status"],
                                   delimiter="\t")
                w.writeheader()
                w.writerows([
                    {"code": "A1", "title": "自制", "category": "自建/课程", "status": "ok"},
                    {"code": "A2", "title": "官方", "category": "官方真题", "status": "ok"},
                    {"code": "A3", "title": "失败", "category": "自建/课程", "status": "FETCH_FAIL"},
                ])
            aud.BACKUP = Path(td)
            aud.COURSE = "测试课程"
            rows = aud.manifest_rows()
            self.assertEqual([r["code"] for r in rows], ["A1"])

    def test_safe_zip_extract_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("../evil.txt", "x")
            buf.seek(0)
            with zipfile.ZipFile(buf) as zf:
                with self.assertRaises(RuntimeError):
                    aud.safe_zip_extract(zf, Path(td))

    def test_help_runs_without_backup_or_dmh(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "audit_strength.py"), "--help"],
            capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("--backup-root", proc.stdout)
        self.assertIn("--course", proc.stdout)
        self.assertIn("triage", proc.stdout)


if __name__ == "__main__":
    unittest.main()
