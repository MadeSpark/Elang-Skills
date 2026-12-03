# -*- coding: utf-8 -*-
"""易语言 .e 放置不变量回归测试。

只测试 tools/ecompile.py、tools/mkcage.py、tools/mkproj.py 的纯函数与失败路径；
全部使用临时目录与 mock，不依赖 QAQ-ETool 或易语言安装。
"""

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import ecompile  # noqa: E402
import mkcage  # noqa: E402
import mkproj  # noqa: E402


def write_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def write_qtprj(path, data, encoding="utf-8"):
    # ecompile 的读取顺序是 UTF-8-SIG -> GBK；UTF-8-SIG 也接受无 BOM 的 UTF-8。
    # 默认不写 BOM，确保测试真的覆盖“合法 UTF-8 不能被 GBK 抢先解码”的回归。
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding=encoding)
    return path


class EcompilePlacementTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()

    def tearDown(self):
        self._tmp.cleanup()

    def make_text_project(self, name, source=None, with_code=True):
        project = self.root / name
        project.mkdir(parents=True, exist_ok=True)
        if with_code:
            (project / "代码").mkdir()
        if source is not None:
            write_qtprj(project / "项目.qtprj", {"Source": source})
        return project

    def test_qtprj_source_infers_original_sibling(self):
        original = write_bytes(self.root / "原.e", b"original-e")
        project = self.make_text_project("原_解包工程", "../原.e")

        source_root, source_e, mode = ecompile.resolve_source_root(project, None)

        self.assertEqual(source_root, self.root)
        self.assertEqual(source_e, original)
        self.assertEqual(mode, "qtprj:项目.qtprj")

    def test_explicit_source_e_wins_without_qtprj(self):
        source_root_dir = self.root / "source-root"
        original = write_bytes(source_root_dir / "App.e", b"original-e")
        project = self.make_text_project("project", None)

        source_root, source_e, mode = ecompile.resolve_source_root(
            project, str(original))

        self.assertEqual(source_root, source_root_dir)
        self.assertEqual(source_e, original)
        self.assertEqual(mode, "explicit-source-e")

    def test_sibling_original_is_inferred_from_unpack_suffix(self):
        original = write_bytes(self.root / "App.e", b"original-e")
        project = self.make_text_project("App_解包工程", None)

        source_root, source_e, mode = ecompile.resolve_source_root(project, None)

        self.assertEqual(source_root, self.root)
        self.assertEqual(source_e, original)
        self.assertEqual(mode, "sibling-unpacked")

    def test_sibling_original_symlink_uses_real_source_directory(self):
        real_dir = self.root / "real-source"
        original = write_bytes(real_dir / "Real.e", b"original-e")
        project = self.make_text_project("Linked_解包工程", None)
        link = self.root / "Linked.e"
        try:
            link.symlink_to(original)
        except (OSError, NotImplementedError) as exc:
            self.skipTest("当前环境无法创建符号链接: %s" % exc)

        source_root, source_e, mode = ecompile.resolve_source_root(project, None)

        self.assertEqual(mode, "sibling-unpacked")
        self.assertEqual(source_e, original)
        self.assertEqual(source_root, real_dir)
        self.assertNotEqual(source_root, link.parent)

    def test_conflicting_qtprj_source_and_sibling_are_rejected(self):
        original = write_bytes(self.root / "App.e", b"original-e")
        other = write_bytes(self.root / "Other.e", b"other-e")
        project = self.make_text_project("App_解包工程", "../Other.e")

        with self.assertRaises(ecompile.EcompileAbort) as ctx:
            ecompile.resolve_source_root(project, None)

        self.assertIn("互相冲突", str(ctx.exception))
        # 失败路径必须 fail closed，不能悄悄二选一。
        self.assertIn("Other.e", str(ctx.exception))
        self.assertIn("App.e", str(ctx.exception))

    def test_missing_source_only_allows_local_code_e(self):
        project = self.make_text_project("project", "代码.e")
        expected = project / "代码.e"

        source_root, source_e, mode = ecompile.resolve_source_root(project, None)

        self.assertEqual(source_root, project)
        self.assertEqual(source_e, expected)
        self.assertEqual(mode, "qtprj:项目.qtprj")
        self.assertFalse(expected.exists())

    def test_local_code_e_does_not_shadow_sibling_original(self):
        original = write_bytes(self.root / "App.e", b"original-e")
        project = self.make_text_project("App_解包工程", "代码.e")
        local_code = write_bytes(project / "代码.e", b"local-code")

        source_root, source_e, mode = ecompile.resolve_source_root(project, None)

        self.assertEqual(mode, "sibling-unpacked")
        self.assertEqual(source_root, self.root)
        self.assertEqual(source_e, original)
        self.assertTrue(local_code.is_file())

    def test_qtprj_utf8_without_bom_is_decoded_before_gbk(self):
        # “代码.e”的 UTF-8 字节也能被 GBK 解码成另一串中文；若 GBK 抢先，
        # Source 会被误读成不存在的模块，因此必须显式锁住 UTF-8 优先。
        project = self.make_text_project("project", None)
        write_qtprj(project / "项目.qtprj", {"Source": "代码.e"})

        source_root, source_e, _mode = ecompile.resolve_source_root(project, None)

        self.assertEqual(source_root, project)
        self.assertEqual(source_e, project / "代码.e")

    def test_qtprj_gbk_without_bom_is_accepted(self):
        project = self.make_text_project("project", None)
        write_qtprj(project / "项目.qtprj", {"Source": "代码.e"}, encoding="gbk")

        source_root, source_e, _mode = ecompile.resolve_source_root(project, None)

        self.assertEqual(source_root, project)
        self.assertEqual(source_e, project / "代码.e")

    def test_missing_external_source_is_rejected(self):
        project = self.make_text_project("project", "Other.e")

        with self.assertRaises(ecompile.EcompileAbort) as ctx:
            ecompile.resolve_source_root(project, None)

        self.assertIn("Source 不存在", str(ctx.exception))
        self.assertIn("Other.e", str(ctx.exception))

    def test_qtprj_without_source_or_sibling_is_rejected(self):
        project = self.make_text_project("project", None)
        write_qtprj(project / "项目.qtprj", {"Other": True})

        with self.assertRaises(ecompile.EcompileAbort) as ctx:
            ecompile.resolve_source_root(project, None)

        self.assertIn("无法确定原始 .e", str(ctx.exception))

    def test_e_input_rejects_source_e(self):
        source_e = write_bytes(self.root / "App.e", b"e")

        with self.assertRaises(ecompile.EcompileAbort) as ctx:
            ecompile.resolve_source_root(source_e, str(self.root / "Other.e"))

        self.assertIn("--source-e 只能用于文本目录输入", str(ctx.exception))

    def test_allocate_artifact_default_names_stay_beside_source(self):
        source_e = write_bytes(self.root / "Demo.e", b"e")
        reserved = {ecompile._identity(source_e)}

        base = ecompile.allocate_artifact(source_e, "base", reserved)
        ai = ecompile.allocate_artifact(base, "ai", reserved)

        self.assertEqual(base, self.root / "Demo_base.e")
        self.assertEqual(ai, self.root / "Demo_base_ai.e")
        self.assertEqual(base.parent, source_e.parent)
        self.assertEqual(ai.parent, source_e.parent)
        self.assertFalse(base.exists())
        self.assertFalse(ai.exists())

    def test_allocate_artifact_conflicts_get_numbered_suffix(self):
        source_e = write_bytes(self.root / "App.e", b"e")
        write_bytes(self.root / "App_base.e", b"old")
        write_bytes(self.root / "App_base_2.e", b"old")
        write_bytes(self.root / "App_base_3_ai.e", b"old")
        reserved = {ecompile._identity(source_e)}

        base = ecompile.allocate_artifact(source_e, "base", reserved)
        ai = ecompile.allocate_artifact(base, "ai", reserved)

        self.assertEqual(base, self.root / "App_base_3.e")
        self.assertEqual(ai, self.root / "App_base_3_ai_2.e")
        self.assertEqual(base.parent, source_e.parent)
        self.assertEqual(ai.parent, source_e.parent)

    def test_created_output_directories_remove_only_new_empty_levels(self):
        existing = self.root / "existing"
        existing.mkdir()
        target = existing / "new-parent" / "output"

        created = ecompile.ensure_tracked_directories(target)

        self.assertEqual(created, [existing / "new-parent", target])
        self.assertTrue(target.is_dir())
        self.assertEqual(ecompile.remove_created_directories(created), [])
        self.assertTrue(existing.is_dir())
        self.assertFalse((existing / "new-parent").exists())

    def test_created_output_directory_with_race_content_is_preserved(self):
        target = self.root / "new-parent" / "output"
        created = ecompile.ensure_tracked_directories(target)
        intruder = write_bytes(target / "other-process.txt", b"keep")

        failures = ecompile.remove_created_directories(created)

        self.assertTrue(failures)
        self.assertTrue(intruder.is_file())
        self.assertEqual(intruder.read_bytes(), b"keep")
        self.assertTrue(target.is_dir())

    def test_guard_output_path_rejects_source_base_and_ai(self):
        source_e = write_bytes(self.root / "App.e", b"source")
        base_e = self.root / "App_base.e"
        ai_e = self.root / "App_base_ai.e"

        for protected in (source_e, base_e, ai_e):
            with self.assertRaises(ecompile.EcompileAbort) as ctx:
                ecompile.guard_output_path(protected, [source_e, base_e, ai_e])
            self.assertIn("不得等于原始/生效 .e", str(ctx.exception))

        # 非冲突输出不应被拒绝。
        ecompile.guard_output_path(self.root / "App.exe", [source_e, base_e, ai_e])


