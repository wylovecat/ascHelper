#!/usr/bin/env python3
"""asc-teacher-helper · 功能 3：在当前会话中生成有强度的题目测试数据。

会话内 agent 驱动：**当前会话模型**生成题目的标程、测试点规划、错解、生成器、
校验器与对拍解；本 CLI 只负责本地准备、编译、验证和落盘，不调用外部 LLM。

依赖本地 DataMakerHelper：
  - 环境变量 DATAMAKER_HOME；或与 ascHelper 同级的 ../DataMakerHelper；或 --dmh。
  - DataMaker 虚拟环境 Python 优先取 DATAMAKER_PYTHON / <dmh>/.venv/bin/python。

流程：
  ① python scripts/gen_data.py --phase prepare --code A0645 \
       --statement path/statement.md --samples path/samples --out out/A0645 --time-limit 1000
     创建 DataMaker 工作区、导入题面与样例，准备 <out>/agent/ 与 agent_task.json。
  ② 当前会话模型把源码写入 <out>/agent/：
       std.cpp、plan.json、gen.cpp、validator.cpp（SPJ 加 checker.cpp；建议 brute.cpp）。
  ③ python scripts/gen_data.py --phase check --code A0645 --out out/A0645
     本地同步源码到 DataMaker 工作区，执行编译、主流程、对拍、杀伤率、质量门禁；
     通过后写 <out>/generator/ 与 <out>/rebuild.json。

输出：只保留可重建源码与验证摘要；完整 .in/.ans 留在本地 DataMaker 工作区，
不写入同步盘。本脚本不向 OJ/爱思创站点发写请求。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

# DataMaker backend 模块在 init_backend() 中延迟加载，--help / 离线单测不依赖它。
workspace = None
quality_evaluate = None

STD_GUIDE = """会话内生成时参考 DataMakerHelper/backend/core/prompts.py 的提示词口径：
- std.cpp：C++17 完整程序，stdin/stdout，先通过全部题面样例；
- plan.json：含 constraints / testPoints / wrongSolutions（可带代码）/ 可选 subtasks；
- gen.cpp：testlib 生成器，registerGen(argc, argv, 1)，解析 opt<> 参数并覆盖全部 genArgs；
- validator.cpp：testlib 校验器，registerValidation + --group 校验；
- brute.cpp：正确但较慢的对拍解（写不出可写 // NO_BRUTE）；
- checker.cpp：仅 SPJ 需要（registerTestlibCmd）。"""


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


def required_agent_files(spj: bool = False) -> list[str]:
    """当前会话模型需要写进 <out>/agent/ 的必填源码文件。"""
    files = ["std.cpp", "plan.json", "gen.cpp", "validator.cpp"]
    if spj:
        files.append("checker.cpp")
    return files


# ---------------------------------------------------------------- 后端加载与本地执行

def init_backend(dmh: Path) -> None:
    global workspace, quality_evaluate
    if not (dmh / "backend" / "core" / "llm.py").is_file():
        raise SystemExit(f"找不到 DataMakerHelper：{dmh}（可用 --dmh / DATAMAKER_HOME 指定）")
    if str(dmh) not in sys.path:
        sys.path.insert(0, str(dmh))
    from backend.core import workspace as _workspace
    from backend.core.quality_gate import evaluate as _qe
    workspace, quality_evaluate = _workspace, _qe


def _venv_python(dmh: Path) -> str:
    env = os.environ.get("DATAMAKER_PYTHON")
    if env and Path(env).is_file():
        return env
    for rel in (".venv/bin/python", ".venv/Scripts/python.exe"):
        p = dmh / rel
        if p.is_file():
            return str(p)
    return sys.executable


def archive_legacy(code: str, wd, legacy_dir: Path) -> None:
    dst = legacy_dir / code
    if dst.exists():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("gen.cpp", "std.cpp", "validator.cpp", "checker.cpp", "brute.cpp",
                 "plan.json", "problem.json", "report.json", "killreport.json",
                 "crosscheck.json"):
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


# ---------------------------------------------------------------- 准备与验证

def validate_and_save(code: str, statement: str, out_dir: Path, wd, dmh: Path,
                      started: float, n_samples: int, *, spj: bool = False) -> dict:
    """对 DataMaker 工作区里当前会话已写好的源码跑本地验证并落盘（不调用外部模型）。"""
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
        "driver": "agent-session",
        "rebuilt_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "model": "current-session",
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
                "rebuilt_at": result["rebuilt_at"], "model": "current-session",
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
    """步骤 ①：建 DataMaker 工作区、导入题面样例、准备 <out>/agent/；不调用模型。"""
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
        "guide": STD_GUIDE,
        "next": f"把 {required_agent_files(spj)} 写入 {agent_dir}，然后运行："
                f" python scripts/gen_data.py --phase check --code {code} --out {out_dir}",
    }
    (out_dir / "agent_task.json").write_text(json.dumps(task, ensure_ascii=False, indent=2),
                                             encoding="utf-8")
    print(f"=== {code} 已准备（当前会话模型生成源码）===", flush=True)
    print(f"  工作区：{wd.path}", flush=True)
    print(f"  请把 {', '.join(required_agent_files(spj))} 写入：{agent_dir}", flush=True)
    print(f"  完成后运行：python scripts/gen_data.py --phase check --code {code} --out {out_dir}",
          flush=True)
    return task


def check_agent(code: str, out_dir: Path, *, dmh: Path) -> dict:
    """步骤 ②：读取 <out>/agent/ 里当前会话模型写的源码，本地编译/验证/落盘。"""
    init_backend(dmh)
    task_path = out_dir / "agent_task.json"
    task = json.loads(task_path.read_text(encoding="utf-8")) if task_path.is_file() else {}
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
    statement = wd.read("statement.md") or ""
    n_samples = int(task.get("samples") or len(list((wd.path / "samples").glob("*.in"))))
    print(f"=== {code} 本地验证（当前会话模型源码）tl={task.get('time_limit_ms', 1000)}ms ===",
          flush=True)
    return validate_and_save(code, statement, out_dir, wd, dmh, started,
                             n_samples, spj=spj)


def main() -> int:
    ap = argparse.ArgumentParser(
        description="当前会话模型生成题目源码，CLI 本地准备/编译/验证（不调用外部 LLM）")
    ap.add_argument("--phase", choices=("prepare", "check"), required=True,
                    help="prepare=本地准备；check=同步 agent 源码并本地验证")
    ap.add_argument("--code", required=True, help="题号/工作区 slug（如 A0645）")
    ap.add_argument("--statement", default=None, help="题面 Markdown 文件（prepare 必需）")
    ap.add_argument("--samples", default=None, help="样例目录（1.in/1.out）；省略则从题面解析样例")
    ap.add_argument("--out", required=True, help="输出目录（写 agent/、generator/ 与 rebuild.json）")
    ap.add_argument("--name", default=None, help="题目标题")
    ap.add_argument("--time-limit", type=int, default=None, help="时限毫秒，默认取 meta.json 或 1000")
    ap.add_argument("--special-judge", action="store_true", help="需要特判程序 checker")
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
        raise SystemExit("prepare 模式需要 --statement 题面文件")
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
    samples = (read_samples_dir(Path(args.samples).expanduser()) if args.samples
               else parse_samples_from_statement(statement))
    task = prepare_agent(args.code, statement, samples, out_dir, dmh=dmh,
                         time_limit_ms=tl_ms, spj=args.special_judge, name=name,
                         legacy_dir=legacy_dir)
    if args.json:
        print(json.dumps(task, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
