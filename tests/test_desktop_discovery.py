"""Exercise the shared tool resolver with synthetic file systems, never executables."""
import stat
import sys
import unittest
from pathlib import PurePosixPath, PureWindowsPath
from types import SimpleNamespace
from unittest.mock import patch

from aiwb import catalog
from aiwb.base import WorkError


class DesktopDiscovery(unittest.TestCase):
    def filesystem(self, *, windows=True, install=None, drive_type=3):
        files, blocked, executable = set(), set(), set()
        paths, overrides = [], {}
        flags, resolved, probes = {}, {}, []
        flavour = PureWindowsPath if windows else PurePosixPath

        class Path(flavour):
            @classmethod
            def cwd(cls):
                return cls("C:/input" if windows else "/input")

            @classmethod
            def home(cls):
                return cls("C:/profile" if windows else "/profile")

            def resolve(self, strict=False):
                probes.append(("resolve", self))
                if strict and self not in files and self not in directories:
                    raise FileNotFoundError
                return resolved.get(self, self)

            def lstat(self):
                probes.append(("lstat", self))
                if self in blocked:
                    raise PermissionError("synthetic inaccessible file")
                if self in files:
                    mode = stat.S_IFREG
                elif self in directories or any(self in file.parents for file in files):
                    mode = stat.S_IFDIR
                else:
                    raise FileNotFoundError
                return SimpleNamespace(st_mode=mode, st_file_attributes=flags.get(self, 0))

            def is_file(self):
                probes.append(("is_file", self))
                if self in blocked:
                    raise PermissionError("synthetic inaccessible file")
                return self in files

            def is_dir(self):
                return False

            def glob(self, pattern):
                return [p for p in files if p.is_relative_to(self) and p.relative_to(self).match(pattern)]

        wb = Path(install or ("R:/移动工作台" if windows else "/portable"))
        root = wb / ".ai-workbench/capsule"
        directories = {wb, wb / "Apps", wb / "Apps/Desktop", root, *root.parents}
        files.update((wb / ".ai_workbench_root", root / "config.local.json"))
        kernel = SimpleNamespace(GetDriveTypeW=lambda drive: drive_type)
        self.enterContext(patch.dict(sys.modules, ctypes=SimpleNamespace(
            windll=SimpleNamespace(kernel32=kernel))))
        platform = SimpleNamespace(name="nt" if windows else "posix", environ={},
                                   get_exec_path=lambda: paths, X_OK=1,
                                   access=lambda p, mode: p in executable)
        self.enterContext(patch.multiple(catalog, Path=Path, ROOT=root, os=platform))
        self.enterContext(patch.object(catalog, "read_json", return_value={"tools": overrides}))
        for lookup in (catalog.tools, catalog.available):
            lookup.cache_clear()
            self.addCleanup(lookup.cache_clear)
        return SimpleNamespace(root=root, desktop=wb / "Apps/Desktop", files=files, blocked=blocked,
                               executable=executable, paths=paths, overrides=overrides, path=Path,
                               wb=wb, flags=flags, resolved=resolved, probes=probes, dirs=directories)

    def test_relocated_desktop_tools_are_available(self):
        fs = self.filesystem()
        expected = {
            "blender": fs.desktop / "10 Blender/程序/blender.exe",
            "freecad": fs.desktop / "01 FreeCAD/程序/bin/freecadcmd.exe",
            "inkscape": fs.desktop / "08 Inkscape/程序/bin/inkscape.exe",
            "krita": fs.desktop / "07 Krita/程序/bin/krita.exe",
            "natron": fs.desktop / "02 Natron/程序/bin/NatronRenderer.exe",
        }
        fs.files.update(expected.values())
        self.assertEqual(catalog.tools(), expected)
        self.assertEqual(catalog.missing({"requires": ["tool:blender", "tool:java"]}), ["tool:java"])

    def test_local_desktop_precedes_path_and_missing_tool_falls_back(self):
        fs = self.filesystem()
        local = fs.desktop / "10 Blender/程序/blender.exe"
        inkscape = fs.path("C:/tools/inkscape.exe")
        system = fs.path("C:/tools/krita.exe")
        fs.paths.append("C:/tools")
        fs.files.update((local, system, inkscape, fs.path("C:/tools/blender.exe")))
        self.assertEqual(catalog.tools(), {"blender": local, "inkscape": inkscape, "krita": system})

    def test_capsule_ffmpeg_still_wins_over_desktop(self):
        fs = self.filesystem()
        bundled = fs.root / "vendor/imageio_ffmpeg/binaries/ffmpeg-demo.exe"
        fs.files.update((bundled, fs.desktop / "03 Shotcut/程序/ffmpeg.exe"))
        self.assertEqual(catalog.tools()["ffmpeg"], bundled)

    def test_override_disable_and_missing_override_are_final(self):
        fs = self.filesystem()
        explicit = fs.path("X:/custom/blender.exe")
        fs.files.update((explicit, fs.desktop / "10 Blender/程序/blender.exe",
                         fs.desktop / "07 Krita/程序/bin/krita.exe",
                         fs.desktop / "08 Inkscape/程序/bin/inkscape.exe"))
        fs.overrides.update(blender=str(explicit), krita=False, inkscape="X:/absent/inkscape.exe")
        self.assertEqual(catalog.tools(), {"blender": explicit})

    def test_invalid_override_cannot_fall_back_to_desktop(self):
        fs = self.filesystem()
        fs.files.add(fs.desktop / "10 Blender/程序/blender.exe")
        for value in ("", "bin/blender.exe", "C:blender.exe", r"\\server\share\b.exe",
                      "//server/share/b.exe", True):
            with self.subTest(value=value):
                fs.overrides["blender"] = value
                with self.assertRaises(WorkError) as raised:
                    catalog.tools()
                self.assertEqual(raised.exception.code, "invalid_config")

    def test_inaccessible_candidate_does_not_mask_fallback_or_other_tools(self):
        fs = self.filesystem()
        fs.blocked.add(fs.desktop / "10 Blender/程序/blender.exe")
        fs.paths.append("C:/tools")
        fs.files.update((fs.path("C:/tools/blender.exe"), fs.path("C:/tools/java.exe")))
        self.assertEqual(catalog.tools(), {"blender": fs.path("C:/tools/blender.exe"),
                                          "java": fs.path("C:/tools/java.exe")})

    def test_explicit_access_error_is_not_silently_downgraded(self):
        fs = self.filesystem()
        denied = fs.desktop / "10 Blender/程序/blender.exe"
        fs.overrides["blender"] = str(denied)
        fs.blocked.add(denied)
        fs.paths.append("C:/tools")
        fs.files.add(fs.path("C:/tools/blender.exe"))
        with self.assertRaises(PermissionError):
            catalog.tools()

    def test_unrelated_path_error_is_not_suppressed(self):
        fs = self.filesystem()
        fs.paths.append("C:/tools")
        fs.blocked.add(fs.path("C:/tools/java.exe"))
        with self.assertRaises(PermissionError):
            catalog.tools()

    def test_desktop_and_appqa_sdk_paths_coexist(self):
        fs = self.filesystem()
        programs = {
            "aapt2": fs.path("R:/移动工作台/工具 Tools/Android/sdk/build-tools/37.0.0/aapt2.exe"),
            "java": fs.path("C:/Program Files/Microsoft/jdk-17/bin/java.exe"),
            "flutter": fs.path("R:/移动工作台/工具 Tools/Flutter/flutter/bin/flutter.bat"),
            "blender": fs.desktop / "10 Blender/程序/blender.exe",
        }
        fs.files.update(programs.values())
        self.assertEqual(catalog.tools(), programs)
        self.assertEqual(catalog.missing({"requires": ["tool:aapt2", "tool:java"]}), [])

    def test_no_project_relative_or_network_search(self):
        fs = self.filesystem()
        fs.paths.extend(("", ".", "tools", "C:/input", r"\\server\share", "//server/share"))
        fs.files.update((fs.path("C:/input/blender.exe"), fs.path("tools/blender.exe"),
                         fs.path("//server/share/blender.exe"),
                         fs.path("C:/input/Apps/Desktop/10 Blender/程序/blender.exe")))
        self.assertNotIn("blender", catalog.tools())

    def test_posix_requires_executable_path_and_ignores_windows_layout(self):
        fs = self.filesystem(windows=False)
        fs.paths.extend(("/noexec", "/bin"))
        hit = fs.path("/bin/blender")
        win = fs.desktop / "10 Blender/程序/blender.exe"
        fs.files.update((hit, win, fs.path("/noexec/blender"), fs.path("/bin/krita")))
        fs.executable.update((hit, win))
        self.assertEqual(catalog.tools(), {"blender": hit})

    def test_untrusted_marker_cannot_admit_a_sibling_project(self):
        fs = self.filesystem()
        # The marker belongs to a shared parent of an unrelated checkout.
        checkout = fs.wb / "projects/untrusted/capsule"
        fs.files.add(fs.desktop / "10 Blender/程序/blender.exe")
        with patch.object(catalog, "ROOT", checkout):
            self.assertNotIn("blender", catalog.tools())

    def test_missing_install_marker_is_not_authority(self):
        fs = self.filesystem()
        fs.files.discard(fs.wb / ".ai_workbench_root")
        fs.files.add(fs.desktop / "10 Blender/程序/blender.exe")
        with patch.object(catalog, "workbench_root", return_value=fs.wb):
            self.assertNotIn("blender", catalog.tools())

    def test_remote_device_and_relative_roots_are_not_probed_for_desktop(self):
        cases = ((r"\\files\share\wb", 3), (r"\\?\R:\wb", 3), ("Z:/mapped", 4),
                 ("relative", 3), ("R:/", 3), ("R:/tools/../wb", 3))
        for location, kind in cases:
            with self.subTest(location=location):
                fs = self.filesystem(install=location, drive_type=kind)
                app = fs.desktop / "10 Blender/程序/blender.exe"
                fs.files.add(app)
                self.assertNotIn("blender", catalog.tools())
                self.assertFalse(any(p.name == ".ai_workbench_root" or p == fs.wb / "Apps"
                                     or p.is_relative_to(fs.desktop) for _, p in fs.probes))

    def test_no_descent_through_reparse_or_offline_components(self):
        for part in (".", ".ai_workbench_root", "Apps", "Apps/Desktop",
                     "Apps/Desktop/10 Blender", "Apps/Desktop/10 Blender/程序",
                     "Apps/Desktop/10 Blender/程序/blender.exe"):
            for bits in (stat.FILE_ATTRIBUTE_REPARSE_POINT, stat.FILE_ATTRIBUTE_OFFLINE):
                with self.subTest(part=part, attributes=bits):
                    fs = self.filesystem()
                    bad = fs.wb / part
                    app = fs.desktop / "10 Blender/程序/blender.exe"
                    fs.flags[bad] = bits
                    fs.files.add(app)
                    self.assertNotIn("blender", catalog.tools())
                    self.assertNotIn(("is_file", fs.wb / ".ai_workbench_root"), fs.probes)
                    self.assertNotIn(("is_file", app), fs.probes)
                    self.assertNotIn(("resolve", app), fs.probes)
                    if bad in app.parents:
                        self.assertNotIn(("lstat", app), fs.probes)

    def test_resolved_file_cannot_escape_or_switch_targets(self):
        for dest in (r"\\files\share\other.exe", "C:/input/blender.exe",
                     "R:/移动工作台/Apps/Desktop-shadow/blender.exe",
                     "R:/移动工作台/Apps/Desktop/other.exe"):
            with self.subTest(dest=dest):
                fs = self.filesystem()
                app = fs.desktop / "10 Blender/程序/blender.exe"
                fs.files.add(app)
                fs.resolved[app] = fs.path(dest)
                self.assertNotIn("blender", catalog.tools())

    def test_path_error_for_the_same_spelling_is_still_reported(self):
        fs = self.filesystem()
        denied = fs.desktop / "10 Blender/程序/blender.exe"
        fs.blocked.add(denied)
        fs.paths.append(str(denied.parent))
        with self.assertRaises(PermissionError):
            catalog.tools()

    def test_nested_local_install_on_removable_drive_with_adjacent_project(self):
        fs = self.filesystem(install="K:/本地 应用/工具箱", drive_type=2)
        app = fs.desktop / "10 Blender/程序/blender.exe"
        fs.files.update((app, fs.wb / "项目 Projects/blender.exe"))
        self.assertEqual(catalog.tools(), {"blender": app})

    def test_unreadable_marker_does_not_grant_desktop_trust(self):
        fs = self.filesystem()
        fs.blocked.add(fs.wb / ".ai_workbench_root")
        fs.files.update((fs.desktop / "10 Blender/程序/blender.exe", fs.path("C:/sdk/java.exe")))
        fs.paths.append("C:/sdk")
        self.assertEqual(catalog.tools(), {"java": fs.path("C:/sdk/java.exe")})
        self.assertFalse(any(p.is_relative_to(fs.desktop) for _, p in fs.probes))

    def test_install_ancestor_junction_is_not_traversed(self):
        fs = self.filesystem(install="K:/container/本地工作台")
        fs.flags[fs.wb.parent] = stat.FILE_ATTRIBUTE_REPARSE_POINT
        fs.files.add(fs.desktop / "10 Blender/程序/blender.exe")
        self.assertNotIn("blender", catalog.tools())
        self.assertFalse(any(p.is_relative_to(fs.wb) for _, p in fs.probes))

    def test_shallow_checkout_keeps_explicit_and_path_tools(self):
        fs = self.filesystem()
        explicit, system = fs.path("X:/bin/krita.exe"), fs.path("C:/tools/java.exe")
        fs.paths.append("C:/tools")
        fs.overrides["krita"] = str(explicit)
        fs.files.update((explicit, system))
        for folder in ("R:/checkout", "R:/repo/capsule"):
            with self.subTest(folder=folder), patch.object(catalog, "ROOT", fs.path(folder)):
                fs.files.add(fs.path(folder) / "config.local.json")
                catalog.tools.cache_clear()
                self.assertEqual(catalog.tools(), {"krita": explicit, "java": system})
