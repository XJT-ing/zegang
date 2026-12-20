# Dot source from the project root: . .\tools\use_jobmatch.ps1
# Only changes the current PowerShell process. No profile or system edits.
param(
    [string] $AnacondaHome = 'D:\Anaconda',
    [string] $JobTemp = "D:\AI\temp\jobmatch_$PID"
)

$hook = Join-Path $AnacondaHome 'shell\condabin\conda-hook.ps1'
$interpreter = Join-Path $AnacondaHome 'envs\jobmatch\python.exe'
if (!(Test-Path -LiteralPath $hook) -or !(Test-Path -LiteralPath $interpreter)) {
    throw "Missing Conda hook or jobmatch interpreter under $AnacondaHome"
}
$work = [IO.Path]::GetFullPath($JobTemp)
if ([IO.Path]::GetDirectoryName($work) -ne 'D:\AI\temp') {
    throw 'Choose a project folder directly below D:\AI\temp'
}
foreach ($parent in @('D:\AI', 'D:\AI\temp', $work)) {
    if ((Test-Path -LiteralPath $parent) -and ((Get-Item -LiteralPath $parent).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Unexpected redirect $parent"
    }
}
[void][IO.Directory]::CreateDirectory($work)
$env:TEMP = $env:TMP = $env:TMPDIR = $work
$env:XDG_CACHE_HOME = $env:JOBLIB_TEMP_FOLDER = $env:SQLITE_TMPDIR = $work
$env:PIP_CACHE_DIR = Join-Path $work 'pip'
$env:CONDA_PKGS_DIRS = Join-Path $work 'conda-pkgs'
$env:PYTHONPYCACHEPREFIX = Join-Path $work 'pycache'
$env:MPLCONFIGDIR = Join-Path $work 'mpl'
$env:IPYTHONDIR = Join-Path $work 'ipython'
$env:JUPYTER_CONFIG_DIR = Join-Path $work 'jupyter'
$env:JUPYTER_DATA_DIR = Join-Path $work 'jupyter_data'
$env:JUPYTER_RUNTIME_DIR = Join-Path $work 'jupyter_runtime'
$env:HF_HOME = Join-Path $work 'huggingface'
$env:TORCH_HOME = Join-Path $work 'torch'
$env:STREAMLIT_BROWSER_GATHER_USAGE_STATS = 'false'
$env:PYTHONNOUSERSITE = $env:PYTHONDONTWRITEBYTECODE = $env:PYTHONUTF8 = '1'
. $hook
conda activate jobmatch
if ((Get-Command python.exe).Source -ne $interpreter) {
    throw 'Could not activate jobmatch. Check the current PowerShell configuration.'
}
Write-Host "Python $interpreter"
Write-Host "Cache  $work"
