#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""无头编译易语言 .e -> 原生 exe/dll（走本套装自己的宿主支持库链路，零第三方依赖）。

    python ecompile.py <输入.e|文本目录> <输出.exe|输出.dll> [--kind 静态编译种类]
                       [--fne <elang_addin.fne>] [--home <易语言目录>] [--etool <QAQ-ETool.exe>]
                       [--echeck <echeck.py>] [--timeout 300] [--workdir <目录>] [--json] [-q]
    python ecompile.py <输入.e|文本目录> --check [--fast] [--json] [-q]
                       # 只要语法检查、不要产物（--fast = 毫秒级但不充分，见下）
    python ecompile.py --doctor [--json]

`--check`：**把编译器当语法/语义检查器用**（不产生产物，只回答"源码有没有问题"）
=========================================================================
判据（实测）：易语言编译的第一阶段是整个工程的语法/语义静态检查，**只有它全过了，
编译器才会弹「请输入欲编译到的可执行文件名：」保存框**。于是——

    保存框出现  ⇒ 源码静态检查通过（宿主库随即按 PID 收尾，等于"直接取消编译"）
    没等到保存框 / 面板出现 `错误(NNNN): …` / IDE 自崩 ⇒ **不能判通过**

所以 `--check` 的默认实现是「真编译 + 保存框为判据」，比真编译省掉的是产物落盘与链接之后
的一切；拿到结论就收工。

`--check --fast` 改走官方 `FN_PRE_COMPILE`（毫秒级），但**实测不可靠**：对本机确定有
问题的源码（易语言自己回读标 `!!!无法识别` 的那种）它也返回成功。它只适合当「IDE 能不能
吞下这份源码」的超快冒烟测试，**别拿它当通过判据**。

这是**唯一**能验出下面这类问题的手段，纯文本静态检查（`echeck.py`）看不到：

  错误(10022): 子程序“_OnGuildPush”具有返回值定义，但实际上却没有返回数据或者并不是
               所有程序分支都返回了数据。
  错误(10044): 不能将 "整数型" 数据转换到 "逻辑型" 数据

⚠️ 本机的已知限制：**第三方 IDE 插件会在报错路径上把 IDE 带崩**（`eExitCode=0xC0000005`），
此时错误原文可能来不及写进输出面板 —— 脚本会如实报 `failed` / 崩溃退出码（**不会**误判成
通过），但拿不到 `错误(NNNN)` 的具体文字。要读原文就开 IDE 手动编译一次。

⇒ **改完代码先 `--check` 一遍**，通过了再决定是否真编译。

工作目录（临时目录里的 `ecompile_<随机>`，放加壳副本、编译面板日志、运行轨迹）的保留规则
是**按「有没有值得回看的日志」**判定的，不看你是不是用了 `--check`：

  * 成功（`ok=true`）             → **删**。日志没有回看价值。
  * 还没跑到编译器就失败（加壳/转换挂了）→ **删**。原因已经在 `error` 字段里，
                                    目录里没有额外信息，留着只会制造「查不到路径的孤儿目录」。
  * 跑到了编译器才失败            → **保留**，并把路径写进结果 JSON 的 `workdir` / `logUtf8`，
                                    里面有编译面板日志的 UTF-8 视图，可直接回看原始报错。

保留的目录**最多留最近 10 个**（每次调用顺手清理更旧的），所以不会把 `%TEMP%` 堆满。
需要固定位置就自己给 `--workdir`（给了就从不删）。

流程（真编译；`--check` 省掉产物等待）：

  0. **流程分支硬门禁（2026-10-24 起，无条件）**：先用 echeck.py --branch-only 检查
     输入源码；任何流程分支错误都拒绝编译（不解决就不允许编译）。输入是 .e 时先
     用 QAQ-ETool 拆到临时目录；拆包不完整也拒绝编译。echeck.py 由同装的
     elang-ai-coding 技能提供，找不到照样 fail closed。
  1. 输入是文本目录（含 代码/ 或 class/）时先 t2e 出 .e（QAQ-ETool，由同装的技能
     qaq-etool-cli 提供；定位顺序见 etool.py）。
  2. mkcage 加壳：把本套装宿主库 elang_addin 登记进工程库表（绝不改原 .e）。
  3. elaunch --compile：临时投放 .fne 到 lib\\ → 启动独立 IDE → 宿主库进程内触发
     静态编译功能号（官方 FNST_RUN 家族，见 elang-debug 技能《接口与调用约定清单》）→
     自动填「请输入欲编译到的可执行文件名」保存框 → 监视期望产物出现 → 按 PID 收尾，
     并对易语言安装目录做 before/after diff 自证还原。

无头 + 进程隔离（默认，v1.4.0）：**e.exe 跑在私有隐藏桌面上，并装进作业对象**。
IDE 加载的 iDraw / CeTools 等插件装的全局键鼠钩子、窗口、焦点、模态框都只存在于那个桌面，
碰不到用户的真实桌面；作业对象限制 CPU（硬上限，默认 50%，ELANG_AI_CPU_PCT）、内存、进程数，
并保证本进程无论怎么死（超时/被强杀）e.exe 都被内核一并收掉。
`--isolation {desktop,job,none}`：desktop=默认；job=只有作业对象（`--visible` 自动选，窗口出现在
用户桌面；插件钩子仍在用户输入链上，只建议排障）；none=旧行为（窗口隐藏守护，不隔离）。
（历史备注：旧文档写过「e.exe 在非默认桌面 0.04 秒退出」，v1.4.0 复测不成立。）
个别大型 DLL 工程若在无头编译中崩（eExitCode=0xC0000005），怀疑与窗口守护链对 IDE
窗口的并发改写有关，可改 `--headless park`（只移出屏幕不隐藏）或 `--visible` 重试
（desktop 隔离模式下不再有窗口守护链，这类崩溃的并发源已被去掉）。

静态编译种类（--kind，缺省 static_console）：

  static         FN_COMPILE_STATIC(0x05020007)   按 IDE 当前工程类型静态编译
  static_exe     FN_STATIC_COMPILE_WINDOWS_EXE   静态编译为 Windows 程序
  static_console FN_STATIC_COMPILE_WINDOWS_CONOLE_EXE  静态编译为 Windows 控制台程序
  static_dll     FN_STATIC_COMPILE_WINDOWS_DLL   静态编译为 Windows 动态链接库
  exe/console/dll                                    对应的非静态编译
  ecom           FN_COMPILE_WINDOWS_ECOM         编译为易模块（.ec）—— 易模块工程用这个

易模块（--kind ecom）交付门禁（--ecom-validate 默认开启）
=========================================================================
编译成功 ≠ 可以交付。.ec 产物默认自动过两道门禁，不过就删掉候选并返回失败：
  门禁1  头 8 字节 = CNWTEPRG（合法已编译易模块；t2e 产物伪装的一律拦下）
  门禁3  反向抽取（e2t）成功、无 [错误] 且退出码 0；给了 --guard 还要命中
         全部关键语句（丢代码的模块在这里现形，历史上已 3 次静默丢代码）。
红线详见 --help 尾部。

结果 JSON（--json；stdout 只放 JSON）：
  真编译 {"ok":true,"status":"ok","output":"…","outputSize":N,"branchGate":{…},…}
  --check {"ok":true,"status":"syntax-ok","errors":null,"branchGate":{…},…}
          {"ok":false,"status":"syntax-error","errors":["错误(10022): …",…],"errorTail":[…],…}
  流程分支门禁失败 {"ok":false,"branchGate":{"ok":false,"branch":{"errors":N,"warnings":0,
                    "passed":false,"messages":[…]}},"error":"流程分支门禁未过…"}
退出码：0 成功/语法通过；2 环境或输入错误；3 编译失败、语法错误或超时；4 自检未通过。

⚠️ 前提：静态编译需要本机 IDE 已配置过「静态编译链接器」（首次请在 IDE 里手动
   静态编译一次完成配置）；本套装实测通过的环境即满足该前提。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ec_guard                                             # noqa: E402
import etool                                                # noqa: E402

EXIT_OK, EXIT_ENV, EXIT_COMPILE, EXIT_DOCTOR = 0, 2, 3, 4


class EcompileAbort(Exception):
    """带退出码的可预期失败；由 main 统一产出最后一份 JSON/文本结果。"""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


SKILL_SCRIPTS = Path(__file__).resolve().parent
SKILL_ROOT = SKILL_SCRIPTS.parent

KINDS = ("static", "static_exe", "static_console", "static_dll", "exe", "console", "dll", "ecom")

# `--check` 失败时要保留现场（编译器的面板日志就在工作目录里），但**必须限量**：
# 无限堆积会把 %TEMP% 撑满（实测一次会话就留了 73 个目录 / 6.6 MB）。
KEEP_WORKDIRS = 10

