#!/usr/bin/env python3
"""asc-teacher-helper · 功能 3：生成一份有强度的题目测试数据（DataMaker 流水线）。

定位：给定题面与样例，重新生成标程、测试点规划、错解、生成器/校验器/对拍解，
跑主流程、对拍、杀伤率和质量门禁；通过后只把「生成器源码」落盘，不保存完整
`.in/.ans`，需要完整数据时可按源码重放生成。

依赖本地 DataMakerHelper：
  - 默认取环境变量 DATAMAKER_HOME；
  - 或与本仓库同级的 ../DataMakerHelper；
  - 或 --dmh 传入。
需要 DataMaker 的虚拟环境及可用的兼容 OpenAI 网关配置。

用法：
  python scripts/gen_data.py --code A0645 \
      --statement path/statement.md --samples path/samples \
      --out out/A0645 --time-limit 1000
  python scripts/gen_data.py --code A0645 --statement path/statement.md --out out/A0645 \
      --special-judge

输出：
  <out>/generator/gen.cpp
  <out>/generator/std.cpp
  <out>/generator/validator.cpp
  <out>/generator/checker.cc（SPJ 时）
  <out>/generator/brute.cpp
  <out>/generator/plan.json
  <out>/rebuild.json          # 质量门禁、测试点、对拍、杀伤率摘要

本脚本只改本地 DataMaker 工作区与输出目录，不向 OJ/爱思创站点发写请求。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

PRIMARY_MODEL = "auto/deepseek-v4.1-flash"   # DeepSeek V4.1 Flash OCG
FALLBACK_MODELS = ("neartoken/deepseek-flash",)
_MODEL_DOWN_UNTIL: dict[str, float] = {}
_MODEL_LOCK = threading.Lock()
_MODEL_COOLDOWN_S = 180.0

# DataMaker backend 模块，由 init_backend() 延迟加载，便于 --help 和离线单测不依赖它。
compiler = llm = prompts = workspace = None
clean_subtasks = clean_testpoints = collect_wrongsols = None
quality_evaluate = None

STD_SYSTEM = """你是资深算法竞赛选手。请根据题面写出正确的 C++17 完整程序。

要求：
1. 从标准输入读入，向标准输出写出；不要读写任何文件，不要输出任何提示信息或调试信息。
2. 严格按题面的输入/输出格式（分隔符、换行、小数位数、大小写、取模等）；对题面给出的每个样例，程序输出必须与样例输出完全一致（忽略行尾空格）。
3. 数据规模可能很大：按题面约束选择足够高效的做法（n 到 2e5~1e6 时需要 O(n) 或 O(n log n)），并注意 long long 溢出、多组数据、n=1、空串、负数、自环重边等边界。
4. 只用标准库与 bits/stdc++.h，C++17，不要使用任何第三方库。
5. 只输出一个 ```cpp 代码块，不要解释。"""


# ---------------------------------------------------------------- 纯函数 / 样例读取

def resolve_dmh(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = os.environ.get("DATAMAKER_HOME")
    if env:
        return Path(env).expanduser().resolve()
    sibling = Path(__file__).resolve().parents[2] / "DataMakerHelper"
    if sibling.is_dir():
        return sibling
    return Path("/home/wyao/GitHub/DataMakerHelper")


def parse_samples_from_statement(statement: str) -> list[tuple[str, str]]:
    """从题面「样例输入/输出」代码块提取样例对。"""
    lines = statement.splitlines()
    blocks: list[tuple[str, str]] = []
    for i, line in enumerate(lines):
        m = re.search(r"样例(输入|输出)\s*#?\s*\d*", line)
        if not m:
            continue
        kind = m.group(1)
        j = i + 1
        while j < len(lines) and not re.match(r"^\s*(```|~~~)", lines[j]):
            j += 1
        if j >= len(lines):
            continue
        fence = lines[j].strip()[:3]
        k = j + 1
        buf: list[str] = []
        while k < len(lines) and not lines[k].strip().startswith(fence):
            buf.append(lines[k])
            k += 1
        blocks.append((kind, "\n".join(buf).strip("\n") + "\n"))
    pairs: list[tuple[str, str]] = []
    for i in range(len(blocks) - 1):
        if blocks[i][0] == "输入" and blocks[i + 1][0] == "输出":
            pairs.append((blocks[i][1], blocks[i + 1][1]))
    return pairs


