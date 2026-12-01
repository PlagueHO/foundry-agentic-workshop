import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS = (
    'seed-product-index.py',
    'seed-document-index.py',
    'seed-passenger-rights-index.py',
    'deploy-retail-remedy-ops-mcp-server.py',
    'deploy-flight-ops-mcp-server.py',
    'deploy-blob-relay-mcp-server.py',
    'provision-agent-identity-demo.py',
    'generate-attendee-onboarding.py',
    'deploy-attendee-portal.py',
)


def _write_wheel(directory: Path, name: str) -> Path:
    wheel = directory / f'{name}-1.0-py3-none-any.whl'
    metadata = f'{name}-1.0.dist-info'
    with ZipFile(wheel, 'w') as archive:
        archive.writestr(f'{name}/__init__.py', "VALUE = 'runtime'\n")
        archive.writestr(
            f'{metadata}/METADATA',
            f'Metadata-Version: 2.1\nName: {name.replace("_", "-")}\n'
            'Version: 1.0\n',
        )
        archive.writestr(
            f'{metadata}/WHEEL',
            'Wheel-Version: 1.0\nRoot-Is-Purelib: true\n'
            'Tag: py3-none-any\n',
        )
        archive.writestr(f'{metadata}/RECORD', '')
    return wheel


@pytest.mark.parametrize('platform', ['windows', 'posix'])
@pytest.mark.parametrize('active_env', [False, True])
@pytest.mark.parametrize('failed_script', [None, *_SCRIPTS])
def test_postprovision_uses_runtime_packages_and_stops_on_failure(
    tmp_path: Path, platform: str, active_env: bool, failed_script: str | None,
) -> None:
    shell = shutil.which('pwsh' if platform == 'windows' else 'sh')
    if shell is None:
        pytest.skip(f'{platform} shell is not installed')
    uv = shutil.which('uv')
    if uv is None:
        pytest.skip('uv is not installed')

    config = (_REPO_ROOT / 'azure.yaml').read_text(encoding='utf-8')
    postprovision = config.split('  postprovision:\n', 1)[1].split(
        '  predown:\n', 1,
    )[0]
    block = re.search(
        rf'^    {platform}:\n(?:^      [^\n]*\n)*?'
        r'^      run: \|\n((?:^        [^\n]*\n)+)',
        postprovision, re.MULTILINE,
    )
    assert block is not None
    command = '\n'.join(line[8:] for line in block[1].splitlines())

    wheels = tmp_path / 'wheels'
    wheels.mkdir()
    _write_wheel(wheels, 'hook_runtime')
    dev = _write_wheel(wheels, 'hook_dev')
    (tmp_path / 'pyproject.toml').write_text(
        '[project]\nname = "hook-test"\nversion = "0.0.0"\n'
        'requires-python = ">=3.13,<3.14"\n'
        'dependencies = ["hook-runtime"]\n'
        '[dependency-groups]\ndev = ["hook-dev"]\n'
        '[tool.uv]\nfind-links = ["wheels"]\n',
        encoding='utf-8',
    )
    env = {
        key: value for key, value in os.environ.items()
        if not key.startswith(('AZURE_', 'UV_')) and key != 'VIRTUAL_ENV'
    }
    env.update({
        'UV_OFFLINE': '1',
        'UV_NO_INDEX': '1',
        'UV_PYTHON_DOWNLOADS': 'never',
        'UV_PYTHON': sys.executable,
        'UV_CACHE_DIR': str(tmp_path / 'cache'),
        'FAILED_SCRIPT': failed_script or '',
    })
    locked = subprocess.run(
        [uv, 'lock'], cwd=tmp_path, env=env, capture_output=True, text=True,
        check=False, timeout=60,
    )
    assert locked.returncode == 0, locked.stdout + locked.stderr
    # Keep resolution valid, but make installing the dev group fail offline.
    dev.unlink()

    unrelated = tmp_path / 'unrelated'
    if active_env:
        created = subprocess.run(
            [uv, 'venv', str(unrelated)], cwd=tmp_path, env=env,
            capture_output=True, text=True, check=False, timeout=60,
        )
        assert created.returncode == 0, created.stdout + created.stderr
        unrelated_config = (unrelated / 'pyvenv.cfg').read_bytes()
        env['VIRTUAL_ENV'] = str(unrelated)

    scripts = tmp_path / 'scripts'
    scripts.mkdir()
    for name in _SCRIPTS:
        (scripts / name).write_text(
            'import os, sys\n'
            'from importlib.metadata import distributions\n'
            'from pathlib import Path\n'
            'import hook_runtime\n'
            'assert hook_runtime.VALUE == "runtime"\n'
            'assert Path(sys.prefix) == Path(".venv").resolve()\n'
            'assert "hook-dev" not in '
            '{dist.metadata["Name"] for dist in distributions()}\n'
            'name = Path(__file__).name\n'
            'with Path("calls.txt").open("a", encoding="utf-8") as log:\n'
            '    log.write(name + "\\n")\n'
            'if name == os.environ.get("FAILED_SCRIPT"):\n'
            '    raise SystemExit(7)\n',
            encoding='utf-8',
        )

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
    assert (tmp_path / 'calls.txt').read_text(encoding='utf-8').splitlines() == (
        list(_SCRIPTS[:count])
    )
    assert 'VIRTUAL_ENV' not in result.stderr
    if active_env:
        assert (unrelated / 'pyvenv.cfg').read_bytes() == unrelated_config
        assert not list(unrelated.rglob('hook_runtime*'))
        assert not list(unrelated.rglob('hook_dev*'))