# 红线（2026-09-26 用户当面要求写进 skill/工具链，--help 里也展示）
RED_LINES = """\n交付红线（违反任何一条都不准交付）:
  1. .ec 必须由 .e 经官方 IDE 编译产出（头 8 字节 = CNWTEPRG）；
     t2e 产物只是 .e 源码，严禁改扩展名/伪装成 .ec 部署。
  2. QAQ-ETool 报 [错误] 或退出码 2（无法解析 / 未验证代码）⇒ 代码没转全 ⇒ 立即失败，
     严禁继续编译。
  3. 候选 .ec 部署前必须反向抽取（e2t）验证关键语句仍在；缺失 = 丢代码，不准交付
     （--ecom-validate 默认开启；关键语句清单用 --guard 指定）。
  4. 覆盖常用模块前必须先备份旧版。
  5. 流程分支问题一律为错误；echeck --branch-only 不过 ⇒ 禁止启动编译器（无旁路开关）。
"""


def out(msg: str) -> None:
    print(msg, file=sys.stderr)


def _harden_stdout() -> None:
    """让「打印结果」永远不会成为失败原因。

    本机控制台是 GBK（cp936）。IDE 面板/弹窗原文里只要出现一个 GBK 编不出的字符
    （实测：解码失败留下的 U+FFFD），`print(json.dumps(...))` 就会抛
    UnicodeEncodeError —— 于是**编译明明成功了，调用方却只看到一段 traceback**，
    连 JSON 都拿不到（这正是 2026-10-09 那次对照实验踩到的坑）。
    统一改成「编不出的字符替换掉」，宁可少一个字符，也不能丢结论。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")          # type: ignore[union-attr]
        except Exception:                                 # noqa: BLE001
            pass


def prune_workdirs(keep: int = KEEP_WORKDIRS) -> None:
    """只保留最新的 keep 个 `ecompile_*` 临时工作目录，其余删掉。

    这些目录里放的是 `--check` 失败时的现场记录（面板日志、加壳中间件），
    留最近几份足够回看问题；旧的一律清掉。失败不可怕，静默堆积才可怕 ——
    所以整体吞掉异常，绝不影响主流程结论。
    """
    try:
        cand: list[tuple[float, Path]] = []
        for p in Path(tempfile.gettempdir()).glob("ecompile_*"):
            try:
                if p.is_dir():
                    cand.append((p.stat().st_mtime, p))
            except OSError:
                pass
        cand.sort(key=lambda t: t[0], reverse=True)
        for _, p in cand[keep:]:
            shutil.rmtree(p, ignore_errors=True)
    except Exception:
        pass


def find_tool(name: str, sub: str) -> Path | None:
    """定位工具时优先工作区真源，再回退到已安装技能副本。"""
    cands: list[Path] = []
    # 开发工作区布局：tools/ 保存 Python 真源，src/addin/ 保存 FNE 真源产物。
    # 不可优先命中 ~/.agents 的旧安装副本，否则本次修复不会实际生效。
    if "scripts" in sub:
        cands.append(SKILL_SCRIPTS / name)
    elif "assets" in sub:
        cands.append(SKILL_ROOT / "src" / "addin" / name)
    cands += [SKILL_ROOT / sub / name,
             SKILL_ROOT.parent / sub / name,
             Path.home() / ".agents" / "skills" / sub / name]
    for c in cands:
        if c.is_file():
            return c
    return None


def find_etool(explicit: str | None) -> str | None:
    """QAQ-ETool：--etool → QAQ_ETOOL → 同级技能 qaq-etool-cli → ~/.agents → PATH。"""
    return etool.find(explicit)


def find_echeck(explicit: str | None) -> Path | None:
    """定位 elang-ai-coding 的 echeck.py。

    ecompile 的流程分支门禁是硬依赖：找不到就不允许编译（fail closed）。
    顺序：--echeck → 同级技能 elang-ai-coding → ~/.agents → ~/.dsh。
    """
    if explicit:
        p = Path(explicit)
        return p if p.is_file() else None
    cands = [
        SKILL_ROOT.parent / "elang-ai-coding" / "scripts" / "echeck.py",
        # 开发工作区布局：tools/ 里放的是 Python 真源；不能优先命中 ~/.agents 的旧副本。
        SKILL_ROOT / "tools" / "echeck.py",
        Path.home() / ".agents" / "skills" / "elang-ai-coding" / "scripts" / "echeck.py",
        Path.home() / ".dsh" / "skills" / "elang-ai-coding" / "scripts" / "echeck.py",
    ]
    for p in cands:
        if p.is_file():
            return p
    return None


def branch_gate(src: Path, tool: str | None, work: Path,
                echeck: Path | None) -> dict:
    """编译前强制跑 echeck --branch-only；任何流程分支错误都拒绝编译。

    这是用户明确要求的硬门禁：流程分支问题一律是错误，不解决就不允许编译。
    输入是 .e 时先用 QAQ-ETool 拆到临时文本目录；拆包不完整（rc≠0 或有
    [错误]）也按门禁失败处理，绝不在结构未知的源码上启动编译器。
    """
    res: dict[str, object] = {
        "ok": False,
        "echeck": str(echeck) if echeck else None,
        "rule": "流程分支问题一律为错误；不解决不允许编译",
    }
    if not echeck or not echeck.is_file():
        res["error"] = "缺少流程分支门禁 echeck.py（elang-ai-coding 技能 scripts/）"
        return res

    text_dir = src
    if src.is_file():
        if not tool:
            res["error"] = "输入 .e 需要 QAQ-ETool 拆包后才能跑流程分支门禁。" + etool.NOT_FOUND
            return res
        unpacked = work / "branch_gate_text"
        shutil.rmtree(unpacked, ignore_errors=True)
        r = etool.run(tool, "e2t", str(src), str(unpacked), "-level", "2")
        if not r.clean:
            res["error"] = ("流程分支门禁无法完整拆包（rc=%s）：%s"
                            % (r.rc, r.info() or r.tail()))
            return res
        text_dir = unpacked

    so_path = work / "branch_gate.stdout.txt"
    se_path = work / "branch_gate.stderr.txt"
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    cmd = [sys.executable, str(echeck), str(text_dir), "--branch-only", "--json"]
    try:
        with open(so_path, "w", encoding="utf-8") as so, \
                open(se_path, "w", encoding="utf-8") as se:
            p = subprocess.run(cmd, stdout=so, stderr=se, env=env)
    except OSError as exc:
        res["error"] = "流程分支门禁无法执行: %s" % exc
        return res
    raw = so_path.read_text(encoding="utf-8", errors="replace")
    try:
        d = json.loads(raw)
    except ValueError:
        tail = se_path.read_text(encoding="utf-8", errors="replace")[-500:]
        res["error"] = ("流程分支门禁未返回 JSON（rc=%s）。stdout=%r stderr=%s"
                        % (p.returncode, raw[-300:], tail))
        return res
    branch = d.get("branch") or {}
    res["branch"] = branch
    res["exitCode"] = p.returncode
    if not branch:
        res["error"] = "流程分支门禁输出缺少 branch 字段"
        return res
    res["ok"] = bool(branch.get("passed")) and p.returncode == 0
    if not res["ok"]:
        msgs = branch.get("messages") or d.get("errors") or []
        if not msgs:
            msgs = ["流程分支错误 %s 条" % branch.get("errors", "?")]
        res["error"] = ("流程分支门禁未过（不解决不允许编译）：\n  - "
                        + "\n  - ".join(str(m) for m in msgs[:20]))
        if len(msgs) > 20:
            res["error"] += "\n  …（另有 %d 条）" % (len(msgs) - 20)
    return res


def find_elang_dir(explicit: str | None) -> Path | None:
    cands: list[Path] = []
    if explicit:
        cands.append(Path(explicit))
    env = os.environ.get("ELANG_HOME")
    if env:
        cands.append(Path(env))
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\FlySky\E\Install") as k:
            val = winreg.QueryValueEx(k, "Path")[0]
            if val:
                p = Path(val)
                # 该注册表值实测指向 lib\\ 子目录（也可能直接是安装根）
                cands.append(p.parent / "e.exe")
                cands.append(p / "e.exe")
    except OSError:
        pass
    try:
        assoc = subprocess.run(["cmd", "/c", "ftype", "E.Document"],
                               capture_output=True, text=True).stdout
        m = re.search(r'"([^"]+e\.exe)"', assoc, re.I)
        if m:
            cands.append(Path(m.group(1)))
    except OSError:
        pass
    for c in cands:
        if c.is_file():
            return c.parent
    return None


def ec_internal_name(path: Path) -> str | None:
    """读易模块(.ec) / 易语言工程(.e) 在文件头记录的**内部模块名**。

    头部结构：`CNWTEPRG` + 8 字节版本 + …，随后在 0x100~0x180 之间有一处
    `[uint32 长度][GBK 名字]`。实测该字段就是模块名（用文件名当模块名的那个）。

    ⚠️ 易语言 IDE 会**强制把内部名同步成文件名**（打开 .ec 再保存即被改写）。
    而宿主工程里所有「类 / 公开命令」都挂在这个名字上，名字一变引用就断，
    症状是编译期 IDE 直接 0xc0000005 崩溃——**没有任何报错信息**。见 nameMismatch。
    """
    try:
        with open(path, "rb") as f:
            head = f.read(0x200)
    except OSError:
        return None
    if not head.startswith(b"CNWTEPRG"):
        return None
    for off in range(0x100, max(0x100, min(len(head) - 4, 0x180))):
        n = int.from_bytes(head[off:off + 4], "little")
        if not (1 <= n <= 64):
            continue
        raw = head[off + 4:off + 4 + n]
        if len(raw) < n:
            break
        try:
            s = raw.decode("gbk")
        except UnicodeDecodeError:
            continue
        if s and all(ch.isprintable() for ch in s):
            return s
    return None


def validate_ec(dst: Path, tool: str | None, guard: str | None, work: Path) -> dict:
    """候选 .ec 交付门禁（红线1+红线3）。返回 {"ok": bool, "error": str|None, ...}。

    门禁1：头 8 字节必须是 CNWTEPRG（合法已编译易模块；t2e 产物伪装的一律不是）。
    门禁3：反向抽取（QAQ-ETool -mode e2t）必须成功、无 [错误] 且退出码 0；
           给了 --guard 时还必须命中全部关键语句/子程序体量规则。
    失败时调用方必须把候选 .ec 删掉，绝不让坏模块流到部署位。
    """
    r: dict[str, object] = {"ok": True, "error": None}
    try:
        head = dst.open("rb").read(8)
    except OSError as e:
        return {"ok": False, "error": "门禁1 无法读取产物头: %s" % e}
    if head != b"CNWTEPRG":
        return {"ok": False,
                "error": "门禁1 失败：头 8 字节 = %r ≠ b'CNWTEPRG'，不是合法已编译易模块"
                         % head}
    r["header"] = "CNWTEPRG"

    if not tool:
        return {"ok": False,
                "error": "门禁3 无法执行：" + etool.NOT_FOUND +
                         " 按红线3，未做反向抽取验证的 .ec 不准交付"}
    audit = work / "audit"
    p = etool.run(tool, "e2t", dst, audit, "-nosidecar")
    has_txt = (audit / "代码").is_dir() or (audit / "class").is_dir()
    if not p.clean or not has_txt:
        return {"ok": False,
                "error": "门禁3 失败：e2t 反向抽取未干净完成（必须 rc=0、SUCC 且无[错误]；rc=%s）。"
                         "坏模块不准交付。\n%s"
                         % (p.rc, (p.stderr or p.stdout)[-300:])}
    pm = ec_guard.parse_error_block(p.stdout, p.stderr, rc=p.rc)
    if pm:
        return {"ok": False,
                "error": "门禁3 失败：反向抽取没能完整还原代码（产物方法体损坏）。\n%s" % pm}
    r["reverseExtract"] = str(audit)

    if guard:
        fails = ec_guard.check_text_dir(audit, guard)
        if fails:
            return {"ok": False,
                    "error": "门禁3 失败：反向抽取关键语句缺失（丢代码，不准交付）：\n  - %s"
                             % "\n  - ".join(fails)}
        r["guard"] = "PASS (%s)" % os.path.basename(guard)
    return r


def doctor(args) -> int:
    mkcage = find_tool("mkcage.py", "elang-debug" + os.sep + "scripts")
    elaunch = find_tool("elaunch.py", "elang-debug" + os.sep + "scripts")
    fne = Path(args.fne) if args.fne else find_tool(
        "elang_addin.fne", "elang-debug" + os.sep + "assets")
    tool = find_etool(args.etool)
    echeck = find_echeck(args.echeck)
    elang = find_elang_dir(args.home)
    checks = {
        "mkcage": str(mkcage) if mkcage else None,
        "elaunch": str(elaunch) if elaunch else None,
        "elang_addin_fne": str(fne) if fne else None,
        "qaq_etool": tool,
        "echeck": str(echeck) if echeck else None,
        "elang_dir": str(elang) if elang else None,
        "static_linker_note": "静态编译要求 IDE 已配置过静态链接器（首次先在 IDE 手动静态编译一次）",
    }
    # QAQ-ETool 是加壳（mkcage）、文本目录输入与 .ec 门禁的必需品；
    # echeck 是编译前流程分支硬门禁的必需品，缺了必须 fail closed。
    ok_all = all([mkcage, elaunch, fne, elang, tool, echeck])
    # 进程隔离能力（只建桌面+作业对象，不启动进程）；建不起来不判失败，会自动降级，但要告知
    iso = None
    if elaunch:
        try:
            r = subprocess.run([sys.executable, str(elaunch), "--isolation-selftest"],
                               capture_output=True, timeout=30)
            iso = json.loads((r.stdout or b"{}").decode("utf-8", "replace") or "{}")
        except Exception as ex:                      # noqa: BLE001
            iso = {"desktop": False, "job": False, "error": str(ex)}
    checks["isolation"] = iso
    # 残留的 lib\elang_addin.fne = 上次被强杀时没来得及清理（严禁常驻）
    stray = None
    if elang:
        sp = Path(elang) / "lib" / "elang_addin.fne"
        stray = str(sp) if sp.exists() else None
    checks["stray_fne"] = stray
    result = {"ok": ok_all, **checks}
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        for k, v in checks.items():
            out("  %s = %s" % (k, v))
        out("  自检: %s" % ("通过" if ok_all else "未通过"))
    return EXIT_OK if ok_all else EXIT_DOCTOR


# ecompile 对外的承诺是「绝不改原工程」。t2e 读的是用户的文本目录，为防转换工具
# 就地改写或新建项目文件 `项目.qtprj`（把临时路径写进别人的工程），这里快照 + 还原
# （连 mtime 一起还原，免得版本控制每次都报这个文件被改）。
PRJ_NAMES = ("项目.qtprj", "project.qtprj")


def snapshot_prj(src: Path) -> dict:
    """记录项目文件（`项目.qtprj` 等）的原状；**不存在的也记一条 None**，用于事后判定「是被新建的」。"""
    snap = {}
    for n in PRJ_NAMES:
        p = src / n
        try:
            if p.is_file():
                st = p.stat()
                snap[p] = (p.read_bytes(), st.st_atime, st.st_mtime)
            elif os.path.lexists(p):
                # 目录、断链等异常节点不能被误判成“原本不存在”；否则还原时
                # 会把用户原有的节点删掉。此类节点一律不改不猜。
                snap[p] = ("<unreadable>",)
            else:
                snap[p] = None
        except OSError:
            # 存在但读不了：绝不能把它记成“原本不存在”，否则 restore 会删用户文件。
            snap[p] = ("<unreadable>",)
    return snap


def restore_prj(snap: dict) -> list:
    """还原被就地改写的项目文件；返回实际被还原的文件名列表。"""
    fixed = []
    for p, orig in snap.items():
        try:
            if orig is None:
                if os.path.lexists(p):         # 原本没有 ⇒ 是转换时新建的，删掉才算还原
                    p.unlink()
                    fixed.append(p.name + "（新建已删）")
                continue
            if isinstance(orig, tuple) and orig and orig[0] == "<unreadable>":
                continue                       # 快照失败：此后任何变化都不得猜测或删除
            data, at, mt = orig
            changed = False
            if p.read_bytes() != data:
                p.write_bytes(data)
                changed = True
            st = p.stat()
            if st.st_atime != at or st.st_mtime != mt:
                os.utime(p, (at, mt))
                changed = True
            if changed:
                fixed.append(p.name)
        except OSError:
            pass
    return fixed


def _identity(path: Path) -> str:
    """路径身份比较：realpath + normcase，绝不用于向用户展示的落盘位置。"""
    return os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(path))))


def _same_path(a: Path, b: Path) -> bool:
    return _identity(a) == _identity(b)


def _decode_qtprj(path: Path) -> dict:
    raw = path.read_bytes()
    last = None
    for enc in ("utf-8-sig", "gbk"):
        try:
            data = json.loads(raw.decode(enc))
        except Exception as exc:                       # noqa: BLE001
            last = exc
            continue
        if not isinstance(data, dict):
            raise EcompileAbort(EXIT_ENV, "项目文件根节点不是 JSON 对象: %s" % path)
        return data
    raise EcompileAbort(EXIT_ENV, "无法解析项目文件 %s: %s" % (path, last))


def _sibling_original(src: Path) -> Path | None:
    """从 <原名>_解包工程 反推同目录的原始 .e；找不到就返回 None。"""
    suffix = "_解包工程"
    if not src.is_dir() or not src.name.endswith(suffix):
        return None
    stem = src.name[:-len(suffix)]
    if not stem:
        return None
    try:
        entries = list(src.parent.iterdir())
    except OSError:
        return None
    for p in entries:
        if p.is_file() and p.suffix.lower() == ".e" and \
                os.path.normcase(p.stem) == os.path.normcase(stem):
            # 必须落到真实源 .e 的真实父目录；软链接旁的目录不是模块解析基准。
            try:
                return p.resolve(strict=True)
            except OSError:
                return None
    return None


def resolve_source_root(src: Path, source_e_arg: str | None) -> tuple[Path, Path, str]:
    """定位原始 .e 及其目录；任何不确定都 fail closed。

    顺序： .e 输入自身 → --source-e → qtprj 的 Source → 同名 ../<原名>.e。
    所有生效 .e 都必须落在原始 .e 的**真实同级目录**，否则同级 .ec 会解析失败。
    """
    if src.is_file():
        if source_e_arg:
            raise EcompileAbort(EXIT_ENV, "--source-e 只能用于文本目录输入，不能与 .e 输入同用")
        if src.suffix.lower() != ".e":
            raise EcompileAbort(EXIT_ENV, "输入文件必须是 .e（模块 .ec 请先反编译为文本工程）: %s" % src)
        return src.parent, src, "input-e"

    if not src.is_dir():
        raise EcompileAbort(EXIT_ENV, "输入既不是 .e 也不是文本目录: %s" % src)

    if source_e_arg:
        p = Path(source_e_arg).expanduser().resolve()
        if not p.is_file():
            raise EcompileAbort(EXIT_ENV, "--source-e 指向的原始 .e 不存在: %s" % p)
        if p.suffix.lower() != ".e":
            raise EcompileAbort(EXIT_ENV, "--source-e 必须是 .e: %s" % p)
        return p.parent, p, "explicit-source-e"

    found: list[tuple[Path, str, bool]] = []
    for name in PRJ_NAMES:
        prj = src / name
        if not prj.is_file():
            continue
        data = _decode_qtprj(prj)
        raw = data.get("Source")
        if raw is None:
            continue
        if not isinstance(raw, str) or not raw.strip():
            raise EcompileAbort(EXIT_ENV, "%s 的 Source 不是非空字符串: %r" % (prj, raw))
        p = (prj.parent / raw.strip()).resolve()
        exists = p.is_file()
        if exists and p.suffix.lower() != ".e":
            raise EcompileAbort(EXIT_ENV, "%s 的 Source 不是 .e: %s" % (prj, p))
        if not exists:
            local_code = os.path.normcase(p.name) == os.path.normcase("代码.e") and \
                _same_path(p.parent, src)
            if not local_code:
                raise EcompileAbort(
                    EXIT_ENV,
                    "项目文件 %s 指向的 Source 不存在: %s；请先恢复该 .e，"
                    "或用 --source-e 明确指定原始 .e" % (prj, p))
        found.append((p, "qtprj:%s" % name, not exists))

    sibling = _sibling_original(src)
    if sibling is not None:
        found.append((sibling, "sibling-unpacked", False))

    if not found:
        raise EcompileAbort(
            EXIT_ENV,
            "文本工程无法确定原始 .e 所在目录。请用 --source-e <原始.e> 指定，"
            "或保持目录名为 <原名>_解包工程 且同目录存在 <原名>.e")

    # qtprj 的 Source=项目内 代码.e 只说明“本工程自己生成 .e”；若同时存在
    # <原名>_解包工程 的同级原文件，原文件才是模块解析基准。
    dedup: dict[str, tuple[Path, str, bool]] = {}
    for p, how, missing in found:
        key = _identity(p)
        if key not in dedup:
            dedup[key] = (p, how, missing)
        elif dedup[key][2] and not missing:
            dedup[key] = (p, how, missing)
    candidates = list(dedup.values())
    if len(candidates) > 1:
        local_code = [c for c in candidates
                  if os.path.normcase(c[0].name) == os.path.normcase("代码.e")
                  and _same_path(c[0].parent, src)]
        nonlocal_candidates = [c for c in candidates if c not in local_code]
        if len(local_code) == 1 and len(nonlocal_candidates) == 1:
            candidates = nonlocal_candidates
        else:
            lines = ["\n  - %s (%s)" % (c[0], c[1]) for c in candidates]
            raise EcompileAbort(
                EXIT_ENV,
                "文本工程存在互相冲突的原始 .e 候选，拒绝猜测：" + "".join(lines)
                + "\n请用 --source-e 明确指定唯一原始 .e")
    p, how, missing = candidates[0]
    if not missing:
        try:
            p = p.resolve(strict=True)
        except OSError as exc:
            raise EcompileAbort(EXIT_ENV, "无法解析原始 .e 的真实路径: %s: %s" % (p, exc)) from exc
    if not p.parent.is_dir():
        raise EcompileAbort(EXIT_ENV, "原始 .e 的目录不存在: %s" % p.parent)
    return p.parent, p, how


def allocate_artifact(source_e: Path, tag: str, reserved: set[str] | None = None) -> Path:
    """在 source_e 的真实同级目录分配不冲突的 .e 名；绝不创建父目录。"""
    reserved = reserved if reserved is not None else set()
    stem, suffix = source_e.stem, source_e.suffix or ".e"
    for i in range(1, 10000):
        name = "%s_%s%s%s" % (stem, tag, "" if i == 1 else "_%d" % i, suffix)
        p = source_e.parent / name
        key = _identity(p)
        if not os.path.lexists(p) and key not in reserved and not _same_path(p, source_e):
            reserved.add(key)
            return p
    raise EcompileAbort(EXIT_ENV, "无法为 %s 分配不冲突的临时 .e 名称" % source_e)


def ensure_tracked_directories(path: Path,
                              created: list[Path] | None = None) -> list[Path]:
    """逐级创建目录，只把本次确实新建的层级记入 created（父在前）。

    失败时也不能丢掉已创建的前缀：调用方会传入自己的列表，即使后面的层级
    创建失败，也能在 finally 里清掉本次已经建出来的空目录。另一个进程抢先
    创建的同名目录不属于本次调用，失败时不得删除。
    """
    created = created if created is not None else []
    missing: list[Path] = []
    p = path
    while not p.exists():
        missing.append(p)
        if p.parent == p:
            break
        p = p.parent
    for d in reversed(missing):
        try:
            d.mkdir()
        except FileExistsError:
            if not d.is_dir():
                raise
            continue
        created.append(d)
    return created


def remove_created_directories(paths: list[Path]) -> list[tuple[Path, OSError]]:
    """只删除仍为空的本次新建目录；任何并发内容都原样保留。

    从最深一层开始删；某一层删不掉时，父目录一定也删不掉，直接停止，
    避免同一个非空原因在警告里重复多次。
    """
    failures: list[tuple[Path, OSError]] = []
    for p in reversed(paths):
        try:
            p.rmdir()
        except FileNotFoundError:
            continue
        except OSError as exc:
            failures.append((p, exc))
            break
    return failures


def guard_output_path(dst: Path, protected: list[Path]) -> None:
    for p in protected:
        if _same_path(dst, p):
            raise EcompileAbort(
                EXIT_ENV,
                "输出路径不得等于原始/生效 .e：%s。请换一个 .exe/.dll 输出路径，"
                "否则会覆盖源码或破坏同级模块解析" % dst)


def t2e_if_dir(src: Path, tool: str | None, dst: Path,
               source_root: Path) -> tuple[Path, list]:
    """文本目录 → 原始 .e 同级产物。返回 (产物路径, 被还原的输入文件列表)。"""
    if src.is_file():
        return src, []
    if not (src / "代码").is_dir() and not (src / "class").is_dir():
        raise EcompileAbort(EXIT_ENV, "输入既不是 .e 也不是文本目录（应含 代码/ 或 class/）: %s" % src)
    if not tool:
        raise EcompileAbort(EXIT_ENV, "文本目录输入需要 QAQ-ETool。" + etool.NOT_FOUND)
    if not _same_path(dst.parent, source_root):
        raise EcompileAbort(
            EXIT_ENV,
            "内部错误：t2e 产物不在原始 .e 同级目录（%s ≠ %s）" % (dst.parent, source_root))
    if not source_root.is_dir():
        raise EcompileAbort(EXIT_ENV, "原始 .e 所在目录不存在: %s" % source_root)
    if os.path.lexists(dst):
        raise EcompileAbort(EXIT_ENV, "t2e 目标已存在，拒绝覆盖: %s" % dst)
    snap = snapshot_prj(src)
    restored: list = []
    candidate = dst.parent / ("%s.ecompile-%s.e" % (dst.stem, uuid.uuid4().hex))
    if os.path.lexists(candidate):
        raise EcompileAbort(EXIT_ENV, "内部错误：t2e 候选名冲突: %s" % candidate)
    try:
        try:
            r = etool.run(tool, "t2e", src, candidate)
        except SystemExit as exc:
            raise EcompileAbort(EXIT_ENV, "t2e 无法执行: %s" % exc) from exc
        # t2e 成功契约：退出码 0、stdout 有 SUCC、stderr 无 [错误]；
        # rc=2 的“已产出但未验证”同样禁止继续编译。
        if not r.clean or not candidate.is_file():
            detail = "\n  ".join((r.fatal + r.errors)[:5]) or r.tail(300)
            raise EcompileAbort(
                EXIT_ENV,
                "t2e 未干净完成（要求 rc=0、SUCC、无[错误]）: %s\n  %s" % (src, detail))
        # ★ 红线2 门禁：QAQ-ETool 默认宽松组包——绑定不了的语句会写成「未验证代码」，
        #   照常 SUCC 并落盘，只以 [错误] + 退出码 2 提示。不查就是带着坏代码往下走，立即失败。
        pm = ec_guard.parse_error_block(r.stdout, r.stderr, rc=r.rc)
        if pm:
            raise EcompileAbort(EXIT_ENV, "t2e 未能完整转换（红线2 门禁）: %s" % pm)
        # 候选通过全部门禁后才落到最终路径；期间目标被其他进程创建则失败，
        # 不覆盖用户文件，也不留下半成品目标。
        if os.path.lexists(dst):
            raise EcompileAbort(EXIT_ENV, "t2e 期间目标被其他进程创建，拒绝覆盖: %s" % dst)
        try:
            os.rename(candidate, dst)
        except OSError as exc:
            raise EcompileAbort(EXIT_ENV, "t2e 无法落到最终路径 %s: %s" % (dst, exc)) from exc
    finally:
        try:
            if os.path.lexists(candidate):
                candidate.unlink()
        except OSError:
            pass
        restored = restore_prj(snap)
    return dst, restored


def _read_user_cfg(text_dir: Path) -> dict:
    """从文本工程里读「程序信息」（中文布局 配置/ 与英文布局 config/ 都认）。"""
    for rel in ("配置/用户.config.json", "config/user.config.json"):
        p = text_dir / rel
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8-sig"))
            except Exception:                             # noqa: BLE001
                return {}
    return {}


def probe_program_info(src: Path, tool, work: Path) -> dict:
    """读工程「程序信息」：WriteVersion / Name / ReleaseVersion。

    输入是文本目录就直接读；是 .e 就用 QAQ-ETool 拆一次包读回来（大工程约 0.5s，
    相对一次真编译可以忽略）。任何失败都返回 {}，绝不因为「探针」而影响编译。
    """
    if src.is_dir():
        return _read_user_cfg(src)
    if not tool:
        return {}
    probe = work / "probe_text"
    try:
        if probe.exists():
            shutil.rmtree(probe, ignore_errors=True)
        r = etool.run(tool, "e2t", str(src), str(probe), "-level", "2")
    except Exception as exc:                              # noqa: BLE001
        return {"_probeError": "e2t 探针异常: %s" % exc}
    if not r.ok:
        return {"_probeError": "e2t 探针失败: %s" % r.tail()}
    return _read_user_cfg(probe)


def version_resource_gate(dst: Path, args, src: Path, tool, work: Path) -> dict:
    """发布门禁：产物的 Windows 版本资源（RT_VERSION）是否齐全、版本是否对得上。

    背景（2026-10-09 事故）：易语言工程把「程序信息」编译成 RT_VERSION。源码只要在
    QAQ-ETool 的 e2t→t2e 往返里丢过这条信息，产物照样编译成功、照样能跑，但
    Windows「属性→详细信息」**所有字段全空**。只判「产物存在 + 大小 + mtime」的旧判据
    完全看不见，于是「软件信息全空」的成品被当成成功发了出去。
    """
    require = args.require_versioninfo
    info: dict = {}
    if require is None or args.expect_version:
        info = probe_program_info(src, tool, work)
    auto = require is None
    if require is None:
        require = bool(info.get("WriteVersion"))
    if not require and not args.expect_version:
        return {"ok": True, "required": False, "auto": auto,
                "skipped": "未要求（工程「程序信息」的 WriteVersion 不是 true）",
                "writeVersion": bool(info.get("WriteVersion")),
                "projectName": info.get("Name"),
                "releaseVersion": info.get("ReleaseVersion"),
                "probeError": info.get("_probeError")}
    try:
        import pever                                     # noqa: PLC0415
    except Exception as exc:                              # noqa: BLE001
        return {"ok": True, "required": bool(require), "auto": auto,
                "warning": "pever.py 不可用，跳过版本资源校验: %s" % exc}
    chk = pever.check_version_info(dst, args.expect_version, bool(require))
    return {"ok": bool(chk["ok"]), "required": bool(require), "auto": auto,
            "expectVersion": args.expect_version,
            "present": chk.get("present"), "fields": chk.get("fields"),
            "missing": chk.get("missing"), "mismatch": chk.get("mismatch"),
            "warnings": chk.get("warnings"),
            "resourceTypes": chk.get("resourceTypes"), "error": chk.get("error"),
            "writeVersion": bool(info.get("WriteVersion")),
            "projectName": info.get("Name")}


def _first_line(s: str) -> str:
    """取「程序信息」里 Description 的首段：易语言把它写成「描述\\r\\n@备注:\\r\\n备注」。"""
    if not s:
        return ""
    head = str(s).split("@备注:")[0]
    for line in head.replace("\r", "\n").split("\n"):
        if line.strip():
            return line.strip()
    return ""


def stamp_version_info(dst: Path, args, src: Path, tool, work: Path) -> dict:
    """编译成功后补写 Windows 版本资源（RT_VERSION）。

    为什么必须存在这一步（2026-10-09 查实，证据见 SKILL.md §2.2）
    ------------------------------------------------------------
    无头静态编译（elang_addin → FNST_RUN → FN_COMPILE_STATIC）对**免打包/易包**工程
    （产物里嵌了 3.6 MB 的 `E2EE_IDR_DLL`）**一律不写 RT_VERSION**：

    | 产物 | E2EE_IDR_DLL | IDE 编译 | 无头静态编译 |
    |------|--------------|----------|--------------|
    | 未开免打包的工程产物     | 无 | 1.0.0.0 | **1.0.0.0 ✔** |
    | 免打包工程产物 exe 旧版  | 有 | 1.0.0.0 | — |
    | 免打包工程产物 exe ×2   | 有 | —       | **空 ✘** |
    | 免打包工程产物 dll      | 有 | —       | **空 ✘** |

    而且和源码无关：同一份正式 `.e`（含作者另存的存档副本），无论是否经过
    QAQ-ETool 往返、无论 `--kind static/static_exe`、无论中英文布局，无头编译都不带版本
    资源；同一份源码用 IDE 编译就带。所以「改源码」这条路走不通，只能在产物上补写。

    这里走的是 **Windows 官方资源 API**（BeginUpdateResource / UpdateResource /
    EndUpdateResource，资源编辑器同款），产物仍是正常 PE。补写完由
    `version_resource_gate` 复核，过不了照样删候选。
    """
    try:
        import versionize                                 # noqa: PLC0415
    except Exception as exc:                              # noqa: BLE001
        return {"ok": False, "error": "versionize.py 不可用: %s" % exc}

    info = probe_program_info(src, tool, work)
    rel = info.get("ReleaseVersion") or {}
    ver = (args.expect_version
           or ("%s.%s" % (rel.get("Major", 1), rel.get("Minor", 0))))
    try:
        fv = ".".join(str(x) for x in versionize._ver_tuple(ver))
    except SystemExit as exc:
        return {"ok": False, "error": "版本号无法解析: %s" % exc}

    strings = {
        "Comments": args.stamp_comment or "",
        "CompanyName": args.stamp_company or (info.get("Author") or ""),
        "FileDescription": args.stamp_description or _first_line(info.get("Description")),
        "FileVersion": fv,
        "InternalName": dst.stem,
        "LegalCopyright": args.stamp_copyright or (info.get("Copyright") or "").strip(),
        "OriginalFilename": dst.name,
        "ProductName": args.stamp_product_name or (info.get("Name") or dst.stem),
        "ProductVersion": fv,
    }
    blob = versionize.build_version_resource(
        strings, 2052, 1200,
        versionize.VFT_DLL if dst.suffix.lower() == ".dll" else versionize.VFT_APP, fv, fv)
    res = versionize.write_version_resource(dst, blob, 2052)
    res.update({"fileVersion": fv, "strings": {k: v for k, v in strings.items() if v}})
    return res


def main() -> int:
    """统一主流程：所有可预期失败都落到同一份结果，并在 finally 做当前产物清理。"""
    _harden_stdout()
    ap = argparse.ArgumentParser(
        epilog=RED_LINES, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", nargs="?", help="输入 .e 或文本目录")
    ap.add_argument("dst", nargs="?", help="输出 .exe / .dll（--check 时可省略）")
    ap.add_argument("--check", action="store_true",
                    help="语法兜底检查：不要产物，只判源码能否通过编译器的语法/语义静态检查")
    ap.add_argument("--source-e",
                    help="文本工程对应的原始 .e；用于把生效 .e 放回原始源码同级目录，"
                         "保证同级 .ec 模块可解析（.e 输入时禁止使用）")
    ap.add_argument("--direct", action="store_true",
                    help="直接编译输入 .e，跳过 mkcage 的 e2t→t2e 回写。"
                         "文本目录仍会先用 t2e 生成同级 _base.e。")
    ap.add_argument("--guard", help="交付门禁的关键语句清单（ec_guard 格式）。"
                                    "传给 mkcage 做 _ai.e 回读，也用于最终 .ec 的反向抽取验证")
    ap.add_argument("--ecom-validate", action=argparse.BooleanOptionalAction, default=True,
                    help="编译 .ec 后自动跑交付门禁（头 CNWTEPRG + 反向抽取 + --guard 关键语句），"
                         "不过就删掉候选并返回失败。默认开启，--no-ecom-validate 可关")
    ap.add_argument("--fast", action="store_true",
                    help="与 --check 同用：改走官方预编译 FN_PRE_COMPILE（毫秒级）。"
                         "⚠️ 实测它对确定有问题的源码也一律返回成功，**不能单独当通过判据**")
    ap.add_argument("--visible", action="store_true",
                    help="显式显示易语言窗口（等价 --headless off）")
    ap.add_argument("--isolation", choices=["desktop", "job", "none"], default=None,
                    help="进程隔离：desktop=私有隐藏桌面+作业对象（默认，插件的键鼠钩子/窗口碰不到"
                         "用户桌面，且 CPU/内存/进程数有硬上限）；job=只有作业对象（--visible 时自动"
                         "选它）；none=旧行为。也可用环境变量 ELANG_AI_ISOLATION")
    ap.add_argument("--headless", choices=["park", "shide", "hide", "off"],
                    help="显式指定窗口策略。默认 hide（真无头，编译全程不弹窗）；"
                         "hide=隐藏+移出屏幕；shide=同上但主窗口走 SW_HIDE 启动；"
                         "park=只移出屏幕、保持可见；off=显示窗口（排障用，等价 --visible）")
    ap.add_argument("--kind", choices=KINDS, default="static_console",
                    help="静态编译种类（默认 static_console）")
    ap.add_argument("--expect-version",
                    help="发布门禁：要求产物 FileVersion/ProductVersion 等于该版本"
                         "（写 3.1.3 即可，产物里是 3.1.3.0）。给了就强制校验版本资源")
    ap.add_argument("--require-versioninfo", action=argparse.BooleanOptionalAction,
                    default=None,
                    help="要求产物必须带 Windows 版本资源（RT_VERSION），否则判失败并删掉"
                         "候选产物。默认 auto：工程「程序信息」里 WriteVersion=true 就自动"
                         "开启（输入是文本目录直接读配置，是 .e 则拆包探针读回）。"
                         "显式 --require-versioninfo / --no-require-versioninfo 可覆盖")
    ap.add_argument("--stamp-version-info", action="store_true",
                    help="编译成功后，用 Windows 官方资源 API 给产物补写版本资源"
                         "（RT_VERSION），再走 --expect-version 门禁。"
                         "★ 无头静态编译对「免打包/易包」工程（产物里嵌了 E2EE_IDR_DLL）"
                         "一律不产出 RT_VERSION，源码怎么改都没用（2026-10-09 查实）；"
                         "这类工程要出带「软件信息」的正式版，就得加这个开关。"
                         "字段默认取自工程「程序信息」，可用 --stamp-* 覆盖")
    ap.add_argument("--stamp-product-name", help="覆盖补写的「产品名称」")
    ap.add_argument("--stamp-description", help="覆盖补写的「文件说明」")
    ap.add_argument("--stamp-company", help="覆盖补写的「公司名称」")
    ap.add_argument("--stamp-copyright", help="覆盖补写的「版权」")
    ap.add_argument("--stamp-comment", help="覆盖补写的「备注」")
    ap.add_argument("--fne", help="宿主库 elang_addin.fne（默认自动定位套装内副本）")
    ap.add_argument("--home", help="易语言安装目录（默认 ELANG_HOME → 注册表 → 文件关联）")
    ap.add_argument("--etool", help="QAQ-ETool.exe 路径或其所在目录（默认 QAQ_ETOOL → "
                                    "同级技能 qaq-etool-cli/assets → ~/.agents/skills → PATH）")
    ap.add_argument("--echeck", help="流程分支门禁 echeck.py（默认同级技能 elang-ai-coding/scripts "
                                    "→ ~/.agents/skills → ~/.dsh/skills；找不到就不允许编译）")
    ap.add_argument("--timeout", type=float, default=300.0, help="编译等待秒数（默认 300）")
    ap.add_argument("--workdir", help="工作目录（默认临时目录，仅放日志/事件/文本探针；"
                                     "生效 .e 永远放在原始 .e 同级目录）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("-q", "--quiet", action="store_true")
    ap.add_argument("--doctor", action="store_true", help="环境自检")
    args = ap.parse_args()

    if args.doctor:
        return doctor(args)

    result: dict = {
        "ok": False,
        "kind": args.kind,
        "check": True if args.check else None,
        "fast": True if (args.check and args.fast) else None,
        "sourceRoot": None,
        "sourceE": None,
        "generatedArtifacts": [],
    }
    cleanup_warnings: list[str] = []
    generated: list[Path] = []
    created_paths: set[str] = set()
    created_artifact_paths: list[Path] = []

    def remember_created(p: Path) -> None:
        key = _identity(p)
        if key not in created_paths:
            created_paths.add(key)
            created_artifact_paths.append(p)

    dst: Path | None = None
    candidate_dir: Path | None = None
    candidate: Path | None = None
    output_dir: Path | None = None
    created_output_dirs: list[Path] = []
    work: Path | None = None
    rcx_before: set[str] = set()
    old_dst_existed = False
    caught_code: int | None = None

    def add_warning(msg) -> None:
        if msg is None:
            return
        if isinstance(msg, (list, tuple, set)):
            for item in msg:
                add_warning(item)
            return
        text = str(msg).strip()
        if text and text not in cleanup_warnings:
            cleanup_warnings.append(text)

    try:
        if not args.src or (not args.dst and not args.check):
            raise EcompileAbort(
                EXIT_ENV,
                "用法: ecompile.py <输入.e|文本目录> <输出.exe|dll> [--kind …] | "
                "<输入> --check | --doctor")

        src = Path(args.src).resolve()
        if not src.exists():
            raise EcompileAbort(EXIT_ENV, "输入不存在: %s" % src)
        if args.source_e and src.is_file():
            raise EcompileAbort(EXIT_ENV, "--source-e 只能用于文本目录输入，不能与 .e 输入同用")
        if src.is_file() and src.suffix.lower() != ".e":
            raise EcompileAbort(EXIT_ENV, "输入文件必须是 .e: %s" % src)

        try:
            tool = find_etool(args.etool)
        except SystemExit as exc:
            raise EcompileAbort(EXIT_ENV, str(exc)) from exc
        if src.is_dir() and not tool:
            raise EcompileAbort(EXIT_ENV, "文本目录输入需要 QAQ-ETool。" + etool.NOT_FOUND)

        source_root, source_e, source_mode = resolve_source_root(src, args.source_e)
        result["sourceRoot"] = str(source_root)
        result["sourceE"] = str(source_e)
        result["sourceMode"] = source_mode

        mkcage = find_tool("mkcage.py", "elang-debug" + os.sep + "scripts")
        elaunch = find_tool("elaunch.py", "elang-debug" + os.sep + "scripts")
        if args.fne:
            fne = Path(args.fne).expanduser().resolve()
        else:
            fne = find_tool("elang_addin.fne", "elang-debug" + os.sep + "assets")
        elang = find_elang_dir(args.home)
        echeck = find_echeck(args.echeck)

        missing = []
        if not mkcage and not args.direct:
            missing.append("mkcage.py（elang-debug 技能 scripts/）")
        if not elaunch:
            missing.append("elaunch.py（elang-debug 技能 scripts/）")
        if not fne or not Path(fne).is_file():
            missing.append("elang_addin.fne（elang-debug 技能 assets/）")
        if not elang:
            missing.append("易语言安装目录（--home / ELANG_HOME / 注册表）")
        if not echeck:
            missing.append("echeck.py（elang-ai-coding 技能 scripts/，流程分支硬门禁）")
        if missing:
            raise EcompileAbort(EXIT_ENV, "缺少依赖: " + "; ".join(missing))

        dst = Path(args.dst).resolve() if args.dst else None

        # 生效 .e 一律在原始 .e 的同级目录分配；不使用 %TEMP%、不创建源目录。
        reserved = {_identity(source_e)}
        if src.is_file():
            base_e = source_e
        elif source_e.is_file():
            base_e = allocate_artifact(source_e, "base", reserved)
            generated.append(base_e)
        else:
            # 文本工程自己声明了项目内 代码.e，且没有对应的原始文件；允许 t2e
            # 直接生成这个路径，但仍然必须位于项目（原始源码）同级边界内。
            if os.path.normcase(source_e.name) != os.path.normcase("代码.e") or \
                    not _same_path(source_e.parent, source_root):
                raise EcompileAbort(
                    EXIT_ENV,
                    "找不到原始 .e，且文本工程的 Source 不是项目内 代码.e: %s" % source_e)
            base_e = source_e
            generated.append(base_e)

        if args.direct:
            ai_e = base_e
            result["direct"] = True
        else:
            ai_e = allocate_artifact(base_e, "ai", reserved)
            generated.append(ai_e)

        if dst is not None and not args.check:
            guard_output_path(dst, [source_e, base_e, ai_e])
            old_dst_existed = os.path.lexists(dst)

        # 显式 --workdir 只是父目录：每次仍在其中创建唯一子目录，绝不
        # rmtree 用户指定的目录本身，也不让 branch_gate 撞到已有文件。
        try:
            if args.workdir:
                work_parent = Path(args.workdir).resolve()
                work_parent.mkdir(parents=True, exist_ok=True)
                work = Path(tempfile.mkdtemp(prefix="ecompile_", dir=str(work_parent)))
            else:
                work = Path(tempfile.mkdtemp(prefix="ecompile_"))
        except OSError as exc:
            raise EcompileAbort(EXIT_ENV, "无法创建工作目录 %s: %s" %
                                (args.workdir or "<系统临时目录>", exc)) from exc

        # ★ 流程分支硬门禁：只拆文本到 work，绝不把生效 .e 放进临时目录。
        gate_work = work / "branch_gate"
        shutil.rmtree(gate_work, ignore_errors=True)
        gate_work.mkdir(parents=True, exist_ok=True)
        try:
            gate = branch_gate(src, tool, gate_work, echeck)
        except SystemExit as exc:
            raise EcompileAbort(EXIT_COMPILE, str(exc)) from exc
        finally:
            shutil.rmtree(gate_work, ignore_errors=True)
        result["branchGate"] = gate
        if not gate.get("ok"):
            result["error"] = str(gate.get("error") or "流程分支门禁未过（不解决不允许编译）")
            raise EcompileAbort(EXIT_COMPILE, str(result["error"]))

        # 文本目录 → 原始 .e 同级的 _base.e（或项目自带的 代码.e）。
        if src.is_dir():
            base_e, restored = t2e_if_dir(src, tool, base_e, source_root)
            # 只有 t2e_if_dir 成功返回时才认定最终 .e 是本次产物。失败/竞态路径
            # 里若同名文件由其他进程创建，绝不能登记为可清理对象。
            if os.path.lexists(base_e):
                remember_created(base_e)
            if restored:
                result["inputRestored"] = restored
            if not base_e.is_file():
                raise EcompileAbort(EXIT_ENV, "t2e 未产出 .e: %s" % base_e)

        # 默认加壳声明宿主库；--direct 时直接把原始/文本产物交给 elaunch。
        if not args.direct:
            if not base_e.is_file():
                raise EcompileAbort(EXIT_ENV, "加壳输入 .e 不存在: %s" % base_e)
            if os.path.lexists(ai_e):
                raise EcompileAbort(
                    EXIT_ENV,
                    "加壳输出被其他进程抢先创建，拒绝覆盖: %s；请重试" % ai_e)
            mc_cmd = [sys.executable, str(mkcage), str(base_e), str(ai_e),
                      "--fne", str(fne), "--json"]
            if args.guard:
                mc_cmd += ["--guard", args.guard]
            try:
                r = subprocess.run(mc_cmd, capture_output=True)
            except OSError as exc:
                raise EcompileAbort(EXIT_ENV, "无法启动 mkcage: %s" % exc) from exc
            try:
                d = json.loads((r.stdout or b"{}").decode("utf-8", "replace"))
            except ValueError:
                d = {}
            if not isinstance(d, dict) or not d.get("ok") or not ai_e.is_file():
                detail = d.get("error") if isinstance(d, dict) else None
                detail = detail or r.stderr.decode("utf-8", "replace")[-300:]
                raise EcompileAbort(EXIT_ENV, "加壳失败: %s" % detail)
            # 仅在 mkcage 明确报告成功后才登记产物。失败期间若最终路径
            # 被其他进程抢先创建，该文件不属于本次调用，绝不能清理。
            remember_created(ai_e)
            if d.get("guard"):
                result["cageGuard"] = d["guard"]

        # 编译候选必须放在最终输出旁边的唯一目录，保持文件名不变（.ec 内部模块名
        # 校验依赖文件名），直到所有门禁通过后才原子替换最终 dst。
        cmd = [sys.executable, str(elaunch), str(ai_e),
               "--timeout", str(args.timeout), "--fne", str(fne),
               "--home", str(elang), "--json"]
        if args.isolation:
            cmd += ["--isolation", args.isolation]
        if args.visible:
            cmd += ["--headless", "off"]
        elif args.headless:
            cmd += ["--headless", args.headless]
        elif args.isolation in (None, "desktop") and \
                os.environ.get("ELANG_AI_ISOLATION", "desktop").strip().lower() in ("", "desktop"):
            pass
        else:
            cmd += ["--headless", "hide"]

        if args.check:
            if args.fast:
                cmd += ["--check", "--compile", "precompile"]
            else:
                cmd += ["--check", "--compile", args.kind]
        else:
            assert dst is not None
            output_dir = dst.parent
            try:
                # 传入外部列表：即使逐级建目录在中途失败，已建出的空前缀
                # 仍会在 finally 里被清理，不会残留半截输出树。
                ensure_tracked_directories(output_dir, created_output_dirs)
                candidate_dir = Path(tempfile.mkdtemp(
                    prefix=".ecompile_out_", dir=str(output_dir)))
            except OSError as exc:
                raise EcompileAbort(EXIT_ENV, "无法创建输出候选目录 %s: %s" % (output_dir, exc)) from exc
            candidate = candidate_dir / dst.name
            rcx_before = {p.name for p in output_dir.glob("RCX*.tmp")}
            cmd += ["--compile", args.kind, "--expect-out", str(candidate)]

        try:
            r = subprocess.run(cmd, capture_output=True)
        except OSError as exc:
            raise EcompileAbort(EXIT_COMPILE, "无法启动 elaunch: %s" % exc) from exc
        try:
            d = json.loads((r.stdout or b"{}").decode("utf-8", "replace"))
        except ValueError:
            d = {}
        if not isinstance(d, dict) or not d:
            raise EcompileAbort(
                EXIT_COMPILE,
                "elaunch 未返回 JSON（stderr 尾部: %s）" %
                r.stderr.decode("utf-8", "replace")[-400:])

        result["status"] = d.get("status")
        add_warning(d.get("cleanupWarning"))
        result["logFile"] = d.get("logFile")
        result["logUtf8"] = d.get("logUtf8")
        result["errors"] = d.get("errors")
        result["errorTail"] = d.get("errorTail")
        result["dialogBlocked"] = d.get("dialogBlocked")
        result["eventsFile"] = d.get("eventsFile")
        result["eventsTail"] = d.get("eventsTail")
        result["dialogsSeen"] = d.get("dialogsSeen")
        result["precompileOk"] = d.get("precompileOk")
        result["eExitCode"] = d.get("eExitCode")
        result["headless"] = d.get("headless")
        result["isolation"] = d.get("isolation")
        if d.get("ipc") is not None:
            result["ipc"] = d.get("ipc")

        if args.check:
            result["syntaxOk"] = bool(d.get("syntaxOk"))
            result["ok"] = bool(d.get("ok"))
            if not result["ok"]:
                dlg = d.get("dialogBlocked") or {}
                errs = d.get("errors") or []
                if errs:
                    result["error"] = "语法检查未通过：%s" % errs[0]
                elif dlg.get("msg") or dlg.get("title"):
                    result["error"] = ("语法检查未通过，IDE 弹窗报错：%s %s" % (
                        dlg.get("title") or "", dlg.get("msg") or "")).strip()
                elif d.get("status") == "timeout":
                    result["error"] = ("语法检查超时：既没等到保存框也没等到报错，"
                                       "结论未知（**不能当通过**）")
                else:
                    result["error"] = "语法检查未能完成（status=%s）" % d.get("status")
                    if d.get("error"):
                        result["error"] += "：%s" % d["error"]
                raise EcompileAbort(EXIT_COMPILE, str(result["error"]))
        else:
            assert dst is not None and candidate is not None
            if not d.get("ok"):
                dlg = d.get("dialogBlocked") or {}
                if dlg.get("msg") or dlg.get("title"):
                    result["error"] = ("编译被错误弹窗阻断（status=%s）：%s %s" % (
                        d.get("status"), dlg.get("title") or "",
                        dlg.get("msg") or "")).strip()
                else:
                    result["error"] = "编译未产出（status=%s）" % d.get("status")
                if d.get("error"):
                    result["error"] += "：%s" % d["error"]
                raise EcompileAbort(EXIT_COMPILE, str(result["error"]))
            if not candidate.is_file() or candidate.stat().st_size <= 0:
                raise EcompileAbort(EXIT_COMPILE, "编译报告成功但候选产物不存在或为空: %s" % candidate)

            result["ok"] = True
            # 版本资源门禁只在候选上执行；失败只删候选，绝不碰已有 dst。
            if candidate.suffix.lower() in (".exe", ".dll", ".ocx", ".scr", ".cpl"):
                if args.stamp_version_info:
                    st = stamp_version_info(candidate, args, src, tool, work)
                    result["versionInfoStamped"] = st
                    if not st.get("ok"):
                        result["ok"] = False
                        result["error"] = "版本资源补写失败：%s" % st.get("error")
                if result["ok"]:
                    vg = version_resource_gate(candidate, args, src, tool, work)
                    result["versionInfo"] = vg
                    if not vg.get("ok"):
                        reasons = list(vg.get("missing") or []) + list(vg.get("mismatch") or [])
                        result["ok"] = False
                        result["error"] = (
                            "版本资源门禁未过（候选已删除，绝不发布「软件信息全空」的成品）："
                            + "；".join(reasons or [vg.get("error") or "未知原因"])
                            + "。若该工程是免打包/易包工程（产物内嵌 E2EE_IDR_DLL），"
                              "无头编译本来就不写版本资源，请加 --stamp-version-info 补写")

            if result["ok"] and candidate.suffix.lower() == ".ec":
                inner = ec_internal_name(candidate)
                if inner:
                    result["moduleName"] = inner
                    want = dst.stem
                    if inner != want:
                        result["nameMismatch"] = (
                            "产物内部模块名 %r ≠ 文件名 %r。易语言按**文件名**重写模块名："
                            "被宿主引用后，工程里原挂在 %r 下的类/公开命令会全部失联，"
                            "编译期 IDE 会直接崩溃（0xc0000005，无任何报错）。"
                            "请把产物重命名为 %s.ec，或让工程名与目标模块名一致后重编译。"
                            % (inner, want, inner, inner))
                if args.ecom_validate:
                    try:
                        gate = validate_ec(candidate, tool, args.guard, work)
                    except SystemExit as exc:
                        raise EcompileAbort(EXIT_COMPILE, str(exc)) from exc
                    result["gate"] = {k: v for k, v in gate.items() if k != "ok"}
                    if not gate.get("ok"):
                        result["ok"] = False
                        result["error"] = str(gate.get("error") or "易模块交付门禁未过")

            if not result["ok"]:
                try:
                    candidate.unlink()
                    result["candidateDeleted"] = True
                except OSError:
                    result["candidateDeleted"] = False
                    add_warning("未能清理失败候选: %s" % candidate)
                raise EcompileAbort(EXIT_COMPILE, str(result.get("error") or "编译产物门禁未过"))

            # 所有门禁通过后才原子替换；此前 dst 原文件一直保留。
            try:
                os.replace(candidate, dst)
            except OSError as exc:
                raise EcompileAbort(
                    EXIT_COMPILE,
                    "所有门禁通过但无法替换最终产物 %s: %s" % (dst, exc)) from exc
            result["output"] = str(dst)
            result["outputSize"] = dst.stat().st_size
            result["ok"] = True

    except EcompileAbort as exc:
        result["ok"] = False
        result["error"] = str(exc)
        caught_code = exc.code
    except KeyboardInterrupt:
        result["ok"] = False
        result["error"] = "用户中断（KeyboardInterrupt）"
        caught_code = 130
    except SystemExit as exc:
        result["ok"] = False
        result["error"] = str(exc)
        caught_code = EXIT_ENV
    except Exception as exc:                               # noqa: BLE001
        result["ok"] = False
        result["error"] = "未预期错误: %s: %s" % (type(exc).__name__, exc)
        caught_code = EXIT_COMPILE
    finally:
        # 只删本次确实创建过的生效 .e；绝不按通配符删除用户原文件。
        for p in list(generated):
            key = _identity(p)
            if key not in created_paths:
                continue
            try:
                if os.path.lexists(p):
                    p.unlink()
                created_paths.discard(key)
            except OSError as exc:
                add_warning("未能清理本次生效 .e %s: %s" % (p, exc))

        if candidate_dir is not None:
            try:
                shutil.rmtree(candidate_dir, ignore_errors=False)
            except OSError as exc:
                add_warning("未能清理编译候选目录 %s: %s" % (candidate_dir, exc))

        if output_dir is not None and output_dir.is_dir():
            for p in output_dir.glob("RCX*.tmp"):
                if p.name not in rcx_before:
                    try:
                        p.unlink()
                        result.setdefault("tempFilesRemoved", []).append(p.name)
                    except OSError:
                        pass

        if created_output_dirs and not result.get("ok"):
            for p, exc in remove_created_directories(created_output_dirs):
                add_warning("未能清理本次新建的输出目录 %s: %s" % (p, exc))

        keep = bool(result.get("logFile")) and not result.get("ok")
        if work is not None:
            if args.workdir:
                result["workdir"] = str(work)
            elif keep:
                result["workdir"] = str(work)
            else:
                try:
                    shutil.rmtree(work, ignore_errors=False)
                except OSError as exc:
                    add_warning("未能清理工作目录 %s: %s" % (work, exc))
                try:
                    prune_workdirs()
                except Exception as exc:                   # noqa: BLE001
                    add_warning("清理历史工作目录失败: %s" % exc)

        result["generatedArtifacts"] = [str(p) for p in generated]
        result["generatedArtifactsCreated"] = [str(p) for p in created_artifact_paths]
        # 候选目录/文件已由唯一目录隔离清理；保留明确状态供调用方判断。
        if candidate is not None and os.path.lexists(candidate) and not result.get("ok"):
            try:
                candidate.unlink()
                result["candidateDeleted"] = True
            except OSError:
                add_warning("未能清理候选产物: %s" % candidate)
        result["outputPreserved"] = bool(old_dst_existed and not result.get("ok") and dst)
        result["cleanupWarning"] = list(cleanup_warnings)

    if caught_code is None:
        caught_code = EXIT_OK if result.get("ok") else EXIT_COMPILE
    exit_code = caught_code
    result["exitCode"] = exit_code

    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    elif not args.quiet:
        if args.check and result.get("ok"):
            out("语法检查通过：编译器静态检查全过（已取消产物生成）")
        elif result.get("ok"):
            out("编译成功: %s (%d B)" % (result["output"], result["outputSize"]))
            if result.get("nameMismatch"):
                out("  ⚠ %s" % result["nameMismatch"])
        else:
            out(str(result.get("error")))
            for e in (result.get("errors") or []):
                out("  %s" % e)
            dlg = result.get("dialogBlocked") or {}
            if dlg.get("msg"):
                out("  IDE 弹窗: %s %s" % (dlg.get("title") or "", dlg.get("msg")))
            if result.get("logUtf8"):
                out("  完整面板日志（UTF-8 视图）: %s" % result["logUtf8"])
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