def read_samples_dir(path: Path) -> list[tuple[str, str]]:
    """读取 <dir>/1.in|1.out 形式的样例文件，按数字序号排序。"""
    pairs: list[tuple[str, str]] = []
    if not path.is_dir():
        raise ValueError(f"样例目录不存在：{path}")
    ins = sorted([p for p in path.glob("*.in") if p.stem.isdigit()], key=lambda p: int(p.stem))
    for inp in ins:
        out = inp.with_suffix(".out")
        pairs.append((inp.read_text(encoding="utf-8"),
                      out.read_text(encoding="utf-8") if out.exists() else ""))
    return pairs


# ---------------------------------------------------------------- 模型与调用

def load_key() -> str:
    key = os.environ.get("MAGPIE_GATEWAY_KEY") or os.environ.get("DMAKER_LLM_API_KEY")
    if key:
        return key.strip()
    env = Path.home() / ".dsh" / ".env"
    if env.is_file():
        for line in env.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("MAGPIE_GATEWAY_KEY="):
                return line.split("=", 1)[1].strip().strip("\"'")
    raise SystemExit("缺少 MAGPIE_GATEWAY_KEY（或 DMAKER_LLM_API_KEY）")


def cfg(model: str) -> dict:
    return {
        "protocol": os.environ.get("DMAKER_LLM_PROTOCOL", "openai"),
        "baseUrl": os.environ.get("DMAKER_LLM_BASE_URL", "http://127.0.0.1:3425/v1"),
        "apiKey": load_key(),
        "model": model,
    }


def _model_cooling(model: str) -> bool:
    with _MODEL_LOCK:
        return time.time() < _MODEL_DOWN_UNTIL.get(model, 0.0)


def _mark_model_down(model: str) -> None:
    with _MODEL_LOCK:
        _MODEL_DOWN_UNTIL[model] = time.time() + _MODEL_COOLDOWN_S


def _mark_model_up(model: str) -> None:
    with _MODEL_LOCK:
        _MODEL_DOWN_UNTIL.pop(model, None)


def ai_text(c: dict, system: str, user: str, label: str, max_tokens: int = 12000) -> str:
    print(f"  AI {label} …", flush=True)
    t = time.time()
    models = [c["model"]] + [m for m in FALLBACK_MODELS if m != c["model"]]
    last = None
    for attempt in range(6):
        healthy = [m for m in models if not _model_cooling(m)]
        pool = healthy or models
        model = pool[attempt % len(pool)]
        cc = dict(c)
        cc["model"] = model
        try:
            raw = llm.chat(cc, system, user, max_tokens=max_tokens, timeout_s=150)
            _mark_model_up(model)
            print(f"  AI {label} 完成 {round(time.time() - t, 1)}s {len(raw)} 字符（{model}）",
                  flush=True)
            return raw
        except Exception as e:  # noqa: BLE001 — 网关/上游偶发 502、超时，换模型重试
            last = e
            _mark_model_down(model)
            print(f"  AI {label} 第 {attempt + 1} 次失败（{model}）：{str(e)[:140]}", flush=True)
            time.sleep(min(2 * (attempt + 1), 6))
    raise last  # type: ignore[misc]


def init_backend(dmh: Path) -> None:
    global compiler, llm, prompts, workspace
    global clean_subtasks, clean_testpoints, collect_wrongsols, quality_evaluate
    if not (dmh / "backend" / "core" / "llm.py").is_file():
        raise SystemExit(f"找不到 DataMakerHelper：{dmh}（可用 --dmh / DATAMAKER_HOME 指定）")
    if str(dmh) not in sys.path:
        sys.path.insert(0, str(dmh))
    from backend.core import compiler as _compiler
    from backend.core import llm as _llm
    from backend.core import prompts as _prompts
    from backend.core import workspace as _workspace
    from backend.core.planutils import (clean_subtasks as _cs, clean_testpoints as _ct,
                                        collect_wrongsols as _cw)
    from backend.core.quality_gate import evaluate as _qe
    compiler, llm, prompts, workspace = _compiler, _llm, _prompts, _workspace
    clean_subtasks, clean_testpoints, collect_wrongsols = _cs, _ct, _cw
    quality_evaluate = _qe


