import os
import re
import shutil
import subprocess
import sys
import venv
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS = (
    'ensure-resource-group.py',
    'check-model-quota.py',
    'prepare-attendee-roles.py',
)


@pytest.mark.parametrize('platform', ['windows', 'posix'])
@pytest.mark.parametrize('failed_script', [None, *_SCRIPTS])
def test_preprovision_runs_offline_without_project_packages(
    tmp_path: Path, platform: str, failed_script: str | None,
) -> None:
    shell = shutil.which('pwsh' if platform == 'windows' else 'sh')
    if shell is None:
        pytest.skip(f'{platform} shell is not installed')
    if shutil.which('uv') is None:
        pytest.skip('uv is not installed')

    config = (_REPO_ROOT / 'azure.yaml').read_text(encoding='utf-8')
    preprovision = config.split('  preprovision:\n', 1)[1].split(
        '  postprovision:\n', 1,
    )[0]
    block = re.search(
        rf'^    {platform}:\n(?:^      [^\n]*\n)*?'
        r'^      run: \|\n((?:^        [^\n]*\n)+)',
        preprovision, re.MULTILINE,
    )
    assert block is not None
    command = '\n'.join(line[8:] for line in block[1].splitlines())

    (tmp_path / 'pyproject.toml').write_text(
        '[project]\nname = "hook-test"\nversion = "0.0.0"\n'
        'requires-python = ">=3.13,<3.14"\n'
        'dependencies = ["preprovision-must-not-install==0.0.0"]\n',
        encoding='utf-8',
    )
    scripts = tmp_path / 'scripts'
    scripts.mkdir()
    for name in _SCRIPTS:
        # Run the real script, but keep Azure calls and injected failures local.
        (scripts / name).write_text(
            'import os, runpy, subprocess, sys\n'
            'from pathlib import Path\n'
            'from unittest.mock import patch\n'
            'assert sys.version_info[:2] == (3, 13)\n'
            'name = Path(__file__).name\n'
            'with Path("calls.txt").open("a", encoding="utf-8") as log:\n'
            '    log.write(name + "\\n")\n'
            'if name == os.environ.get("FAILED_SCRIPT"):\n'
            '    raise SystemExit(7)\n'
            'with patch("subprocess.run", return_value='
            'subprocess.CompletedProcess([], 0, "true", "")):\n'
            f'    runpy.run_path({str(_REPO_ROOT / "scripts" / name)!r}, '
            'run_name="__main__")\n',
            encoding='utf-8',
        )

    unrelated_env = tmp_path / 'unrelated'
    venv.EnvBuilder(with_pip=False).create(unrelated_env)
    for active_env in (None, unrelated_env):
        env = {
            key: value for key, value in os.environ.items()
            if not key.startswith(('AZURE_', 'UV_')) and key != 'VIRTUAL_ENV'
        }
        env.update({
            'UV_OFFLINE': '1',
            'UV_PYTHON_DOWNLOADS': 'never',
            'UV_PYTHON': sys.executable,
            'AZURE_RESOURCE_GROUP': 'hook-test',
            'AZURE_LOCATION': 'australiaeast',
            'AZURE_MODEL_QUOTA_CHECK': 'false',
            'FAILED_SCRIPT': failed_script or '',
        })
        if active_env is not None:
            env['VIRTUAL_ENV'] = str(active_env)
        args = (
            [shell, '-NoProfile', '-NonInteractive', '-Command', command]
            if platform == 'windows' else [shell, '-c', command]
        )
        result = subprocess.run(
            args, cwd=tmp_path, env=env, capture_output=True, text=True,
            check=False, timeout=60,
        )
        assert result.returncode == (7 if failed_script else 0), (
            result.stdout + result.stderr
        )
        count = _SCRIPTS.index(failed_script) + 1 if failed_script else len(_SCRIPTS)
        log = tmp_path / 'calls.txt'
        assert log.read_text(encoding='utf-8').splitlines() == list(_SCRIPTS[:count])
        assert 'VIRTUAL_ENV' not in result.stderr
        assert not (tmp_path / '.venv').exists()
        assert not (tmp_path / 'uv.lock').exists()
        log.unlink()
