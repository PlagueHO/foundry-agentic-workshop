# Advanced package troubleshooting

Use this guide if package downloads fail, your organization requires a private package
feed, or the postprovision hook fails after Azure creates the resources.

## Package download or TLS failure

The preprovision checks use only Python's standard library. They run with
`uv run --no-project` and do not install the lab packages. However, `uv sync`,
postprovision, and the labs still need those packages.

A TLS `HandshakeFailure` does not prove that a package version is faulty.
Do not disable certificate checks or switch to an unapproved package source.

1. Check the package source selected by your uv environment variables and configuration.
   uv does not read pip configuration. On a managed device, use your organization's
   approved uv settings. Do not copy private feed URLs or credentials into the repository.
1. For a managed-source failure, check package quarantine first. Then check authentication,
   permissions, and upstream availability. Ask your package-source administrator for help
   if the required version is not available. Do not bypass the source.
1. If your network uses a corporate certificate authority, check its approved certificate
   setup. A uv version that supports `--system-certs` can use the operating system's trust
   store. This can help when that store contains the required corporate certificate.
   It does not fix every TLS handshake error. See the [uv TLS certificate guide](https://docs.astral.sh/uv/concepts/authentication/certificates/).
1. If uv warns that `VIRTUAL_ENV` does not match the project's `.venv`, leave the unrelated
   virtual environment. Run the documented uv commands from the repository root.
   Do not use `--active` to select an unrelated environment.
1. After you correct the package-source or TLS problem, retry package setup.
   Use `uv sync` for lab and development setup. If resource creation succeeded but
   postprovision failed, use the runtime-only recovery steps below instead.

## Resume postprovision after resource creation

The postprovision hook installs runtime dependencies but excludes the `dev` group.
It does not require `pylint` or `isort` solely through that group. Runtime package
downloads can still fail. Excluding `dev` does not skip dependency resolution or
repair a package-source or network problem.

If Azure resource creation succeeded but the hook failed, do not delete the resources.
After you correct any remaining package-source problem, run these commands from the
repository root:

1. Select the same azd environment that you used for provisioning.

   ```bash
   azd env select <environment-name>
   ```

1. Optionally, prepare runtime dependencies before retrying the hook.
   The hook also installs these dependencies when needed.

   ```bash
   uv sync --no-dev
   ```

   This exact sync can remove development tools from the project's virtual environment.
   Use `uv sync` when you need to restore the normal development environment.

1. Run the postprovision hook again.

   ```bash
   azd hooks run postprovision
   ```

### Windows managed feed recovery

On a Windows device where pip uses a managed Central Feed Services (CFS) feed, the
feed may rewrite package artifact URLs. Setting uv's default index does not redirect
URLs already recorded in the repository lockfile. Use this PowerShell procedure instead
of the direct `uv sync` and hook commands above. It creates a temporary project copy,
resolves its lockfile through the managed feed, and removes the copy after the hook finishes.

```powershell
$pipConfig = Join-Path $env:ProgramData 'pip\pip.ini'
$indexLine = Get-Content -LiteralPath $pipConfig |
    Where-Object { $_ -match '^\s*(index-url|index_url)\s*=\s*(\S+)' } |
    Select-Object -First 1
if (-not $indexLine) { throw 'Managed pip package index not found.' }
$null = $indexLine -match '^\s*(index-url|index_url)\s*=\s*(\S+)'
$cfsIndex = $Matches[2]
$tempProject = Join-Path $env:TEMP ('foundry-cfs-' + [guid]::NewGuid().ToString('N'))
$previousProject = $env:UV_PROJECT
$previousIndex = $env:UV_DEFAULT_INDEX
try {
    New-Item -ItemType Directory -Path $tempProject | Out-Null
    Copy-Item -LiteralPath 'pyproject.toml', 'uv.lock' -Destination $tempProject
    $env:UV_DEFAULT_INDEX = $cfsIndex

    uv lock --project $tempProject
    if ($LASTEXITCODE -ne 0) { throw 'Could not resolve the temporary CFS lockfile.' }

    @'
import pathlib
import sys
import tomllib

original = tomllib.loads(pathlib.Path('uv.lock').read_text(encoding='utf-8'))
temporary = tomllib.loads((pathlib.Path(sys.argv[1]) / 'uv.lock').read_text(encoding='utf-8'))

def packages(lock):
    entries = {(p['name'], p.get('version')): p for p in lock['package']}
    if len(entries) != len(lock['package']):
        raise ValueError('Duplicate package versions require manual review.')
    return entries

def hashes(package):
    artifacts = ([package['sdist']] if 'sdist' in package else []) + package.get('wheels', [])
    if any('hash' not in artifact for artifact in artifacts):
        raise ValueError('Package artifact is missing a hash.')
    return {artifact['hash'] for artifact in artifacts}

original_packages = packages(original)
temporary_packages = packages(temporary)
fields = ('dependencies', 'optional-dependencies', 'dev-dependencies', 'resolution-markers')
if (
    original.get('requires-python') != temporary.get('requires-python')
    or original.get('resolution-markers') != temporary.get('resolution-markers')
    or original_packages.keys() != temporary_packages.keys()
    or any(
        any(original_packages[key].get(field) != temporary_packages[key].get(field) for field in fields)
        or hashes(original_packages[key]) != hashes(temporary_packages[key])
        for key in original_packages
    )
):
    raise SystemExit('Temporary lockfile differs from the original. Do not proceed.')
print('Temporary lockfile versions, markers, dependencies, and hashes match.')
'@ | uv run --no-project python - $tempProject
    if ($LASTEXITCODE -ne 0) { throw 'Temporary lockfile verification failed.' }

    uv sync --frozen --no-dev --project $tempProject
    if ($LASTEXITCODE -ne 0) { throw 'Could not install runtime dependencies from CFS.' }

    $env:UV_PROJECT = $tempProject
    azd hooks run postprovision
    if ($LASTEXITCODE -ne 0) { throw 'The postprovision hook failed.' }
} finally {
    if ($null -eq $previousProject) {
        Remove-Item Env:\UV_PROJECT -ErrorAction SilentlyContinue
    } else {
        $env:UV_PROJECT = $previousProject
    }
    if ($null -eq $previousIndex) {
        Remove-Item Env:\UV_DEFAULT_INDEX -ErrorAction SilentlyContinue
    } else {
        $env:UV_DEFAULT_INDEX = $previousIndex
    }
    Remove-Item -LiteralPath $tempProject -Recurse -Force -ErrorAction SilentlyContinue
}
```

The temporary lockfile stays outside the repository. The image build scripts pass
the feed URL to Docker as a BuildKit secret. The Dockerfiles export pinned package
versions and hashes from their committed lockfiles, then install those packages
through the managed feed. The feed URL is not written to a committed lockfile or image. When
`UV_DEFAULT_INDEX` is not set, Docker builds use the normal `uv sync --frozen` path.

Both recovery options rerun the whole hook, not only the failed script. They can update search
indexes, shared services, and generated onboarding files. They do not rerun Bicep
infrastructure provisioning or delete the resources.

The hook uses `--no-active` to keep the project environment even when the wizard
supplies a different `VIRTUAL_ENV`. This suppresses the mismatch warning; it does not
repair download errors or use the wizard's environment. Do not add `--active` to
select an unrelated environment.
