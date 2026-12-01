"""Exercise installed-package selection without downloading dependencies."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
CMAKE = os.environ.get("CMAKE_COMMAND", "cmake")


class SystemPackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="gr-deps-system-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.build = self.root / "build"
        self.packages = self.root / "packages"
        self.prefix = self.root / "install"
        self.package("magic_enum", "magic_enum::magic_enum", "0.9.5")

    def package(self, name, target, version, body=None):
        directory = self.packages / "lib" / "cmake" / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{name}Config.cmake").write_text(
            body if body is not None else f"add_library({target} INTERFACE IMPORTED)\n")
        (directory / f"{name}ConfigVersion.cmake").write_text(
            f'set(PACKAGE_VERSION "{version}")\n'
            'if(PACKAGE_VERSION VERSION_LESS PACKAGE_FIND_VERSION)\n'
            '  set(PACKAGE_VERSION_COMPATIBLE FALSE)\n'
            'else()\n'
            '  set(PACKAGE_VERSION_COMPATIBLE TRUE)\n'
            'endif()\n')

    def configure(self, *args):
        result = subprocess.run(
            [CMAKE, "-S", str(SOURCE), "-B", str(self.build), "-G", "Ninja",
             f"-DCMAKE_INSTALL_PREFIX={self.prefix}",
             f"-DCMAKE_PREFIX_PATH={self.packages}",
             "-DTARGET_GR_CORE=OFF", "-DENABLE_PYTHON3=OFF",
             "-DENABLE_MAGIC_ENUM=ON", *args],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        return result.stdout

    def assert_provider(self, output, name, installed):
        provider = "using installed package" if installed else "building pinned source"
        self.assertIn(f"gr-deps {name}: {provider}", output)
        # A reused package must have no download/build commands in the generated graph.
        self.assertEqual(f"{name}-stamp/{name}-download" in
                         (self.build / "build.ninja").read_text(), not installed)

    def test_default_builds_source_even_when_installed(self):
        self.assert_provider(self.configure(), "magic-enum", False)
        self.assertFalse((self.build / "system-packages").exists())

    def test_installed_package_builds_without_downloads(self):
        self.assert_provider(self.configure("-DGR_DEPS_PREFER_SYSTEM_PACKAGES=ON"),
                             "magic-enum", True)
        result = subprocess.run([CMAKE, "--build", str(self.build)], text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_missing_package_falls_back(self):
        output = self.configure("-DGR_DEPS_PREFER_SYSTEM_PACKAGES=ON",
                                "-DGR_DEPS_EXTRA_CMAKE_ARGS=-DCMAKE_DISABLE_FIND_PACKAGE_magic_enum=ON")
        self.assert_provider(output, "magic-enum", False)

    def test_old_package_falls_back(self):
        self.package("magic_enum", "magic_enum::magic_enum", "0.8.0")
        self.assert_provider(self.configure("-DGR_DEPS_PREFER_SYSTEM_PACKAGES=ON"),
                             "magic-enum", False)

    def test_missing_target_falls_back(self):
        self.package("magic_enum", "wrong_target", "0.9.5")
        self.assert_provider(self.configure("-DGR_DEPS_PREFER_SYSTEM_PACKAGES=ON"),
                             "magic-enum", False)

    def test_broken_transitive_dependency_falls_back(self):
        self.package("magic_enum", "magic_enum::magic_enum", "0.9.5",
                     "include(CMakeFindDependencyMacro)\nfind_dependency(GRDepsMissingPackage CONFIG REQUIRED)\n")
        self.assert_provider(self.configure("-DGR_DEPS_PREFER_SYSTEM_PACKAGES=ON"),
                             "magic-enum", False)
        self.assertIn("GRDepsMissingPackage", (self.build / "system-packages" /
                                               "magic-enum" / "configure.log").read_text())

    def test_reconfigure_preserves_selection_and_rechecks_package(self):
        self.assert_provider(self.configure("-DGR_DEPS_PREFER_SYSTEM_PACKAGES=ON"),
                             "magic-enum", True)
        self.assert_provider(self.configure("-DGR_DEPS_PREFER_SYSTEM_PACKAGES=OFF"),
                             "magic-enum", False)
        self.assert_provider(self.configure("-DGR_DEPS_PREFER_SYSTEM_PACKAGES=ON"),
                             "magic-enum", True)
        self.package("magic_enum", "magic_enum::magic_enum", "0.8.0")
        self.assert_provider(self.configure(), "magic-enum", False)
        self.assertIn("ENABLE_MAGIC_ENUM:BOOL=ON", (self.build / "CMakeCache.txt").read_text())

    def test_disabled_package_is_not_probed(self):
        output = self.configure("-DGR_DEPS_PREFER_SYSTEM_PACKAGES=ON", "-DENABLE_MAGIC_ENUM=OFF")
        self.assertNotIn("gr-deps magic-enum:", output)
        self.assertFalse((self.build / "system-packages" / "magic-enum").exists())

    def test_prefixes_reach_source_builds(self):
        self.configure("-DGR_DEPS_PREFER_SYSTEM_PACKAGES=OFF")
        command = (self.build / "build.ninja").read_text()
        self.assertIn(f"-DCMAKE_PREFIX_PATH:STRING={self.prefix};{self.packages}", command)

    def test_mixed_libzmq_and_cppzmq_keep_dependency_edge(self):
        self.package("ZeroMQ", "libzmq", "4.3.5")
        output = self.configure("-DGR_DEPS_PREFER_SYSTEM_PACKAGES=ON", "-DENABLE_LIBZMQ=ON",
                                "-DENABLE_CPPZMQ=ON",
                                "-DGR_DEPS_EXTRA_CMAKE_ARGS=-DCMAKE_DISABLE_FIND_PACKAGE_cppzmq=ON")
        self.assert_provider(output, "libzmq", True)
        self.assert_provider(output, "cppzmq", False)
        self.assertIn("cppzmq-stamp/cppzmq-configure", (self.build / "build.ninja").read_text())

    def test_httplib_checks_minimum_without_pinning_minor(self):
        self.package("httplib", "httplib::httplib", "0.30.0")
        args = ("-DGR_DEPS_PREFER_SYSTEM_PACKAGES=ON", "-DENABLE_HTTPLIB=ON")
        self.assert_provider(self.configure(*args), "cpp-httplib", True)
        self.package("httplib", "httplib::httplib", "0.17.0")
        self.assert_provider(self.configure(*args), "cpp-httplib", False)

    def test_vir_simd_reads_header_version(self):
        include = self.packages / "include" / "vir"
        include.mkdir(parents=True)
        self.package("vir-simd", "vir-simd::vir-simd", "0.0.0",
                     'add_library(vir-simd::vir-simd INTERFACE IMPORTED)\n'
                     f'set_target_properties(vir-simd::vir-simd PROPERTIES '
                     f'INTERFACE_INCLUDE_DIRECTORIES "{include.parent.as_posix()}")\n')
        header = include / "simd_version.h"
        header.write_text("#define VIR_SIMD_VERSION 0x0'04'04\n")
        (include / "simdize.h").write_text("namespace vir { template <typename T> using simdize = T; }\n")
        args = ("-DGR_DEPS_PREFER_SYSTEM_PACKAGES=ON", "-DENABLE_VIR_SIMD=ON")
        self.assert_provider(self.configure(*args), "vir-simd", True)
        header.write_text("#define VIR_SIMD_VERSION 0x0'04'03\n")
        self.assert_provider(self.configure(*args), "vir-simd", False)


if __name__ == "__main__":
    unittest.main()