class T2EIfDirTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.source_e = write_bytes(self.root / "App.e", b"source-e")
        self.project = self.root / "App_解包工程"
        (self.project / "代码").mkdir(parents=True)
        self.prj = write_bytes(
            self.project / "项目.qtprj",
            b'{"Source":"../App.e"}',
        )
        self.original_prj = self.prj.read_bytes()

    def tearDown(self):
        self._tmp.cleanup()

    def clean_result(self, rc=0, stdout="SUCC:fake", stderr=""):
        return ecompile.etool.Result(["fake-etool"], rc, stdout, stderr)

    def test_successful_t2e_restores_modified_qtprj(self):
        dst = self.root / "App_base.e"

        targets = []

        def fake_run(tool, mode, src, target, *extra):
            self.assertEqual(mode, "t2e")
            self.assertEqual(Path(src), self.project)
            targets.append(Path(target))
            self.prj.write_bytes(b'{"Source":"changed"}')
            write_bytes(Path(target), b"generated-e")
            return self.clean_result()

        with mock.patch.object(ecompile.etool, "run", side_effect=fake_run):
            result, restored = ecompile.t2e_if_dir(
                self.project, "fake-etool", dst, self.root)

        self.assertEqual(result, dst)
        self.assertEqual(restored, ["项目.qtprj"])
        self.assertEqual(self.prj.read_bytes(), self.original_prj)
        self.assertEqual(dst.parent, self.source_e.parent)
        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0].parent, self.root)
        self.assertNotEqual(targets[0], dst)
        self.assertIn(".ecompile-", targets[0].name)
        self.assertFalse(targets[0].exists())
        self.assertEqual(dst.read_bytes(), b"generated-e")

    def test_target_parent_must_be_source_root(self):
        other = self.root / "other"
        other.mkdir()
        dst = other / "App_base.e"

        def fail_run(*args, **kwargs):
            raise AssertionError("etool.run must not be called for bad target parent")

        with mock.patch.object(ecompile.etool, "run", side_effect=fail_run):
            with self.assertRaises(ecompile.EcompileAbort) as ctx:
                ecompile.t2e_if_dir(
                    self.project, "fake-etool", dst, self.root)

        self.assertIn("不在原始 .e 同级目录", str(ctx.exception))
        self.assertFalse(dst.exists())

    def test_existing_target_is_rejected_before_t2e(self):
        dst = write_bytes(self.root / "App_base.e", b"already-exists")
        before = self.prj.read_bytes()

        def fail_run(*args, **kwargs):
            raise AssertionError("existing target must be rejected before etool.run")

        with mock.patch.object(ecompile.etool, "run", side_effect=fail_run):
            with self.assertRaises(ecompile.EcompileAbort) as ctx:
                ecompile.t2e_if_dir(
                    self.project, "fake-etool", dst, self.root)

        self.assertIn("目标已存在", str(ctx.exception))
        self.assertEqual(self.prj.read_bytes(), before)

    def test_target_created_during_t2e_is_not_overwritten(self):
        dst = self.root / "App_base.e"

        def fake_run(tool, mode, src, target, *extra):
            write_bytes(Path(target), b"generated-e")
            write_bytes(dst, b"racer")
            return self.clean_result()

        with mock.patch.object(ecompile.etool, "run", side_effect=fake_run):
            with self.assertRaises(ecompile.EcompileAbort) as ctx:
                ecompile.t2e_if_dir(
                    self.project, "fake-etool", dst, self.root)

        self.assertIn("期间目标被其他进程创建", str(ctx.exception))
        self.assertEqual(dst.read_bytes(), b"racer")
        self.assertEqual(list(self.root.glob("App_base.ecompile-*.e")), [])

    def test_t2e_rc2_is_failure_and_qtprj_is_restored_in_finally(self):
        dst = self.root / "App_base.e"
        changed = b'{"Source":"changed-by-t2e"}'

        def fake_run(tool, mode, src, target, *extra):
            self.prj.write_bytes(changed)
            write_bytes(Path(target), b"partial-e")
            return self.clean_result(
                rc=2, stdout="SUCC:fake", stderr="[错误] 未验证代码")

        with mock.patch.object(ecompile.etool, "run", side_effect=fake_run):
            with self.assertRaises(ecompile.EcompileAbort) as ctx:
                ecompile.t2e_if_dir(
                    self.project, "fake-etool", dst, self.root)

        self.assertIn("t2e 未干净完成", str(ctx.exception))
        self.assertIn("[错误] 未验证代码", str(ctx.exception))
        self.assertEqual(self.prj.read_bytes(), self.original_prj)
        # 失败时只在同级候选里留下过部分产物，候选必须由本函数清掉；
        # 最终 dst 绝不能出现半成品。
        self.assertFalse(dst.exists())
        self.assertEqual(list(self.root.glob("App_base.ecompile-*.e")), [])

    def test_new_qtprj_created_by_t2e_is_removed_in_finally(self):
        self.prj.unlink()
        dst = self.root / "App_base.e"

        def fake_run(tool, mode, src, target, *extra):
            self.prj.write_bytes(b'{"Source":"new"}')
            write_bytes(Path(target), b"partial-e")
            return self.clean_result(
                rc=2, stdout="SUCC:fake", stderr="[错误] 未验证代码")

        with mock.patch.object(ecompile.etool, "run", side_effect=fake_run):
            with self.assertRaises(ecompile.EcompileAbort):
                ecompile.t2e_if_dir(
                    self.project, "fake-etool", dst, self.root)

        self.assertFalse(self.prj.exists())

    def test_abnormal_qtprj_node_survives_snapshot_restore(self):
        self.prj.unlink()
        abnormal = self.project / "项目.qtprj"
        abnormal.mkdir()
        marker = write_bytes(abnormal / "keep.txt", b"user-data")

        snap = ecompile.snapshot_prj(self.project)
        restored = ecompile.restore_prj(snap)

        self.assertEqual(restored, [])
        self.assertTrue(abnormal.is_dir())
        self.assertEqual(marker.read_bytes(), b"user-data")
        self.assertEqual(snap[abnormal], ("<unreadable>",))

    def test_broken_qtprj_symlink_is_preserved(self):
        self.prj.unlink()
        link = self.project / "项目.qtprj"
        try:
            link.symlink_to(self.root / "missing-project.qtprj")
        except (OSError, NotImplementedError) as exc:
            self.skipTest("当前环境无法创建符号链接: %s" % exc)

        snap = ecompile.snapshot_prj(self.project)
        restored = ecompile.restore_prj(snap)

        self.assertEqual(restored, [])
        self.assertTrue(os.path.lexists(link))
        self.assertFalse(link.resolve().exists())

    def test_e_file_input_bypasses_t2e(self):
        result, restored = ecompile.t2e_if_dir(
            self.source_e, None, self.root / "ignored.e", self.root)
        self.assertEqual(result, self.source_e)
        self.assertEqual(restored, [])


class EcompileMainTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self._tmp.cleanup()

    def test_t2e_race_created_base_e_is_not_cleaned_on_failure(self):
        original_e = write_bytes(self.root / "Foo.e", b"original")
        project = self.root / "Foo_解包工程"
        (project / "代码").mkdir(parents=True)
        echeck = write_bytes(self.root / "echeck.py", b"# fake")
        fne = write_bytes(self.root / "elang_addin.fne", b"fake")
        work_parent = self.root / "work-parent"
        raced = self.root / "Foo_base.e"

        def fake_find_tool(name, *_parts):
            if name == "elang_addin.fne":
                return str(fne)
            return str(self.root / name)

        def fake_t2e(_src, _tool, dst, _source_root):
            # 模拟 t2e 运行期间另一个进程抢先创建最终路径，然后本调用失败。
            Path(dst).write_bytes(b"racer")
            raise ecompile.EcompileAbort(ecompile.EXIT_ENV, "target race")

        buf = io.StringIO()
        argv = [
            "ecompile.py", str(project), "--check", "--direct", "--json",
            "--echeck", str(echeck), "--workdir", str(work_parent),
        ]
        with mock.patch.object(sys, "argv", argv), \
                mock.patch.object(ecompile, "find_etool", return_value="fake-etool"), \
                mock.patch.object(ecompile, "find_tool", side_effect=fake_find_tool), \
                mock.patch.object(ecompile, "find_elang_dir", return_value=self.root), \
                mock.patch.object(ecompile, "find_echeck", return_value=echeck), \
                mock.patch.object(ecompile, "branch_gate", return_value={"ok": True}), \
                mock.patch.object(ecompile, "t2e_if_dir", side_effect=fake_t2e), \
                contextlib.redirect_stdout(buf):
            rc = ecompile.main()

        self.assertEqual(rc, ecompile.EXIT_ENV, buf.getvalue())
        self.assertTrue(original_e.is_file())
        self.assertEqual(raced.read_bytes(), b"racer")
        payload = json.loads(buf.getvalue())
        self.assertFalse(payload["ok"])
        self.assertIn("target race", payload["error"])
        self.assertEqual(payload["generatedArtifactsCreated"], [])
        self.assertTrue(work_parent.is_dir())

    def run_failed_compile_to(self, dst):
        source_e = write_bytes(self.root / "App.e", b"original-e")
        echeck = write_bytes(self.root / "echeck.py", b"# fake")
        fne = write_bytes(self.root / "elang_addin.fne", b"fake")

        def fake_find_tool(name, *_parts):
            if name == "elang_addin.fne":
                return str(fne)
            return str(self.root / name)

        def fake_run(cmd, capture_output):
            self.assertFalse(any(str(part).lower().endswith(".e") and
                                 Path(part).parent == dst.parent
                                 for part in cmd))
            return mock.Mock(
                stdout=json.dumps({
                    "ok": False,
                    "status": "failed",
                    "error": "mock compile failure",
                }).encode("utf-8"),
                stderr=b"")

        argv = [
            "ecompile.py", str(source_e), str(dst), "--direct", "--json",
            "--echeck", str(echeck),
        ]
        buf = io.StringIO()
        with mock.patch.object(sys, "argv", argv),                 mock.patch.object(ecompile, "find_etool", return_value="fake-etool"),                 mock.patch.object(ecompile, "find_tool", side_effect=fake_find_tool),                 mock.patch.object(ecompile, "find_elang_dir", return_value=self.root),                 mock.patch.object(ecompile, "find_echeck", return_value=echeck),                 mock.patch.object(ecompile, "branch_gate", return_value={"ok": True}),                 mock.patch.object(ecompile.subprocess, "run", side_effect=fake_run),                 contextlib.redirect_stdout(buf):
            rc = ecompile.main()

        payload = json.loads(buf.getvalue())
        self.assertEqual(rc, ecompile.EXIT_COMPILE)
        self.assertFalse(payload["ok"])
        self.assertIn("mock compile failure", payload["error"])
        return payload

    def test_failed_compile_removes_directories_created_for_output(self):
        dst = self.root / "new-output" / "nested" / "App.exe"

        self.run_failed_compile_to(dst)

        self.assertFalse((self.root / "new-output").exists())

    def test_failed_compile_preserves_preexisting_output_directory(self):
        output_dir = self.root / "existing-output"
        output_dir.mkdir()
        dst = output_dir / "nested" / "App.exe"

        self.run_failed_compile_to(dst)

        self.assertTrue(output_dir.is_dir())
        self.assertFalse((output_dir / "nested").exists())

    def test_failed_compile_preserves_existing_final_dst(self):
        source_e = write_bytes(self.root / "App.e", b"original-e")
        echeck = write_bytes(self.root / "echeck.py", b"# fake")
        fne = write_bytes(self.root / "elang_addin.fne", b"fake")
        output_dir = self.root / "existing-output"
        output_dir.mkdir()
        dst = write_bytes(output_dir / "App.exe", b"old-executable")
        candidate_seen = []

        def fake_find_tool(name, *_parts):
            if name == "elang_addin.fne":
                return str(fne)
            return str(self.root / name)

        def fake_run(cmd, capture_output):
            candidate = Path(cmd[cmd.index("--expect-out") + 1])
            candidate_seen.append(candidate)
            write_bytes(candidate, b"partial-candidate")
            return mock.Mock(
                stdout=json.dumps({
                    "ok": False,
                    "status": "failed",
                    "error": "mock compile failure",
                }).encode("utf-8"),
                stderr=b"")

        argv = [
            "ecompile.py", str(source_e), str(dst), "--direct", "--json",
            "--echeck", str(echeck),
        ]
        buf = io.StringIO()
        with mock.patch.object(sys, "argv", argv),                 mock.patch.object(ecompile, "find_etool", return_value="fake-etool"),                 mock.patch.object(ecompile, "find_tool", side_effect=fake_find_tool),                 mock.patch.object(ecompile, "find_elang_dir", return_value=self.root),                 mock.patch.object(ecompile, "find_echeck", return_value=echeck),                 mock.patch.object(ecompile, "branch_gate", return_value={"ok": True}),                 mock.patch.object(ecompile.subprocess, "run", side_effect=fake_run),                 contextlib.redirect_stdout(buf):
            rc = ecompile.main()

        payload = json.loads(buf.getvalue())
        self.assertEqual(rc, ecompile.EXIT_COMPILE)
        self.assertEqual(dst.read_bytes(), b"old-executable")
        self.assertTrue(payload["outputPreserved"])
        self.assertFalse(candidate_seen[0].exists())
        self.assertFalse(candidate_seen[0].parent.exists())

    def test_explicit_workdir_gets_unique_child_and_no_effective_e(self):
        source_e = write_bytes(self.root / "App.e", b"original-e")
        echeck = write_bytes(self.root / "echeck.py", b"# fake")
        fne = write_bytes(self.root / "elang_addin.fne", b"fake")
        work_parent = self.root / "work-parent"

        def fake_find_tool(name, *_parts):
            if name == "elang_addin.fne":
                return str(fne)
            return str(self.root / name)

        def fake_run(cmd, capture_output):
            return mock.Mock(
                stdout=json.dumps({
                    "ok": True,
                    "syntaxOk": True,
                    "status": "saved",
                }).encode("utf-8"),
                stderr=b"")

        argv = [
            "ecompile.py", str(source_e), "--check", "--direct", "--json",
            "--echeck", str(echeck), "--workdir", str(work_parent),
        ]
        buf = io.StringIO()
        with mock.patch.object(sys, "argv", argv),                 mock.patch.object(ecompile, "find_etool", return_value="fake-etool"),                 mock.patch.object(ecompile, "find_tool", side_effect=fake_find_tool),                 mock.patch.object(ecompile, "find_elang_dir", return_value=self.root),                 mock.patch.object(ecompile, "find_echeck", return_value=echeck),                 mock.patch.object(ecompile, "branch_gate", return_value={"ok": True}),                 mock.patch.object(ecompile.subprocess, "run", side_effect=fake_run),                 contextlib.redirect_stdout(buf):
            rc = ecompile.main()

        payload = json.loads(buf.getvalue())
        self.assertEqual(rc, ecompile.EXIT_OK, payload)
        work = Path(payload["workdir"])
        self.assertEqual(work.parent, work_parent.resolve())
        self.assertNotEqual(work, work_parent.resolve())
        self.assertEqual(list(work.glob("*.e")), [])
        self.assertEqual(list(work.rglob("*.e")), [])


class MkcagePlacementTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()

    def tearDown(self):
        self._tmp.cleanup()

    def test_default_ai_suffix_and_conflict_suffix(self):
        source_e = write_bytes(self.root / "Demo.e", b"source")

        first = mkcage.resolve_output_e(str(source_e))
        self.assertEqual(Path(first), self.root / "Demo_ai.e")

        write_bytes(self.root / "Demo_ai.e", b"old")
        write_bytes(self.root / "Demo_ai_2.e", b"old")
        third = mkcage.resolve_output_e(str(source_e))
        self.assertEqual(Path(third), self.root / "Demo_ai_3.e")
        self.assertEqual(Path(third).parent, source_e.parent)

    def test_symlinked_input_resolves_output_beside_real_source(self):
        real_dir = self.root / "real-source"
        original = write_bytes(real_dir / "Real.e", b"source")
        link = self.root / "Linked.e"
        try:
            link.symlink_to(original)
        except (OSError, NotImplementedError) as exc:
            self.skipTest("当前环境无法创建符号链接: %s" % exc)

        resolved = mkcage.resolve_input_e(str(link))
        output = mkcage.resolve_output_e(str(link))

        self.assertEqual(Path(resolved), original)
        self.assertEqual(Path(output), real_dir / "Real_ai.e")
        self.assertEqual(Path(output).parent, original.parent)

    def test_explicit_cross_directory_is_rejected_and_parent_not_created(self):
        source_e = write_bytes(self.root / "App.e", b"source")
        missing_parent = self.root / "missing-parent"
        out = missing_parent / "App_ai.e"

        with self.assertRaises(SystemExit) as ctx:
            mkcage.resolve_output_e(str(source_e), str(out))

        self.assertIn("同一目录", str(ctx.exception))
        self.assertFalse(missing_parent.exists())

    def test_explicit_existing_output_is_rejected(self):
        source_e = write_bytes(self.root / "App.e", b"source")
        out = write_bytes(self.root / "App_ai.e", b"exists")

        with self.assertRaises(SystemExit) as ctx:
            mkcage.resolve_output_e(str(source_e), str(out))

        self.assertIn("已存在", str(ctx.exception))

    def test_explicit_output_equal_to_input_is_rejected(self):
        source_e = write_bytes(self.root / "App.e", b"source")
        # Windows 大小写不敏感；这里故意用不同大小写验证真实路径比较。
        out = self.root / "app.e"

        with self.assertRaises(SystemExit) as ctx:
            mkcage.resolve_output_e(str(source_e), str(out))

        self.assertIn("不得等于输入", str(ctx.exception))

    def test_non_e_input_and_output_are_rejected(self):
        source_txt = write_bytes(self.root / "App.txt", b"not-e")
        with self.assertRaises(SystemExit) as ctx:
            mkcage.resolve_output_e(str(source_txt))
        self.assertIn("输入必须是 .e", str(ctx.exception))

        source_e = write_bytes(self.root / "App.e", b"source")
        with self.assertRaises(SystemExit) as ctx:
            mkcage.resolve_output_e(str(source_e), str(self.root / "App.exe"))
        self.assertIn("加壳产物必须是 .e", str(ctx.exception))

    def test_mkcage_flow_writes_output_beside_input_and_never_in_temp(self):
        source_e = write_bytes(self.root / "App.e", b"original-e")
        out_e = self.root / "App_ai.e"
        fake_tool = "fake-etool"
        controlled_tmp = self.root / "mkcage-internal"
        controlled_tmp.mkdir()
        libinfo = {
            "key": "elang_addin",
            "guid": "7a1e4f22c3b0499e8d6a0011223344fe",
            "name": "AI调试宿主",
            "major": 1,
            "minor": 0,
            "src": "mock",
        }

        def fake_run(tool, mode, src, dst, *extra):
            self.assertEqual(tool, fake_tool)
            if mode == "e2t":
                text_dir = Path(dst)
                (text_dir / "class").mkdir(parents=True, exist_ok=True)
                (text_dir / "config").mkdir(parents=True, exist_ok=True)
                (text_dir / "config" / "lib.config.json").write_text(
                    "[]", encoding="utf-8")
                return mkcage.etool.Result(
                    [tool, mode, str(src), str(dst)], 0,
                    "SUCC:" + str(dst), "")
            if mode == "t2e":
                Path(dst).write_bytes(b"original-e elang_addin")
                return mkcage.etool.Result(
                    [tool, mode, str(src), str(dst)], 0,
                    "SUCC:" + str(dst), "")
            raise AssertionError("unexpected etool mode: %s" % mode)

        with mock.patch.object(mkcage.etool, "require", return_value=fake_tool), \
                mock.patch.object(mkcage, "dump_libinfo", return_value=libinfo), \
                mock.patch.object(mkcage.etool, "run", side_effect=fake_run), \
                mock.patch.object(
                    mkcage.tempfile, "mkdtemp",
                    return_value=str(controlled_tmp)):

            result = mkcage.mkcage(
                str(source_e), str(out_e), fne="missing.fne", quiet=True)

        self.assertTrue(result["ok"])
        self.assertEqual(Path(result["input"]), source_e)
        self.assertEqual(Path(result["output"]), out_e)
        self.assertEqual(out_e.parent, source_e.parent)
        self.assertTrue(out_e.is_file())
        self.assertEqual(source_e.read_bytes(), b"original-e")
        # 内部工作目录被清理，且从未把生效 .e 放进临时目录。
        self.assertFalse(controlled_tmp.exists())
        self.assertFalse(list(self.root.glob("*.e.tmp")))

    def test_guard_failure_preserves_race_created_final_and_cleans_candidate(self):
        source_e = write_bytes(self.root / "App.e", b"original-e")
        out_e = self.root / "App_ai.e"
        fake_tool = "fake-etool"
        controlled_tmp = self.root / "mkcage-internal"
        controlled_tmp.mkdir()
        libinfo = {
            "key": "elang_addin",
            "guid": "7a1e4f22c3b0499e8d6a0011223344fe",
            "name": "AI调试宿主",
            "major": 1,
            "minor": 0,
            "src": "mock",
        }

        def fake_run(tool, mode, src, dst, *extra):
            self.assertEqual(tool, fake_tool)
            if mode == "e2t":
                text_dir = Path(dst)
                (text_dir / "class").mkdir(parents=True, exist_ok=True)
                (text_dir / "config").mkdir(parents=True, exist_ok=True)
                (text_dir / "config" / "lib.config.json").write_text(
                    "[]", encoding="utf-8")
                return mkcage.etool.Result(
                    [tool, mode, str(src), str(dst)], 0,
                    "SUCC:" + str(dst), "")
            if mode == "t2e":
                Path(dst).write_bytes(b"original-e elang_addin")
                # 模拟 t2e 运行期间另一个进程抢先创建最终路径。
                out_e.write_bytes(b"user-final")
                return mkcage.etool.Result(
                    [tool, mode, str(src), str(dst)], 0,
                    "SUCC:" + str(dst), "")
            raise AssertionError("unexpected etool mode: %s" % mode)

        with mock.patch.object(mkcage.etool, "require", return_value=fake_tool), \
                mock.patch.object(mkcage, "dump_libinfo", return_value=libinfo), \
                mock.patch.object(mkcage.etool, "run", side_effect=fake_run), \
                mock.patch.object(
                    mkcage.tempfile, "mkdtemp",
                    return_value=str(controlled_tmp)), \
                mock.patch.object(
                    mkcage.ec_guard, "check_text_dir",
                    return_value=["缺少关键语句"]):
            with self.assertRaises(SystemExit) as ctx:
                mkcage.mkcage(
                    str(source_e), str(out_e), fne="missing.fne",
                    quiet=True, guard="guard.txt")

        self.assertIn("加壳验收未通过", str(ctx.exception))
        self.assertIn("缺少关键语句", str(ctx.exception))
        self.assertEqual(out_e.read_bytes(), b"user-final")
        self.assertEqual(list(self.root.glob("App_ai.mkcage-*.e")), [])
        self.assertFalse(controlled_tmp.exists())

    def test_main_unexpected_exception_is_structured_json(self):
        source_e = write_bytes(self.root / "App.e", b"source")
        buf = io.StringIO()
        with mock.patch.object(sys, "argv", [
                    "mkcage.py", str(source_e), "--json"]), \
                mock.patch.object(mkcage, "mkcage",
                                  side_effect=RuntimeError("boom")), \
                contextlib.redirect_stdout(buf):
            rc = mkcage.main()

        self.assertEqual(rc, 1)
        payload = json.loads(buf.getvalue())
        self.assertFalse(payload["ok"])
        self.assertIn("RuntimeError: boom", payload["error"])


class MkprojSourceGuardTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self._tmp.cleanup()

    def write_prj(self, data):
        path = self.root / mkproj.PRJ_NAME
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="gbk")
        return path

    def test_missing_qtprj_or_missing_source_is_safe(self):
        self.assertIsNone(mkproj.unsafe_project_source(str(self.root)))
        self.write_prj({"Other": True})
        self.assertIsNone(mkproj.unsafe_project_source(str(self.root)))

    def test_local_code_e_is_safe(self):
        self.write_prj({"Source": "代码.e"})
        self.assertIsNone(mkproj.unsafe_project_source(str(self.root)))

    def test_cross_directory_relative_source_is_rejected(self):
        self.write_prj({"Source": "..\\代码.e"})
        unsafe = mkproj.unsafe_project_source(str(self.root))
        self.assertIsNotNone(unsafe)
        self.assertIn("不是项目内的 代码.e", unsafe)

    def test_absolute_source_is_rejected(self):
        absolute = str(self.root / "other.e")
        self.write_prj({"Source": absolute})
        unsafe = mkproj.unsafe_project_source(str(self.root))
        self.assertIsNotNone(unsafe)
        self.assertIn("不是项目内的 代码.e", unsafe)

    def test_other_local_filename_is_rejected(self):
        self.write_prj({"Source": "其他.e"})
        unsafe = mkproj.unsafe_project_source(str(self.root))
        self.assertIsNotNone(unsafe)
        self.assertIn("不是项目内的 代码.e", unsafe)

    def test_invalid_source_type_is_rejected(self):
        self.write_prj({"Source": 123})
        unsafe = mkproj.unsafe_project_source(str(self.root))
        self.assertIsNotNone(unsafe)
        self.assertIn("不是非空字符串", unsafe)

    def test_utf8_without_bom_is_decoded_before_gbk(self):
        path = self.root / mkproj.PRJ_NAME
        path.write_text(json.dumps({"Source": "代码.e"}, ensure_ascii=False),
                        encoding="utf-8")
        self.assertIsNone(mkproj.unsafe_project_source(str(self.root)))
        self.assertEqual(mkproj.read_prj_strict(path)["Source"], "代码.e")

    def test_gbk_without_bom_is_accepted(self):
        self.write_prj({"Source": "代码.e"})
        self.assertIsNone(mkproj.unsafe_project_source(str(self.root)))

    def test_atomic_write_preserves_unknown_keys_and_leaves_no_candidate(self):
        self.write_prj({"Source": "代码.e", "Unknown": {"keep": True}})
        with contextlib.redirect_stdout(io.StringIO()):
            count = mkproj.write_prj(str(self.root))

        path = self.root / mkproj.PRJ_NAME
        data = json.loads(path.read_bytes().decode("gbk"))
        self.assertGreaterEqual(count, 2)
        self.assertEqual(data["Source"], "代码.e")
        self.assertEqual(data["Unknown"], {"keep": True})
        self.assertEqual(list(self.root.glob("." + mkproj.PRJ_NAME + ".mkproj-*.tmp")), [])

    def test_abnormal_project_node_is_rejected_and_preserved(self):
        path = self.root / mkproj.PRJ_NAME
        path.mkdir()
        unsafe = mkproj.unsafe_project_source(str(self.root))
        self.assertIsNotNone(unsafe)
        self.assertIn("不是普通文件", unsafe)
        with self.assertRaises(ValueError):
            mkproj.write_prj(str(self.root))
        self.assertTrue(path.is_dir())

    def test_project_file_symlink_is_rejected_and_target_untouched(self):
        target = self.root / "outside.qtprj"
        target.write_text(json.dumps({"Source": "代码.e"}), encoding="gbk")
        link = self.root / mkproj.PRJ_NAME
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError) as exc:
            self.skipTest("当前环境无法创建符号链接: %s" % exc)

        unsafe = mkproj.unsafe_project_source(str(self.root))
        self.assertIsNotNone(unsafe)
        self.assertIn("符号链接", unsafe)
        with self.assertRaises(ValueError):
            mkproj.write_prj(str(self.root))
        self.assertEqual(json.loads(target.read_bytes().decode("gbk")), {"Source": "代码.e"})


class MkprojMainTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self._tmp.cleanup()

    def fake_argv(self):
        return ["mkproj.py", str(self.root)]

    def prepare_text_project(self):
        code = self.root / "代码"
        code.mkdir()
        (code / "程序集1.static.e.txt").write_text(
            ".版本 2\n\n.程序集 程序集1\n", encoding="utf-8")
        (code / "排序.list.txt").write_text("程序集1\n", encoding="utf-8")

    def test_existing_code_e_is_rejected_without_any_etool_call(self):
        old = write_bytes(self.root / "代码.e", b"user-code")
        with mock.patch.object(mkproj.etool, "find") as find, \
                mock.patch.object(mkproj.etool, "run") as run, \
                mock.patch.object(sys, "argv", self.fake_argv()), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = mkproj.main()

        self.assertEqual(rc, 1)
        self.assertEqual(old.read_bytes(), b"user-code")
        find.assert_not_called()
        run.assert_not_called()

    def test_abnormal_qtprj_fails_before_any_etool_call(self):
        (self.root / mkproj.PRJ_NAME).mkdir()
        with mock.patch.object(mkproj.etool, "find") as find, \
                mock.patch.object(mkproj.etool, "run") as run, \
                mock.patch.object(sys, "argv", self.fake_argv()), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = mkproj.main()

        self.assertEqual(rc, 1)
        find.assert_not_called()
        run.assert_not_called()

    def test_successful_t2e_uses_sibling_candidate_then_renames(self):
        self.prepare_text_project()
        fake_tool = "fake-etool"
        targets = []

        def fake_run(tool, mode, src, dst, *extra):
            self.assertEqual((tool, mode), (fake_tool, "t2e"))
            self.assertEqual(Path(src), self.root)
            target = Path(dst)
            targets.append(target)
            target.write_bytes(b"generated-e")
            return mkproj.etool.Result(
                [tool, mode, str(src), str(dst)], 0,
                "SUCC:" + str(dst), "")

        buf = io.StringIO()
        with mock.patch.object(mkproj.etool, "find", return_value=fake_tool), \
                mock.patch.object(mkproj.etool, "run", side_effect=fake_run), \
                mock.patch.object(mkproj, "build_libs", return_value=[]), \
                mock.patch.object(sys, "argv", self.fake_argv()), \
                contextlib.redirect_stdout(buf):
            rc = mkproj.main()

        self.assertEqual(rc, 0, buf.getvalue())
        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0].parent, self.root)
        self.assertNotEqual(targets[0], self.root / "代码.e")
        self.assertIn(".mkproj-", targets[0].name)
        self.assertFalse(targets[0].exists())
        self.assertEqual((self.root / "代码.e").read_bytes(), b"generated-e")

    def test_exception_during_t2e_removes_partial_candidate(self):
        self.prepare_text_project()
        fake_tool = "fake-etool"

        def fake_run(tool, mode, src, dst, *extra):
            Path(dst).write_bytes(b"partial")
            raise RuntimeError("t2e exploded")

        buf = io.StringIO()
        with mock.patch.object(mkproj.etool, "find", return_value=fake_tool), \
                mock.patch.object(mkproj.etool, "run", side_effect=fake_run), \
                mock.patch.object(mkproj, "build_libs", return_value=[]), \
                mock.patch.object(sys, "argv", self.fake_argv()), \
                contextlib.redirect_stdout(buf):
            with self.assertRaises(RuntimeError):
                mkproj.main()

        self.assertEqual(list(self.root.glob("代码.mkproj-*.e")), [])
        self.assertFalse((self.root / "代码.e").exists())


