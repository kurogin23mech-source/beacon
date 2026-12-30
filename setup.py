from __future__ import annotations

import os

from setuptools import setup

_here = os.path.dirname(os.path.abspath(__file__))
_staged = os.environ.get("BEACON_BUILD_VIEWER", "").strip()
_scripts = []
if _staged:
    _abs = os.path.abspath(_staged)
    if not os.path.isfile(_abs):
        raise SystemExit(
            "setup.py: BEACON_BUILD_VIEWER is set but points at a missing file: "
            f"{_staged!r} (resolved {_abs!r}). Stage the beacon-view binary "
            "there, or unset BEACON_BUILD_VIEWER to build a pure wheel.")
    _scripts = [os.path.relpath(_abs, _here).replace(os.sep, "/")]

_cmdclass: dict = {}
if _scripts:
    try:
        from setuptools.command.bdist_wheel import bdist_wheel as _base_bdist_wheel
    except ImportError:
        from wheel.bdist_wheel import bdist_wheel as _base_bdist_wheel

    from distutils.command.build_scripts import build_scripts as _base_build_scripts

    _plat = os.environ.get("BEACON_WHEEL_PLAT", "").strip()

    class _PlatformBdistWheel(_base_bdist_wheel):
        def finalize_options(self):
            super().finalize_options()
            self.root_is_pure = False
            if _plat:
                self.plat_name = _plat
                self.plat_name_supplied = True

        def get_tag(self):
            _impl, _abi, plat = super().get_tag()
            return "py3", "none", plat

    class _BinaryFriendlyBuildScripts(_base_build_scripts):
        def copy_scripts(self):
            import shutil

            self.mkpath(self.build_dir)
            outfiles = []
            for script in self.scripts:
                outfile = os.path.join(
                    self.build_dir, os.path.basename(script))
                outfiles.append(outfile)
                if not self.dry_run:
                    shutil.copyfile(script, outfile)
                    os.chmod(outfile, 0o755)
            return outfiles, outfiles

    _cmdclass["bdist_wheel"] = _PlatformBdistWheel
    _cmdclass["build_scripts"] = _BinaryFriendlyBuildScripts

setup(scripts=_scripts, cmdclass=_cmdclass)
