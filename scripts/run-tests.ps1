$ErrorActionPreference = 'Stop'
$repoPath = Split-Path $PSScriptRoot -Parent
$originalPath = $env:PATH
$dockerCommand = Get-Command docker -ErrorAction SilentlyContinue
if ($dockerCommand) {
    $dockerPath = $dockerCommand.Source
} else {
    $dockerPath = Join-Path $env:LOCALAPPDATA 'Programs/DockerDesktop/resources/bin/docker.exe'
    if (-not (Test-Path -LiteralPath $dockerPath)) {
        $dockerPath = 'C:/Program Files/Docker/Docker/resources/bin/docker.exe'
    }
}
if (-not (Test-Path -LiteralPath $dockerPath)) { throw 'Docker CLI was not found.' }
$env:PATH = (Split-Path $dockerPath -Parent) + ';' + $originalPath
Push-Location $repoPath
try {
    New-Item -ItemType Directory -Force reports | Out-Null
    docker compose up -d --build
    if ($LASTEXITCODE -ne 0) { throw 'Compose startup failed.' }
    docker compose -f compose.yaml -f compose.test.yaml --profile test run --rm integration-tests
    if ($LASTEXITCODE -ne 0) { throw 'Integration tests failed.' }
    $pythonPath = Join-Path $repoPath '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $pythonPath)) {
        throw 'Create .venv and install the project with pytest before running local unit tests.'
    }
    & $pythonPath -m pytest tests/test_corpus_index.py tests/test_corpus_registry.py -q --junitxml=reports/unit.xml
    if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed.' }
    docker compose exec -T api alembic check
    if ($LASTEXITCODE -ne 0) { throw 'Migration drift detected.' }
} finally {
    Pop-Location
    $env:PATH = $originalPath
}