class SkillPlacementDocsTests(unittest.TestCase):
    INVARIANT = (
        "任何涉及打开、编译、拆包、回写、往返或调试 `.e` 的操作，"
        "必须保持模块解析相对于原始源 `.e` 所在目录。任何生效的 `.e` "
        "禁止静默放入隔离的 `%TEMP%` 或任何会破坏同级 `.ec` 解析的位置；"
        "否则会出现 **找不到模块**。"
    )

    def read_doc(self, relative):
        path = REPO_ROOT / relative
        self.assertTrue(path.is_file(), "缺少文档: %s" % path)
        return path.read_text(encoding="utf-8-sig")

    def test_every_skill_declares_the_module_resolution_invariant(self):
        skill_files = sorted((REPO_ROOT / "Releases" / "Elang-AiTools" / "skills").glob("*/SKILL.md"))
        self.assertGreaterEqual(len(skill_files), 4)
        for path in skill_files:
            text = path.read_text(encoding="utf-8-sig")
            with self.subTest(skill=path.parent.name):
                self.assertIn(self.INVARIANT, text)
                self.assertIn(r"C:\a\源码_解包工程", text)
                self.assertIn(r"C:\a\源码.e", text)

    def test_core_docs_declare_the_module_resolution_invariant(self):
        docs = [
            "README.md",
            "docs/易语言文本格式规范.md",
            "Releases/Elang-AiTools/使用说明.md",
            "Releases/Elang-AiTools/skills/elang-ai-coding/references/易语言文本格式规范.md",
            "Releases/Elang-AiTools/skills/elang-debug/references/加壳流程.md",
        ]
        for relative in docs:
            with self.subTest(doc=relative):
                self.assertIn(self.INVARIANT, self.read_doc(relative))

    def test_docs_do_not_send_effective_e_to_a_temporary_directory(self):
        docs = [
            "README.md",
            "docs/易语言文本格式规范.md",
            "Releases/Elang-AiTools/使用说明.md",
        ]
        docs += [
            str(p.relative_to(REPO_ROOT)).replace("\\", "/")
            for p in sorted((REPO_ROOT / "Releases" / "Elang-AiTools" / "skills").glob("*/SKILL.md"))
        ]
        dangerous = re.compile(
            r"(?:%TEMP%|临时目录).{0,160}(?:生效|回写|组包|t2e|编译|调试).{0,100}\.e(?!\w)"
            r"|(?:生效|回写|组包|t2e|编译|调试).{0,160}\.e(?!\w).{0,100}(?:%TEMP%|临时目录)",
            re.IGNORECASE)
        allowed = ("禁止", "不得", "不放", "不把", "只允许", "只放", "只能", "不可", "不写", "不行", "只读")
        violations = []
        for relative in docs:
            for lineno, line in enumerate(self.read_doc(relative).splitlines(), 1):
                if dangerous.search(line) and not any(word in line for word in allowed):
                    violations.append("%s:%d: %s" % (relative, lineno, line.strip()))
        self.assertEqual(violations, [], "发现把生效 .e 导向临时目录的文档：\n" + "\n".join(violations))


