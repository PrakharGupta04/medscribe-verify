param(
    [ValidateSet("dev", "test", "all")]
    [string]$Split = "dev"
)

$ErrorActionPreference = "Stop"
$Python = ".\.medscribe\Scripts\python.exe"

function Invoke-Step {
    param([string[]]$ArgsList)
    Write-Host ">> $Python $($ArgsList -join ' ')"
    & $Python @ArgsList
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Command failed with exit code ${LASTEXITCODE}: $Python $($ArgsList -join ' ')"
        exit $LASTEXITCODE
    }
}

Invoke-Step @("evaluation/run_verifier_eval.py", "--variant", "baseline", "--split", $Split)
Invoke-Step @("evaluation/run_verifier_eval.py", "--variant", "current", "--split", $Split)
Invoke-Step @("evaluation/run_hinglish_detection_eval.py")
Invoke-Step @("evaluation/summary.py", "--split", $Split)
Invoke-Step @("evaluation/error_analysis.py", "--split", $Split)
