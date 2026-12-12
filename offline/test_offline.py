"""Tests for the packaging tooling. Standard library only, no network.

    python3 -m unittest discover -s offline -p 'test_*.py'

The workflow's audit job runs this before it builds anything, so a broken config
translator or report renderer fails fast instead of producing a wrong package.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from kartsim_offline import launch, report, resources, util, verify, yamlconf
from kartsim_offline.paths import Layout, layout

ROOT = Path(__file__).resolve().parents[1]


class YamlTest(unittest.TestCase):
    def test_reads_the_shipped_config(self):
        data = yamlconf.load(ROOT / "configs" / "ppo.yaml")
        self.assertEqual(data["map"], "village_R01")
        self.assertIsInstance(data["hours"], float)
        self.assertEqual(data["workers"], "auto")
        self.assertIs(data["finish_aware"], True)
        self.assertIs(data["finish_drift_guard"], False)
        self.assertEqual(data["mode"], "个人")

    def test_nested_map_and_list(self):
        data = yamlconf.loads("a:\n  b: 1\n  c:\n    - x\n    - 两个\n")
        self.assertEqual(data, {"a": {"b": 1, "c": ["x", "两个"]}})

    def test_comments_and_quotes(self):
        data = yamlconf.loads('name: "a # b"   # trailing\ncount: 3\n')
        self.assertEqual(data["name"], "a # b")
        self.assertEqual(data["count"], 3)

    def test_rejects_duplicate_keys(self):
        with self.assertRaises(yamlconf.YamlError):
            yamlconf.loads("a: 1\na: 2\n")

    def test_rejects_tab_indentation(self):
        with self.assertRaises(yamlconf.YamlError):
            yamlconf.loads("a:\n\tb: 1\n")


class LaunchTest(unittest.TestCase):
    SOURCE = (
        'ap.add_argument("--map", default="x")\n'
        'ap.add_argument("--workers", type=int, default=6)\n'
        'ap.add_argument("--resume", action="store_true")\n'
        'ap.add_argument("--finish-aware", action=argparse.BooleanOptionalAction, default=True)\n'
        'ap.add_argument("--mode", choices=race_options.MODES, default="a")\n'
    )

    def options(self):
        return launch.scan_options(self.SOURCE)

    def test_scanner_finds_kind_and_type(self):
        options = self.options()
        self.assertEqual(options["workers"].type, "int")
        self.assertEqual(options["resume"].kind, "switch")
        self.assertEqual(options["finish_aware"].kind, "optional")
        self.assertEqual(options["mode"].key, "mode")

    def test_switches_and_optional_booleans(self):
        plan = launch.build({"resume": False, "finish_aware": False, "map": "m"}, self.options())
        self.assertEqual(sorted(plan.argv), sorted(["--map", "m", "--no-finish-aware"]))

    def test_true_switch_is_emitted(self):
        plan = launch.build({"resume": True, "map": "m"}, self.options())
        self.assertIn("--resume", plan.argv)

    def test_unknown_key_is_an_error(self):
        with self.assertRaises(util.Problem):
            launch.build({"nope": 1}, self.options())

    def test_every_key_of_the_shipped_config_exists_in_train_py(self):
        options = launch.trainer_options(ROOT / "kart-train" / "webclone" / "rl" / "train.py")
        data = yamlconf.load(ROOT / "configs" / "ppo.yaml")
        plan = launch.build(data, options)
        self.assertIn("--map", plan.argv)
        self.assertIn("--engine", plan.argv)


class ReportTest(unittest.TestCase):
    def test_missing_results_are_not_reported_as_success(self):
        rows = report.rows({})
        by_name = {row["component"]: row for row in rows}
        self.assertTrue(by_name["Python Wheels"]["packaged"].startswith(report.NO))
        self.assertEqual(by_name["PPO"]["run"], report.UNKNOWN)
        self.assertEqual(by_name["NVIDIA Driver"]["packaged"], report.NO)
        self.assertEqual(by_name["C++ Native"]["packaged"], report.NO)

    def test_measured_results_turn_into_yes(self):
        results = {
            "python-wheels": {"python": "3.11.13", "torch": "2.9.1+cpu", "numpy": "2.3.4",
                              "wheels": True, "wheel_count": 3},
            "node-runtime": {"version": "v22.20.0"},
            "native": {"elf": True, "ldd_ok": True},
            "offline-test": {"steps": [{"name": name, "status": "pass"} for name in
                                       ("python-venv", "torch-import", "node-runtime", "native-binary",
                                        "env-server-bundle", "train-smoke", "checkpoint-load")]},
        }
        rows = {row["component"]: row for row in report.rows(results)}
        self.assertTrue(rows["PyTorch"]["packaged"].startswith(report.YES))
        self.assertEqual(rows["Python Runtime"]["install"], report.YES)
        self.assertEqual(rows["C++ Native"]["run"], report.YES)

    def test_render_is_markdown(self):
        text = report.build(Path("/nonexistent"))
        self.assertIn("| 组件 | 是否已打包 | 是否离线安装 | 是否离线运行 | 说明 |", text)
        self.assertIn("未验证", text)


class ResourcesTest(unittest.TestCase):
    def test_lfs_pointer_is_recognised(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "DataPack1_00000.rho5"
            path.write_bytes(b"version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 1\n")
            self.assertEqual(resources.pointer_files(Path(folder)), [path.name])

    def test_sha_mismatch_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "real.rho"
            path.write_bytes(b"content")
            manifest = {"files": [{"name": "real.rho", "sha256": "0" * 64}]}
            result = resources.verify(Path(folder), manifest, full=True)
            self.assertEqual(result["wrong"], ["real.rho"])
            good = {"files": [{"name": "real.rho", "sha256": util.sha256_file(path)}]}
            self.assertEqual(resources.verify(Path(folder), good, full=True)["wrong"], [])

    def test_find_packs_accepts_mirror_and_direct(self):
        with tempfile.TemporaryDirectory() as folder:
            packs = Path(folder) / "mirror" / "p3553"
            packs.mkdir(parents=True)
            (packs / "a.rho5").write_bytes(b"x")
            self.assertEqual(resources.find_packs(Path(folder) / "mirror"), packs.resolve())
            self.assertEqual(resources.find_packs(packs), packs.resolve())
            empty = Path(folder) / "empty"
            empty.mkdir()
            with self.assertRaises(util.Problem):
                resources.find_packs(empty)


class SiteLinkTest(unittest.TestCase):
    def test_the_site_link_resolves_into_the_package(self):
        """kart-train/webclone/site -> ../../assets, checked by reading an index through it."""
        import shutil
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "assets" / "__p3553").mkdir(parents=True)
            (root / "assets" / "__p3553" / "resources").write_text("{}", "utf-8")
            (root / "assets" / "__p3553" / "archive-index").write_text("x", "utf-8")
            packs = root / "elsewhere" / "p3553"
            packs.mkdir(parents=True)
            (packs / "a.rho5").write_bytes(b"x")
            layout = Layout(root)
            (layout.webclone).mkdir(parents=True)
            info = resources.link(layout, packs)
            self.assertEqual(info["mode"], "symlink")
            self.assertTrue((layout.site / "__p3553" / "resources").is_file(),
                            "webclone/site must resolve to <package>/assets")
            self.assertTrue((layout.asset_packs / "a.rho5").is_file())


class VerifyTest(unittest.TestCase):
    def test_parse_sums_rejects_garbage(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "SHA256SUMS"
            path.write_text("not a digest  file\n", "utf-8")
            with self.assertRaises(util.Problem):
                verify.parse_sums(path)

    def test_parse_sums(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "SHA256SUMS"
            path.write_text("a" * 64 + "  one.txt\n\n", "utf-8")
            self.assertEqual(verify.parse_sums(path), [("a" * 64, "one.txt")])


class LayoutAndDoctorTest(unittest.TestCase):
    def test_layout_accepts_a_string_root(self):
        with tempfile.TemporaryDirectory() as folder:
            value = layout(folder)
            self.assertIsInstance(value, Layout)
            self.assertEqual(value.root, Path(folder).resolve())
            self.assertEqual(value.venv_python, Path(folder).resolve() / "kart-train" / ".venv" / "bin" / "python")

    def test_disk_usage_and_machine_are_readable(self):
        machine = util.machine()
        self.assertEqual(machine["machine"] if "machine" in machine else machine["arch"], machine["arch"])
        self.assertGreater(util.disk_free_gb(Path("/")), 0)

    def test_build_skip_rules(self):
        from kartsim_offline import build
        self.assertTrue(build._skip(Path("kart-train/webclone/rl/track-img/a.webp")))
        self.assertTrue(build._skip(Path("client/node_modules/x")))
        self.assertTrue(build._skip(Path("kart-train/webclone/site")))
        self.assertFalse(build._skip(Path("kart-train/webclone/rl/train.py")))
        self.assertFalse(build._skip(Path("client/src/physics/kart.ts")))


if __name__ == "__main__":
    unittest.main()
