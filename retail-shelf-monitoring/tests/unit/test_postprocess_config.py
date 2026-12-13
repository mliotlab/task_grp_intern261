"""Tests for packaged post-processing config loading from a built wheel."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from shelfmon.postprocess.filtering import filter_geometric_outliers
from shelfmon.schemas import BoundingBox


def _ignore_build_artifacts(_dir: str, names: list[str]) -> set[str]:
    return {n for n in names if n == "__pycache__" or n.endswith((".pyc", ".pyo", ".pyd"))}


def _assert_ok(proc: subprocess.CompletedProcess[str], label: str) -> None:
    if proc.returncode != 0:
        pytest.fail(f"{label} failed (rc={proc.returncode}):\n{proc.stdout}\n{proc.stderr}")


def test_wheel_includes_config_yaml_and_loads_outside_repo(tmp_path: Path) -> None:
    """Built wheel includes shelfmon/postprocess/config.yaml and loads it outside the repo."""
    project_root = Path(__file__).resolve().parents[2]
    assert (project_root / "pyproject.toml").is_file()

    src_dir = tmp_path / "src"
    src_dir.mkdir()
    for filename in ("pyproject.toml", "README.md"):
        shutil.copy2(project_root / filename, src_dir / filename)
    for pkg_name in ("shelfmon", "services"):
        shutil.copytree(project_root / pkg_name, src_dir / pkg_name, ignore=_ignore_build_artifacts)

    has_local_build_backend = importlib.util.find_spec("setuptools") is not None and (
        importlib.util.find_spec("wheel") is not None
        or importlib.util.find_spec("setuptools.command.bdist_wheel") is not None
    )

    wheel_dir = tmp_path / "wheels"
    wheel_dir.mkdir()
    wheel_cmd = [
        sys.executable,
        "-m",
        "pip",
        "wheel",
        "--disable-pip-version-check",
        "--no-deps",
        *(["--no-build-isolation"] if has_local_build_backend else []),
        "--wheel-dir",
        str(wheel_dir),
        str(src_dir),
    ]
    wheel_proc = subprocess.run(wheel_cmd, capture_output=True, text=True, check=False)
    _assert_ok(wheel_proc, "pip wheel")

    wheels = list(wheel_dir.glob("shelfmon-*.whl"))
    assert len(wheels) == 1, f"Expected 1 wheel, found: {wheels}"
    wheel_path = wheels[0]

    with zipfile.ZipFile(wheel_path) as zf:
        assert "shelfmon/postprocess/config.yaml" in zf.namelist()

    install_dir = tmp_path / "site"
    install_dir.mkdir()
    install_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-deps",
            "--no-index",
            "--target",
            str(install_dir),
            str(wheel_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    _assert_ok(install_proc, "pip install")
    assert (install_dir / "shelfmon" / "postprocess" / "config.yaml").is_file()

    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()

    env = os.environ.copy()
    env["PYTHONPATH"] = str(install_dir)
    for var in (
        "POSTPROCESS_CONFIG_PATH",
        "GAP_WIDTH_MULTIPLIER",
        "CONF_THRESHOLD",
        "FILL_RATE_ALERT_THRESHOLD",
    ):
        env.pop(var, None)

    probe_code = (
        "import json; "
        "from pathlib import Path; "
        "import shelfmon; "
        "from shelfmon.config import Settings; "
        "from shelfmon.postprocess import PostprocessConfig; "
        "from shelfmon.postprocess import types as pp_types; "
        "cfg = PostprocessConfig(); "
        "settings = Settings(_env_file=None); "
        "cfg_from_settings = PostprocessConfig.from_settings(settings); "
        "print(json.dumps({"
        "'shelfmon_file': str(Path(shelfmon.__file__).resolve()), "
        "'types_file': str(Path(pp_types.__file__).resolve()), "
        "'config_path': str(pp_types.DEFAULT_CONFIG_PATH.resolve()), "
        "'config_exists': pp_types.DEFAULT_CONFIG_PATH.is_file(), "
        "'cfg_gap_width_multiplier': cfg.stage1_gaps.gap_width_multiplier, "
        "'settings_gap_width_multiplier': settings.gap_width_multiplier, "
        "'from_settings_gap_width_multiplier': "
        "cfg_from_settings.stage1_gaps.gap_width_multiplier, "
        "}))"
    )
    probe_proc = subprocess.run(
        [sys.executable, "-c", probe_code],
        cwd=outside_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    _assert_ok(probe_proc, "out-of-repo wheel probe")

    payload = json.loads(probe_proc.stdout)
    resolved_install = install_dir.resolve()
    resolved_repo = project_root.resolve()
    assert Path(payload["shelfmon_file"]).is_relative_to(resolved_install)
    assert Path(payload["types_file"]).is_relative_to(resolved_install)
    assert Path(payload["config_path"]).is_relative_to(resolved_install)
    assert not Path(payload["shelfmon_file"]).is_relative_to(resolved_repo)
    assert payload["config_exists"] is True
    assert payload["cfg_gap_width_multiplier"] == pytest.approx(0.75)
    assert payload["settings_gap_width_multiplier"] == pytest.approx(0.75)
    assert payload["from_settings_gap_width_multiplier"] == pytest.approx(0.75)


def test_filter_geometric_outliers_default_config() -> None:
    """filter_geometric_outliers accepts omitted cfg and falls back to default config."""
    boxes = [
        BoundingBox(x1=0.0, y1=0.0, x2=1.0, y2=1.0, confidence=0.9),
        BoundingBox(x1=10.0, y1=10.0, x2=60.0, y2=110.0, confidence=0.9),
        BoundingBox(x1=70.0, y1=10.0, x2=120.0, y2=110.0, confidence=0.9),
    ]
    kept = filter_geometric_outliers(boxes)
    assert len(kept) == 2
    assert all(b.width >= 2.0 and b.height >= 2.0 for b in kept)