class RealSampleTests(unittest.TestCase):
    def test_sample_e_source_root_and_sibling_ec(self):
        sample = os.environ.get("ELANG_SAMPLE_E")
        if not sample:
            raise unittest.SkipTest("未设置 ELANG_SAMPLE_E，跳过真实样例测试")

        sample_e = Path(sample).expanduser().resolve()
        self.assertTrue(sample_e.is_file(), "ELANG_SAMPLE_E 不是文件: %s" % sample_e)
        self.assertEqual(sample_e.suffix.lower(), ".e")
        before_e_files = {str(p.resolve()) for p in sample_e.parent.glob("*.e")}

        source_root, source_e, mode = ecompile.resolve_source_root(sample_e, None)
        self.assertEqual(source_root, sample_e.parent)
        self.assertEqual(source_e, sample_e)
        self.assertEqual(mode, "input-e")

        after_e_files = {str(p.resolve()) for p in sample_e.parent.glob("*.e")}
        self.assertEqual(before_e_files, after_e_files)

        sibling_ec = sample_e.with_suffix(".ec")
        self.assertTrue(
            sibling_ec.is_file(),
            "真实样例缺少同级 .ec: %s" % sibling_ec)
        self.assertEqual(sibling_ec.parent, source_root)
        internal_name = ecompile.ec_internal_name(sibling_ec)
        self.assertIsNotNone(internal_name)
        self.assertTrue(internal_name)


if __name__ == "__main__":
    unittest.main()
