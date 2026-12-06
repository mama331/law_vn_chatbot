$ErrorActionPreference = 'Stop'
$repoPath = Split-Path $PSScriptRoot -Parent
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    $env:PATH = "$env:LOCALAPPDATA/Programs/DockerDesktop/resources/bin;" + $env:PATH
}
Push-Location $repoPath
try {
    docker compose -f compose.yaml -f compose.local-ai.yaml up -d --build
    if ($LASTEXITCODE -ne 0) { throw 'Local AI stack startup failed.' }
    foreach ($modelName in @('bge-m3', 'qwen2.5:7b')) {
        docker compose -f compose.yaml -f compose.local-ai.yaml exec -T ollama ollama pull $modelName
        if ($LASTEXITCODE -ne 0) { throw "Cannot download $modelName" }
    }
    Write-Host 'Models ready. Trigger the DAG manually at http://127.0.0.1:8080.'
} finally {
    Pop-Location
}
