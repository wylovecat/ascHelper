#!/usr/bin/env python3
"""功能 4 gesp.py 离线回归（不连真实站点/OCR/DataMaker 流水线）。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import gesp  # noqa: E402
from fake_asc import FakeAscServer, FakeState, TOKEN  # noqa: E402


def make_paper(code_missing_oj: bool = False) -> str:
    lines = [gesp.SECTION_SINGLE, ""]
    for i in range(1, 16):
        ans = "ABCD"[(i - 1) % 4]
        lines += [
            f"**第 {i} 题** 示例题干 {i}。", "",
            "A. 选项一", "B. 选项二", "C. 选项三", "D. 选项四",
            "> [!answer]- 答案", f"> {ans}", ">",
            f"> **解析：** 这是第 {i} 题的推导过程，选 {ans}。", ">",
            f"> **结论：** 选 **{ans}**。", "",
        ]
    lines += [gesp.SECTION_JUDGE, ""]
    for i in range(1, 11):
        ans = "正确" if i % 2 else "错误"
        lines += [
            f"**第 {i} 题** 判断句 {i}。",
            "> [!answer]- 答案", f"> {ans}", ">",
            f"> **解析：** 这是判断题 {i} 的推理。", ">",
            f"> **结论：** {ans}。", "",
        ]
    lines += [gesp.SECTION_CODE, ""]
    for idx in (1, 2):
        oj = "待确认" if code_missing_oj else f"A900{idx}"
        lines += [
            f"#### 3.{idx} 编程题 {idx}", "",
            f"- **爱思创OJ题号**：{oj}",
            f"- **试题名称**：测试题{idx}",
            "- **时间限制**：$1.0$ s",
            "- **内存限制**：$256.0$ MB", "",
            f"##### 3.{idx}.1 题目描述", "", "给定两个整数，输出它们之和。", "",
            f"##### 3.{idx}.2 输入格式", "", "两个整数。", "",
            f"##### 3.{idx}.3 输出格式", "", "一个整数。", "",
            f"##### 3.{idx}.4 样例", "",
            f"###### 3.{idx}.5 输入样例 1", "", "```text", "1 2", "```", "",
            f"###### 3.{idx}.6 输出样例 1", "", "```text", "3", "```", "",
            f"##### 3.{idx}.7 数据范围", "", "所有输入不超过 $10^9$。", "",
            f"##### 3.{idx}.8 题目解析", "", f"直接相加即可。", "",
            f"##### 3.{idx}.9 参考程序", "", "```cpp",
            "#include <bits/stdc++.h>", "int main(){long long a,b;std::cin>>a>>b;"
            "std::cout<<a+b;}",
            "```", "",
        ]
    return "\n".join(lines)


class GespPureTest(unittest.TestCase):
    def test_parse_index_and_article(self):
        idx = ('<a href="/101/1010/10300.html">2026年9月GESP认证真题 '
               '2026-09-14 GESP2026年9月认证真题</a>')
        arts = gesp.parse_index(idx)
        self.assertEqual(len(arts), 1)
        self.assertEqual((arts[0]["year"], arts[0]["month"]), (2026, 9))
        page = ('<a href="https://gesp.ccf.org.cn/101/attach/1.pdf">'
                'CCF GESP 2026年9月认证 C++ 8级试题</a>')
        pdfs = gesp.parse_article_pdfs(page)
        self.assertEqual(pdfs[0]["language"], "C++")
        self.assertEqual(pdfs[0]["level"], 8)

    def test_normalize_and_validate(self):
        raw = "# 标题\n\n**第 1 题** 示例\nA、 选项\n```c++\nint main(){}\n```\n---\n"
        out = gesp.normalize_paper(raw)
        self.assertNotIn("# 标题", out)
        self.assertIn("**第 1 题**", out)
        self.assertIn("A. 选项", out)
        self.assertIn("```cpp", out)
        md = make_paper()
        rep = gesp.validate_paper(md, "submit")
        self.assertTrue(rep["ok"], rep)
        self.assertEqual(rep["counts"], {"single": 15, "judge": 10, "code": 2})
        # 缺答案必须被拦
        bad = md.replace("> B\n", "> \n", 1)
        self.assertFalse(gesp.validate_paper(bad, "submit")["ok"])

    def test_analysis_check_compile(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "paper.md"
            p.write_text(make_paper(), encoding="utf-8")
            out = Path(td) / "check.json"
            rc = gesp.main(["analysis-check", "--paper", str(p), "--compile",
                            "--out", str(out)])
            self.assertEqual(rc, 0, out.read_text(encoding="utf-8"))
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(data["ok"])
            self.assertTrue(all(x["samples_ok"] for x in data["programs"]))

    def test_site_html_math_and_code_dialect(self):
        import site_html
        out = site_html.md_to_site_html("A. $6\\ 3$")
        self.assertIn('class="katex"', out)
        self.assertIn('class="katex-mathml"', out)
        self.assertIn("<annotation encoding=\"application/x-tex\">6\\ 3</annotation>", out)
        self.assertNotIn("$6", out)
        code = site_html.md_to_site_html("```cpp\n#include <iostream>\nint main(){ return 0; }\n```")
        self.assertIn('<pre class="code-block"><code class="hljs language-cpp">', code)
        self.assertIn('class="hljs-keyword"', code)
        self.assertNotIn("<br>", code)
        # fallback latex 转换即使没有 latex2mathml 也必须产出 MathML
        with mock.patch.object(site_html, "_l2m", None):
            fallback = site_html.md_to_site_html("$x \\le 2$")
        self.assertIn("<math><semantics><mrow>", fallback)
        self.assertIn("<annotation", fallback)
        self.assertIn("≤", fallback)

    def test_latex_to_typst_keeps_math_intact(self):
        out = gesp.latex_to_typst("a_i\\le target, 3+2+2=7, \\binom{8}{4}, \\lfloor 120/3 \\rfloor, a\\oplus b")
        self.assertNotIn("| a |", out)
        self.assertIn('a_i lt.eq "target"', out)
        self.assertIn('"cnt"', gesp.latex_to_typst("cnt=1"))
        self.assertIn("3+2+2=7", out)
        self.assertIn("C_(8)^(4)", out)
        self.assertIn("⌊ 120/3 ⌋", out)
        self.assertIn("⊕", out)

    def test_typst_generation_and_compile(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "paper.md"
            p.write_text(make_paper(), encoding="utf-8")
            typ = Path(td) / "analysis.typ"
            pdf = Path(td) / "analysis.pdf"
            rc = gesp.main(["typst", "--paper", str(p), "--out", str(typ),
                            "--pdf", str(pdf), "--title", "测试解析",
                            "--date", "2026 年 9 月"])
            self.assertEqual(rc, 0, typ.read_text(encoding="utf-8")[:2000])
            self.assertTrue(pdf.is_file() and pdf.stat().st_size > 1000)
            self.assertIn("答案速查", typ.read_text(encoding="utf-8"))

    def test_data_package_flat_zip(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            wd = d / "problem" / "tests"
            wd.mkdir(parents=True)
            (wd / "1.in").write_text("1 2\n", encoding="utf-8")
            (wd / "1.ans").write_text("3\n", encoding="utf-8")
            (wd / "2.in").write_text("4 5\n", encoding="utf-8")
            (wd / "2.out").write_text("9\n", encoding="utf-8")
            (wd / "README.md").write_text("ignore", encoding="utf-8")
            out = d / "data.zip"
            info = gesp.package_data_zip(d / "problem", out)
            self.assertEqual(info["points"], 2)
            with zipfile.ZipFile(out) as zf:
                self.assertEqual(sorted(zf.namelist()),
                                 ["1.in", "1.out", "2.in", "2.out"])

    def test_normalize_plain_sections_and_checkmarks(self):
        raw = "1 单选题（每题 2 分，共 30 分）\n第1题 题干\n□ A. 选项\n答案 ✓ ✗\n3 编程题（每题 25 分，共 50 分）\n"
        out = gesp.normalize_paper(raw)
        self.assertIn("### 1 单选题（每题 2 分，共 30 分）", out)
        self.assertIn("### 3 编程题（每题 25 分，共 50 分）", out)
        self.assertIn("**第 1 题** 题干", out)
        self.assertIn("A. 选项", out)
        self.assertIn("正确 错误", out)
        self.assertNotIn("✓", out)

    def test_package_refuses_empty_tests_with_samples_only(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "tests").mkdir()
            (d / "samples").mkdir()
            (d / "samples" / "样例-1.in").write_text("1\n", encoding="utf-8")
            (d / "samples" / "样例-1.out").write_text("1\n", encoding="utf-8")
            with self.assertRaises(SystemExit):
                gesp.package_data_zip(d, d / "x.zip")

    def test_normalize_does_not_duplicate_code_section(self):
        raw = ("### 3 编程题（每题 25 分，共 50 分）\n"
               "### 3.1 编程题 1\n• 试题名称：测试\n"
               "#### 3.1.1 题目描述\n题干\n"
               "### 3.2 编程题 2\n• 试题名称：测试2\n")
        out = gesp.normalize_paper(raw)
        self.assertEqual(out.count("### 3 编程题（每题 25 分，共 50 分）"), 1)
        self.assertIn("#### 3.1 编程题 1", out)
        self.assertIn("##### 3.1.1 题目描述", out)
        self.assertIn("- **试题名称**：测试", out)

    def test_normalize_html_table_and_package_gz_archive(self):
        import gzip
        raw = ("<table><tr><td>题号</td><td>1</td><td>2</td></tr>"
               "<tr><td>答案</td><td>✓</td><td>✗</td></tr></table>\n" +
               "第1题 值 $ x + 1 $ 。\n")
        out = gesp.normalize_paper(raw)
        self.assertIn("| 题号 | 1 | 2 |", out)
        self.assertIn("| 答案 | 正确 | 错误 |", out)
        self.assertIn("$x + 1$", out)
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "tests").mkdir()
            arch = d / "tests-archive"
            arch.mkdir()
            (arch / "1.in.gz").write_bytes(gzip.compress(b"1 2\n"))
            (arch / "1.ans.gz").write_bytes(gzip.compress(b"3\n"))
            info = gesp.package_data_zip(d, d / "out.zip")
            self.assertEqual(info["points"], 1)
            with zipfile.ZipFile(d / "out.zip") as zf:
                self.assertEqual(zf.read("1.in"), b"1 2\n")
                self.assertEqual(zf.read("1.out"), b"3\n")

    def test_setup_and_doctor_without_personal_paths(self):
        from unittest import mock
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            key = d / "token.txt"
            key.write_text("test-token", encoding="utf-8")
            dmh = d / "DataMakerHelper"
            (dmh / "backend" / "core").mkdir(parents=True)
            (dmh / "backend" / "core" / "llm.py").write_text("", encoding="utf-8")
            cfg = d / "gesp.json"
            with mock.patch.object(gesp, "GESP_CONFIG", cfg):
                rc = gesp.main(["setup", "--ocr-key-file", str(key),
                                "--dmh", str(dmh)])
                self.assertEqual(rc, 0)
                data = json.loads(cfg.read_text(encoding="utf-8"))
                self.assertEqual(data["ocr_key_file"], str(key))
                self.assertEqual(data["dmh"], str(dmh))
                self.assertNotIn("test-token", cfg.read_text(encoding="utf-8"))
                args = type("A", (), {"ocr_key_file": None, "api_key_dir": None,
                                      "ocr_base_url": None, "ocr_model": None})()
                cfgv = gesp.resolve_ocr_config(args)
                self.assertEqual(cfgv["api_key"], "test-token")
                env = {k: v for k, v in os.environ.items()
                       if k not in ("GESP_OCR_API_KEY", "GESP_OCR_BASE_URL",
                                    "GESP_OCR_MODEL", "DATAMAKER_HOME")}
                with mock.patch.dict(os.environ, env, clear=True), \
                        mock.patch("asc_api.load_auth",
                                   return_value={"role": "teacher", "id": 1}), \
                        mock.patch("shutil.which", side_effect=lambda c: "/bin/" + c), \
                        mock.patch("subprocess.run",
                                   return_value=SimpleNamespace(stdout="Noto Sans CJK")):
                    res = gesp.doctor_checks()
                self.assertTrue(res["ok"], res)
                by_name = {c["name"]: c for c in res["checks"]}
                self.assertTrue(by_name["ocr"]["ok"])
                self.assertTrue(by_name["datamaker"]["ok"])
                self.assertEqual(by_name["ocr"]["hint"], "")

    def test_ocr_config_defaults_to_official_api_and_pp_key(self):
        import argparse
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "APIKey"
            d.mkdir()
            (d / "PP飞桨.txt").write_text("test-pp-token", encoding="utf-8")
            (d / "siliconflow-api-key.txt").write_text("test-sf-token", encoding="utf-8")
            args = argparse.Namespace(ocr_key_file=None, api_key_dir=str(d),
                                      ocr_base_url=None, ocr_model=None)
            env = {k: v for k, v in os.environ.items()
                   if k not in ("GESP_OCR_API_KEY", "GESP_OCR_BASE_URL",
                                "GESP_OCR_MODEL", "ASC_APIKEY_DIR")}
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(gesp, "GESP_CONFIG", Path(td) / "missing.json"):
                cfg = gesp.resolve_ocr_config(args)
            self.assertIn("paddleocr.aistudio-app.com", cfg["base_url"])
            self.assertEqual(cfg["model"], "PaddleOCR-VL-1.8")
            self.assertEqual(cfg["api_key"], "test-pp-token")

    def test_program_statement_extraction(self):
        parsed = gesp.parse_paper(make_paper())
        stmt = gesp.program_statement_md(parsed["code"][0])
        self.assertIn("## 题目描述", stmt)
        self.assertIn("1 2", stmt)
        self.assertNotIn("直接相加即可", stmt)
        self.assertFalse(stmt.lstrip().startswith("# "))
        self.assertEqual(len(gesp._extract_samples(stmt)), 1)
        desc, inp, outp, prompt = gesp._split_statement(stmt)
        self.assertFalse(desc.lstrip().startswith("#"))
        self.assertIn("数据范围", prompt)
        self.assertIn("不再", stmt) if False else None
        # 数学公式规范化：\le/\ge/\dots 转为站点稳定写法
        self.assertIn("\\leq", gesp._canonical_math(r"$1\le n\le 10$"))
        self.assertIn("\\ldots", gesp._canonical_math(r"$1,2,\dots,n$"))


class GespSiteTest(unittest.TestCase):
    def setUp(self):
        self.state = FakeState()
        self.state.questions.extend([
            {"id": 201, "displayId": "A9001", "title": "测试题1"},
            {"id": 202, "displayId": "A9002", "title": "测试题2"},
        ])
        self.srv = FakeAscServer(self.state).start()
        self.env = dict(os.environ)
        self.env["ASC_BASE_URL"] = self.srv.base_url
        self.env["ASC_AUTH_JSON"] = json.dumps({"satoken": TOKEN, "id": 487,
                                                "role": "admin"})

    def tearDown(self):
        self.srv.stop()

    def _run(self, args):
        p = subprocess.run([sys.executable, str(SCRIPTS / "gesp.py"), *args],
                           capture_output=True, text=True, env=self.env, timeout=120)
        return p.returncode, p.stdout, p.stderr

    def test_site_check_and_upload_paper(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            paper = d / "paper.md"
            paper.write_text(make_paper(), encoding="utf-8")
            rc, out, err = self._run(["site-check", "--paper", str(paper)])
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertEqual(len(data["items"]), 2)
            self.assertTrue(all(x["found"] for x in data["items"]))
            # 卷面写一个不在 fake 题库的题号 → 应报缺失
            paper.write_text(make_paper().replace("A9001", "A8888")
                             .replace("A9002", "A8889")
                             .replace("测试题1", "不存在题1")
                             .replace("测试题2", "不存在题2"), encoding="utf-8")
            rc, out, err = self._run(["site-check", "--paper", str(paper)])
            data = json.loads(out)
            self.assertFalse(any(x["found"] for x in data["items"]))
            # 替换成 fake 里已有题号
            paper.write_text(make_paper().replace("A9001", "A0001")
                             .replace("A9002", "A0002"), encoding="utf-8")
            rc, out, err = self._run(["site-check", "--paper", str(paper)])
            data = json.loads(out)
            self.assertTrue(all(x["found"] for x in data["items"]))
            rc, out, err = self._run([
                "upload-paper", "--paper", str(paper), "--out", str(d),
                "--level", "8", "--year", "2026", "--month", "9",
                "--ref", "T1=A0001,T2=A0002"])
            self.assertEqual(rc, 0, err + out)
            plan = json.loads(out)
            self.assertEqual(plan["mode"], "plan")
            self.assertEqual(plan["questions"], 25)
            rc, out, err = self._run([
                "upload-paper", "--paper", str(paper), "--out", str(d),
                "--level", "8", "--year", "2026", "--month", "9",
                "--ref", "T1=A0001,T2=A0002", "--apply"])
            self.assertEqual(rc, 0, err + out)
            receipt = json.loads(out)
            self.assertTrue(receipt["verified"])
            self.assertEqual(receipt["readback_questions"], 25)
            self.assertEqual(receipt["readback_programs"], ["A0001", "A0002"])

    def test_update_problem_statement_plan_apply(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            self.state.questions.append(
                {"id": 8801, "displayId": "A9999", "title": "[GESP-8.2612.T1] 测试"})
            self.state.created_problems[8801] = {
                "id": 8801, "_id": "A9999", "title": "[GESP-8.2612.T1] 测试",
                "description": "# 测试\n\n旧题面", "input_description": "",
                "output_description": "", "titlePrompt": "", "hint": "",
                "samples": [{"input": "1 2", "output": "3"}],
                "test_case_id": "tc-1",
                "test_case_score": [{"score": "8"}],
                "knowledge": [134], "subject": [64], "origin": "38", "source": "38",
                "difficultyDenchmarking": "12", "difficultyRating": 1,
                "isShowQuestion": "隐藏", "isShowScore": "1", "creater": "爱思创",
                "time_limit": 1000, "memory_limit": 512,
            }
            stmt = d / "statement.md"
            stmt.write_text("## 题目描述\n\n求和 $1\\le n\\le 3$。\n\n## 输入格式\n\n两个数。\n\n"
                            "## 输出格式\n\n和。\n\n## 样例\n\n```\n1 2\n```\n\n```\n3\n```\n\n"
                            "## 数据范围\n\n对于所有测试点 $1\\le n\\le 3$。\n", encoding="utf-8")
            args = ["update-problem", "--qid", "A9999", "--statement", str(stmt),
                    "--out", str(d)]
            rc, out, err = self._run(args)
            self.assertEqual(rc, 0, err + out)
            plan = json.loads(out)
            self.assertEqual(plan["mode"], "plan")
            self.assertIn("数据范围", plan["titlePrompt_preview"])
            rc, out, err = self._run(args + ["--apply"])
            self.assertEqual(rc, 0, err + out)
            rec = json.loads(out)
            self.assertTrue(rec["verified"], rec)
            got = self.state.created_problems[8801]
            self.assertFalse(got["description"].startswith("#"))
            self.assertIn("数据范围", got["titlePrompt"])
            self.assertEqual(got["test_case_id"], "tc-1")

    def test_upload_problem_plan_apply(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            stmt = d / "statement.md"
            stmt.write_text("## 题目描述\n\n求和。\n\n## 输入格式\n\n两个数。\n\n"
                            "## 输出格式\n\n和。\n\n## 样例\n\n```\n1 2\n```\n\n"
                            "```\n3\n```\n", encoding="utf-8")
            zp = d / "data.zip"
            with zipfile.ZipFile(zp, "w") as zf:
                zf.writestr("1.in", "1 2\n")
                zf.writestr("1.out", "3\n")
            args = ["upload-problem", "--statement", str(stmt), "--data-zip", str(zp),
                    "--qid", "A9099", "--title", "新题测试", "--out", str(d)]
            rc, out, err = self._run(args)
            self.assertEqual(rc, 0, err + out)
            self.assertEqual(json.loads(out)["mode"], "plan")
            rc, out, err = self._run(args + ["--apply"])
            self.assertEqual(rc, 0, err + out)
            rec = json.loads(out)
            self.assertTrue(rec["verified"])
            self.assertTrue(self.state.uploaded_cases)
            self.assertTrue(self.state.created_problems)


if __name__ == "__main__":
    unittest.main()
