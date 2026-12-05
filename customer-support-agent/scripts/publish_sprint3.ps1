param([switch]$DryRun)
$ErrorActionPreference = 'Stop'
$repoPath = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$branches = @(
    'feat/42-csa-s3-context-contracts',
    'feat/42-csa-s3-orchestration',
    'feat/42-csa-s3-eval-v1',
    'test/42-csa-s3-dataset-judge',
    'feat/42-csa-s3-human-review',
    'fix/42-csa-s3-mutation-safety',
    'docs/42-csa-s3-handoff'
)
$remoteUrl = git -C $repoPath remote get-url origin
if ($LASTEXITCODE -ne 0) { throw 'Cannot read origin.' }
if ($remoteUrl -notmatch '^(https://github.com/mliotlab/task_grp_intern261(?:\.git)?|git@github.com:mliotlab/task_grp_intern261\.git)$') {
    throw 'Origin does not point to the expected repository.'
}
$dirty = git -C $repoPath status --porcelain
if ($LASTEXITCODE -ne 0 -or $dirty) { throw 'Commit or preserve worktree changes before publishing.' }
foreach ($branch in $branches) {
    git -C $repoPath show-ref --verify --quiet "refs/heads/$branch"
    if ($LASTEXITCODE -ne 0) { throw "Missing prepared branch: $branch" }
}
$refspecs = @($branches | ForEach-Object { "refs/heads/${_}:refs/heads/${_}" })
if ($DryRun) {
    git -C $repoPath push --dry-run --atomic origin @refspecs
} else {
    git -C $repoPath push --atomic origin @refspecs
}
if ($LASTEXITCODE -ne 0) {
    throw 'Push failed. Check network and repository write access. Existing remote history was not forced.'
}
Write-Host 'Validated seven branches. Follow docs/SPRINT_3_AI_HANDOFF.md for PR order and titles.'
