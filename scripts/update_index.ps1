param(
    [Parameter(Mandatory=$false)]
    [string]$VaultPath = "E:\note\taihusha knowledge base",

    [Parameter(Mandatory=$false)]
    [switch]$Force,

    [Parameter(Mandatory=$false)]
    [int]$StaleHours = 24
)

$VaultPath = $VaultPath.TrimEnd('\')
$skillDir = Join-Path $VaultPath ".claude\skills\vault-graph-index"
$indexPath = Join-Path $skillDir "vault_index.json"
$indexerPath = Join-Path $skillDir "scripts\build_vault_index.py"

if (-not (Test-Path $skillDir)) {
    Write-Host "ERROR: vault-graph-index skill directory not found at: $skillDir"
    Write-Host "Make sure the skill is installed in .claude/skills/vault-graph-index/"
    exit 1
}

if (-not (Test-Path $indexerPath)) {
    Write-Host "ERROR: indexer script not found at: $indexerPath"
    exit 1
}

if ($Force) {
    Write-Host "Force rebuild requested. Running full build..."
    $args = @($indexerPath, "--vault", $VaultPath)
    & python $args
    exit $LASTEXITCODE
}

if (Test-Path $indexPath) {
    $indexAge = (Get-Date) - (Get-Item $indexPath).LastWriteTime
    if ($indexAge.TotalHours -gt $StaleHours) {
        Write-Host "Index is stale ($([math]::Round($indexAge.TotalHours, 1))h > ${StaleHours}h). Running incremental rebuild..."
        $args = @($indexerPath, "--vault", $VaultPath, "--incremental")
        & python $args
    } else {
        Write-Host "Index is fresh ($([math]::Round($indexAge.TotalHours, 1))h < ${StaleHours}h). Skipping rebuild."
    }
} else {
    Write-Host "No index found. Running full build..."
    $args = @($indexerPath, "--vault", $VaultPath)
    & python $args
}

exit $LASTEXITCODE