def _venv_python(dmh: Path) -> str:
    env = os.environ.get("DATAMAKER_PYTHON")
    if env and Path(env).is_file():
        return env
    for rel in (".venv/bin/python", ".venv/Scripts/python.exe"):
        p = dmh / rel
        if p.is_file():
            return str(p)
    return sys.executable


# ---------------------------------------------------------------- 代码生成与校验

def norm(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").splitlines()).strip("\n")


def verify_std(code: str, samples: list[tuple[str, str]], tl_ms: int, dmh: Path) -> str:
    tmp = dmh / "data" / "batch-hydro" / "tmp" / f"asc-gen-std-{os.getpid()}-{time.time_ns()}"
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        src = tmp / "std.cpp"
        src.write_text(code, encoding="utf-8")
        ok, out = compiler.compile_cpp(src, tmp / "std")
        if not ok:
            return "编译失败：" + out[-2000:]
        timeout = max(2.0, tl_ms / 1000.0 * 5 + 2)
        for i, (inp, want) in enumerate(samples, 1):
            try:
                proc = subprocess.run([str(tmp / "std")], input=inp.encode(),
                                      capture_output=True, timeout=timeout, cwd=str(tmp))
            except subprocess.TimeoutExpired:
                return f"样例 {i} 运行超时（>{timeout:.1f}s）"
            if proc.returncode != 0:
                return f"样例 {i} 运行崩溃（返回码 {proc.returncode}）：{proc.stderr.decode(errors='replace')[-800:]}"
            got = norm(proc.stdout.decode(errors="replace"))
            if got != norm(want):
                return (f"样例 {i} 输出不一致。\n输入：\n{inp.strip()[:1500]}\n"
                        f"期望输出：\n{norm(want)[:1500]}\n实际输出：\n{got[:1500]}")
        return ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def gen_std(c: dict, statement: str, samples, tl_ms: int, dmh: Path) -> str:
    sample_text = "\n\n".join(
        f"## 样例 {i}\n输入:\n```\n{a}\n```\n期望输出:\n```\n{b}\n```"
        for i, (a, b) in enumerate(samples, 1))
    user = f"# 题面\n{statement}\n\n# 样例\n{sample_text}\n\n请写出完整 C++17 程序。"
    code = llm.extract_code(ai_text(c, STD_SYSTEM, user, "std", 8000))
    errors = []
    for rnd in range(3):
        err = verify_std(code, samples, tl_ms, dmh)
        if not err:
            print("  std 样例自检通过", flush=True)
            return code
        errors.append(err)
        print(f"  std 第 {rnd + 1} 轮未过：{err.splitlines()[0][:120]}", flush=True)
        fs, fu = prompts.fix_messages("std", code, err, statement, None, None)
        code = llm.extract_code(ai_text(c, fs, fu, f"std-fix{rnd + 1}", 8000))
    raise RuntimeError("标程样例自检失败：" + errors[-1])


def gen_plan(c: dict, statement: str, std: str) -> dict:
    system, user = prompts.plan_messages(statement, "", std)
    last = ""
    for attempt in range(4):
        raw = ai_text(c, system, user, f"plan{attempt + 1}", 16000)
        try:
            plan = llm.extract_json(raw)
        except Exception as e:  # noqa: BLE001
            last = f"JSON 解析失败：{e}"
            print("  " + last, flush=True)
            continue
        tps = plan.get("testPoints")
        if not isinstance(tps, list) or not tps:
            last = "规划缺少 testPoints"
            continue
        plan["testPoints"] = clean_testpoints(tps)
        plan.pop("tags", None)
        subs = plan.get("subtasks")
        if isinstance(subs, list) and subs:
            cleaned = clean_subtasks(subs)
            n_tp = len(plan["testPoints"])
            if cleaned and all(all(1 <= p <= n_tp for p in s2.get("points", [])) for s2 in cleaned):
                plan["subtasks"] = cleaned
            else:
                print("  规划子任务序号越界，移除 subtasks 分组", flush=True)
                plan.pop("subtasks", None)
        else:
            plan.pop("subtasks", None)
        ws = plan.get("wrongSolutions")
        if isinstance(ws, list):
            plan["wrongSolutions"] = [w for w in ws if isinstance(w, dict)][:5]
        return plan
    raise RuntimeError("规划生成失败：" + last)


def fill_wrongs(c: dict, statement: str, std: str, plan: dict) -> None:
    wrongs = [w for w in (plan.get("wrongSolutions") or [])
              if isinstance(w, dict) and str(w.get("name") or "").strip()
              and w.get("enabled") is not False and not str(w.get("code") or "").strip()]
    if not wrongs:
        return
    system, user = prompts.wrongsol_messages(statement, std, wrongs)
    try:
        raw = ai_text(c, system, user, "wrongsols", 16000)
        data = llm.extract_json(raw)
        sols, missing = collect_wrongsols(
            data.get("solutions") if isinstance(data, dict) else [],
            [str(w.get("name")) for w in wrongs], 60000)
        names = {s["name"]: s["code"] for s in sols}
        for w in plan.get("wrongSolutions") or []:
            if w.get("name") in names:
                w["code"] = names[w["name"]]
        print(f"  错解代码生成 {len(sols)}/{len(wrongs)}，缺失 {len(missing)}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"  错解代码生成失败（不阻塞主流程）：{e}", flush=True)


def compile_or_fix(c: dict, kind: str, statement: str, plan: dict, std: str,
                   wd, max_tokens: int = 14000) -> str:
    if kind == "gen":
        system, user = prompts.gen_messages(statement, plan)
    elif kind == "validator":
        system, user = prompts.validator_messages(statement, plan)
    elif kind == "checker":
        system, user = prompts.checker_messages(statement, plan, std)
    else:
        system, user = prompts.brute_messages(statement, std)
        system += ("\n\n补充硬性要求：\n"
                   "- 对拍解必须与标程在所有合法输入上答案一致；只允许更慢，绝不允许近似、贪心或启发式。\n"
                   "- 若数据范围大到指数枚举不可行，请实现正确但较慢的多项式算法（如 O(n^3)）。\n"
                   "- 确实无法写出保证正确的对拍解，只输出一行：// NO_BRUTE\n")
    code = ""
    for attempt in range(3):
        try:
            code = llm.extract_code(ai_text(c, system, user, f"{kind}#{attempt + 1}", max_tokens))
            if code.strip():
                break
        except Exception as e:  # noqa: BLE001
            print(f"  {kind} 提取代码失败（第 {attempt + 1} 次）：{str(e)[:140]}", flush=True)
    if not code.strip():
        raise RuntimeError(f"{kind} 连续未拿到可用代码")
    if kind == "brute" and code.strip().startswith("// NO_BRUTE"):
        return ""
    with_testlib = kind in ("gen", "validator", "checker")
    src = wd.path / f"{kind}.cpp"
    binary = wd.path / "build" / kind
    out = ""
    for rnd in range(4):
        src.write_text(code, encoding="utf-8")
        ok, out = compiler.compile_cpp(src, binary, with_testlib=with_testlib)
        if ok:
            print(f"  {kind} 编译通过", flush=True)
            return code
        print(f"  {kind} 编译失败（第 {rnd + 1} 轮）：{out.splitlines()[0][:160]}", flush=True)
        try:
            fs, fu = prompts.fix_messages(kind, code, out, statement, plan, std)
            code = llm.extract_code(ai_text(c, fs, fu, f"{kind}-fix{rnd + 1}", max_tokens))
        except Exception as e:  # noqa: BLE001
            print(f"  {kind} 修复失败（{str(e)[:100]}），重新生成", flush=True)
            code = llm.extract_code(ai_text(c, system, user, f"{kind}-regen{rnd + 1}", max_tokens))
    raise RuntimeError(f"{kind} 编译失败：" + out[-1200:])


# ---------------------------------------------------------------- 工作区与验证

def archive_legacy(code: str, wd, legacy_dir: Path) -> None:
    dst = legacy_dir / code
    if dst.exists():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("gen.cpp", "std.cpp", "validator.cpp", "checker.cpp", "brute.cpp",
                 "plan.json", "problem.json", "report.json", "killreport.json", "crosscheck.json"):
        p = wd.path / name
        if p.is_file():
            shutil.copy2(p, dst / name)
    print(f"  旧源码已归档：{dst}", flush=True)


def ensure_workspace(code: str, statement: str, tl_ms: int, spj: bool, name: str,
                     legacy_dir: Path):
    if (Path(workspace.__file__).resolve().parents[2] / "data" / "problems" / code
            / "problem.json").is_file():
        wd = workspace.problem_dir(code)
        archive_legacy(code, wd, legacy_dir)
        return wd
    workspace.create_problem(name=name or code, slug=code, statement=statement,
                             editorial=None, std="// pending std\nint main(){return 0;}",
                             time_limit_ms=tl_ms, special_judge=spj)
    return workspace.problem_dir(code)


def copy_samples(samples: list[tuple[str, str]], wd) -> None:
    dst = wd.path / "samples"
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    for i, (inp, outp) in enumerate(samples, 1):
        (dst / f"{i}.in").write_text(inp, encoding="utf-8")
        (dst / f"{i}.out").write_text(outp, encoding="utf-8")


def run_cli(code: str, args: list[str], dmh: Path, timeout: int = 900) -> tuple[int, str]:
    cmd = [_venv_python(dmh), "-m", "backend.cli", *args]
    proc = subprocess.run(cmd, cwd=str(dmh), capture_output=True, text=True, timeout=timeout)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def required_agent_files(spj: bool = False) -> list[str]:
    """当前会话 agent 驱动模式下需要写进 <out>/agent/ 的源码文件。"""
    files = ["std.cpp", "plan.json", "gen.cpp", "validator.cpp"]
    if spj:
        files.append("checker.cpp")
    return files


def validate_and_save(code: str, statement: str, out_dir: Path, wd, dmh: Path,
                      model_label: str, started: float, n_samples: int,
                      *, driver: str = "cli-headless", spj: bool = False) -> dict:
    """对 DataMaker 工作区里已就位的源码跑主流程/对拍/杀伤率/质量门禁并落盘。"""
    def run_suite() -> dict:
        rc, out = run_cli(code, ["run", code], dmh)
        print("  main rc=", rc, out.strip().splitlines()[-1] if out.strip() else "", flush=True)
        if rc != 0:
            raise RuntimeError("主流程失败：" + out[-3000:])
        if (wd.path / "brute.cpp").is_file():
            rc_b, out_b = run_cli(code, ["brute", code], dmh, timeout=600)
            print("  brute rc=", rc_b, out_b.strip().splitlines()[-1] if out_b.strip() else "", flush=True)
        plan_now = json.loads((wd.path / "plan.json").read_text(encoding="utf-8"))
        has_wrong = any(str(w.get("code") or "").strip() for w in plan_now.get("wrongSolutions") or [])
        if has_wrong:
            rc_k, out_k = run_cli(code, ["kill", code], dmh, timeout=600)
            print("  kill rc=", rc_k, out_k.strip().splitlines()[-1] if out_k.strip() else "", flush=True)
        return quality_evaluate(code)

    gate = run_suite()
    if not gate.get("ok"):
        rep_now = json.loads((wd.path / "report.json").read_text(encoding="utf-8")) \
            if (wd.path / "report.json").is_file() else {}
        plan_now = json.loads((wd.path / "plan.json").read_text(encoding="utf-8"))
        if (rep_now.get("summary") or {}).get("invalid", 0) and plan_now.get("subtasks"):
            print("  子任务分组校验未通过，移除分组按全局约束重跑一次", flush=True)
            plan_now.pop("subtasks", None)
            wd.write("plan.json", json.dumps(plan_now, ensure_ascii=False, indent=2))
            gate = run_suite()

    report = json.loads((wd.path / "report.json").read_text(encoding="utf-8")) \
        if (wd.path / "report.json").is_file() else {}
    kill = json.loads((wd.path / "killreport.json").read_text(encoding="utf-8")) \
        if (wd.path / "killreport.json").is_file() else {}
    cross = json.loads((wd.path / "crosscheck.json").read_text(encoding="utf-8")) \
        if (wd.path / "crosscheck.json").is_file() else {}

    gen_dir = out_dir / "generator"
    gen_dir.mkdir(parents=True, exist_ok=True)
    for name_src, name_dst in (("gen.cpp", "gen.cpp"), ("std.cpp", "std.cpp"),
                               ("validator.cpp", "validator.cpp"),
                               ("checker.cpp", "checker.cc"), ("brute.cpp", "brute.cpp"),
                               ("plan.json", "plan.json")):
        p = wd.path / name_src
        if p.is_file():
            shutil.copy2(p, gen_dir / name_dst)
    result = {
        "code": code,
        "driver": driver,
        "rebuilt_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "model": model_label,
        "elapsed_s": round(time.time() - started, 1),
        "quality_gate": gate,
        "report_summary": report.get("summary"),
        "kill_summary": (kill or {}).get("summary"),
        "crosscheck_summary": (cross or {}).get("summary"),
        "samples": n_samples,
        "source_kept": sorted(p.name for p in gen_dir.iterdir() if p.is_file()),
    }
    (out_dir / "rebuild.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    meta_path = out_dir / "meta.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["rebuild"] = {
                "rebuilt_at": result["rebuilt_at"], "model": model_label,
                "quality_ok": bool(gate.get("ok")),
                "report_ok": (report.get("summary") or {}).get("ok"),
                "report_total": (report.get("summary") or {}).get("total"),
                "kill_rate": (kill.get("summary") or {}).get("killRate"),
            }
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    print(f"=== {code} 完成 {result['elapsed_s']}s gate_ok={gate.get('ok')} "
          f"tests={(report.get('summary') or {}).get('ok')}/{(report.get('summary') or {}).get('total')} "
          f"kill={(kill.get('summary') or {}).get('killRate')} ===", flush=True)
    return result


def prepare_agent(code: str, statement: str, samples: list[tuple[str, str]], out_dir: Path,
                  *, dmh: Path, time_limit_ms: int = 1000, spj: bool = False,
                  name: str | None = None, legacy_dir: Path | None = None) -> dict:
    """当前会话 agent 驱动模式第 1 步：只建工作区/导入题面样例，不调用外部模型。"""
    if not samples:
        raise SystemExit("没有读取到样例：请通过 --samples 提供样例目录，或确认题面含「样例输入/输出」")
    init_backend(dmh)
    legacy_dir = legacy_dir or (Path.home() / ".config" / "asc-helper" / "problem-data-legacy")
    wd = ensure_workspace(code, statement, time_limit_ms, spj, name or code, legacy_dir)
    copy_samples(samples, wd)
    wd.write("statement.md", statement)
    workspace.save_settings(code, name=name or code, time_limit_ms=time_limit_ms,
                            special_judge=spj, tags=None)
    agent_dir = out_dir / "agent"
    agent_dir.mkdir(parents=True, exist_ok=True)
    task = {
        "code": code,
        "name": name or code,
        "workspace": str(wd.path),
        "out_dir": str(out_dir),
        "agent_dir": str(agent_dir),
        "time_limit_ms": time_limit_ms,
        "special_judge": spj,
        "samples": len(samples),
        "required_files": required_agent_files(spj),
        "optional_files": ["brute.cpp"],
        "next": f"把 {required_agent_files(spj)} 写入 {agent_dir}，然后运行："
                f" python scripts/gen_data.py --phase check --code {code} --out {out_dir}",
    }
    (out_dir / "agent_task.json").write_text(json.dumps(task, ensure_ascii=False, indent=2),
                                             encoding="utf-8")
    print(f"=== {code} 已准备（当前会话 agent 驱动模式）===", flush=True)
    print(f"  工作区：{wd.path}", flush=True)
    print(f"  请把 {', '.join(required_agent_files(spj))} 写入：{agent_dir}", flush=True)
    print(f"  完成后运行：python scripts/gen_data.py --phase check --code {code} --out {out_dir}",
          flush=True)
    return task


def check_agent(code: str, out_dir: Path, *, dmh: Path,
                model_label: str = "current-session") -> dict:
    """当前会话 agent 驱动模式第 2 步：读取 <out>/agent/ 源码并做本地验证，不调用外部模型。"""
    init_backend(dmh)
    task_path = out_dir / "agent_task.json"
    if task_path.is_file():
        task = json.loads(task_path.read_text(encoding="utf-8"))
    else:
        task = {}
    agent_dir = out_dir / "agent"
    if not agent_dir.is_dir():
        raise SystemExit(f"找不到 {agent_dir}：请先运行 --phase prepare 并写入源码")
    spj = bool(task.get("special_judge"))
    missing = [n for n in required_agent_files(spj) if not (agent_dir / n).is_file()]
    if missing:
        raise SystemExit("缺少 agent 源码文件：" + "、".join(missing))
    wd = workspace.problem_dir(code)
    if not (wd.path / "problem.json").is_file():
        raise SystemExit(f"DataMaker 工作区不存在：{wd.path}；请先运行 --phase prepare")
    started = time.time()
    # 把 agent 写的源码同步进 DataMaker 工作区
    for name in ("std.cpp", "gen.cpp", "validator.cpp", "checker.cpp", "brute.cpp"):
        p = agent_dir / name
        if p.is_file():
            wd.write(name, p.read_text(encoding="utf-8"))
    try:
        plan = json.loads((agent_dir / "plan.json").read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        raise SystemExit(f"agent/plan.json 不是有效 JSON：{e}")
    if not isinstance(plan, dict) or not isinstance(plan.get("testPoints"), list):
        raise SystemExit("agent/plan.json 缺少 testPoints 数组")
    workspace.save_plan(code, plan)
    statement = wd.read("statement.md") or (out_dir / "agent" / "statement.md").read_text(encoding="utf-8") \
        if (out_dir / "agent" / "statement.md").is_file() else (wd.read("statement.md") or "")
    n_samples = int(task.get("samples") or len(list((wd.path / "samples").glob("*.in"))))
    print(f"=== {code} 当前会话验证（agent 驱动）tl={task.get('time_limit_ms', 1000)}ms ===",
          flush=True)
    return validate_and_save(code, statement, out_dir, wd, dmh, model_label, started,
                             n_samples, driver="agent-session", spj=spj)


def rebuild(code: str, statement: str, samples: list[tuple[str, str]], out_dir: Path,
            *, dmh: Path, model: str, time_limit_ms: int = 1000, spj: bool = False,
            name: str | None = None, legacy_dir: Path | None = None) -> dict:
    if not samples:
        raise SystemExit("没有读取到样例：请通过 --samples 提供样例目录，或确认题面含「样例输入/输出」")
    init_backend(dmh)
    legacy_dir = legacy_dir or (Path.home() / ".config" / "asc-helper" / "problem-data-legacy")
    print(f"=== {code} {name or code} tl={time_limit_ms}ms ===", flush=True)
    wd = ensure_workspace(code, statement, time_limit_ms, spj, name or code, legacy_dir)
    copy_samples(samples, wd)
    wd.write("statement.md", statement)
    workspace.save_settings(code, name=name or code, time_limit_ms=time_limit_ms,
                            special_judge=spj, tags=None)
    c = cfg(model)
    started = time.time()

    std = gen_std(c, statement, samples, time_limit_ms, dmh)
    wd.write("std.cpp", std)

    plan = gen_plan(c, statement, std)
    fill_wrongs(c, statement, std, plan)
    plan["specialJudge"] = spj
    workspace.save_plan(code, plan)

    wd.write("gen.cpp", compile_or_fix(c, "gen", statement, plan, std, wd))
    wd.write("validator.cpp", compile_or_fix(c, "validator", statement, plan, std, wd))
    if spj:
        wd.write("checker.cpp", compile_or_fix(c, "checker", statement, plan, std, wd))
    try:
        brute = compile_or_fix(c, "brute", statement, plan, std, wd)
        if brute:
            wd.write("brute.cpp", brute)
    except Exception as e:  # noqa: BLE001
        print(f"  对拍解生成失败（继续）：{e}", flush=True)

    return validate_and_save(code, statement, out_dir, wd, dmh, model, started,
                             len(samples), driver="cli-headless", spj=spj)


def main() -> int:
    ap = argparse.ArgumentParser(
        description="用 DataMaker 生成有强度的题目数据（支持当前会话 agent 驱动与 headless 自动驱动）")
    ap.add_argument("--phase", choices=("auto", "prepare", "check"), default="auto",
                    help="auto=headless LLM 流水线；prepare/check=当前会话 agent 驱动（不调用外部模型）")
    ap.add_argument("--code", required=True, help="题号/工作区 slug（如 A0645）")
    ap.add_argument("--statement", default=None, help="题面 Markdown 文件（prepare/auto 必需）")
    ap.add_argument("--samples", default=None, help="样例目录（1.in/1.out）；省略则从题面解析样例")
    ap.add_argument("--out", required=True, help="输出目录（写 agent/、generator/ 与 rebuild.json）")
    ap.add_argument("--name", default=None, help="题目标题")
    ap.add_argument("--time-limit", type=int, default=None, help="时限毫秒，默认取 meta.json 或 1000")
    ap.add_argument("--special-judge", action="store_true", help="需要特判程序 checker")
    ap.add_argument("--model", default=PRIMARY_MODEL, help="仅 auto 模式使用")
    ap.add_argument("--dmh", default=None, help="DataMakerHelper 仓库路径")
    ap.add_argument("--legacy-dir", default=None, help="旧生成器源码归档目录")
    ap.add_argument("--json", action="store_true", help="只输出结构化结果")
    args = ap.parse_args()

    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    dmh = resolve_dmh(args.dmh)
    legacy_dir = Path(args.legacy_dir).expanduser() if args.legacy_dir else None

    if args.phase == "check":
        result = check_agent(args.code, out_dir, dmh=dmh)
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        return 0 if result["quality_gate"].get("ok") else 1

    if not args.statement:
        raise SystemExit("prepare/auto 模式需要 --statement 题面文件")
    statement_path = Path(args.statement).expanduser()
    if not statement_path.is_file():
        raise SystemExit(f"题面文件不存在：{statement_path}")
    statement = statement_path.read_text(encoding="utf-8")
    name = args.name
    tl_ms = args.time_limit
    meta_path = out_dir / "meta.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            name = name or meta.get("title")
            if tl_ms is None:
                cfg_meta = meta.get("config") or {}
                tl_ms = int(cfg_meta.get("timeMin") or cfg_meta.get("time") or 1000)
        except Exception:  # noqa: BLE001
            pass
    if tl_ms is None:
        tl_ms = 1000
    if args.samples:
        samples = read_samples_dir(Path(args.samples).expanduser())
    else:
        samples = parse_samples_from_statement(statement)

    if args.phase == "prepare":
        task = prepare_agent(args.code, statement, samples, out_dir, dmh=dmh,
                             time_limit_ms=tl_ms, spj=args.special_judge, name=name,
                             legacy_dir=legacy_dir)
        if args.json:
            print(json.dumps(task, ensure_ascii=False))
        return 0

    result = rebuild(args.code, statement, samples, out_dir, dmh=dmh, model=args.model,
                     time_limit_ms=tl_ms, spj=args.special_judge, name=name,
                     legacy_dir=legacy_dir)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    return 0 if result["quality_gate"].get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
