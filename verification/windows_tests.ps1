# Run only inside a fresh extraction of the locally built test harness archive.
$ErrorActionPreference = 'Stop'
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
if ($cpu.Manufacturer -ne 'GenuineIntel' -or $cpu.Architecture -ne 9 -or
    $cpu.AddressWidth -ne 64 -or ![Environment]::Is64BitProcess) { throw 'Expected Intel x64' }
Push-Location -LiteralPath $PSScriptRoot
try {
    $dest = Join-Path $PSScriptRoot 'windows-tests.json'
    if (Test-Path -LiteralPath $dest) { throw 'Use a fresh folder' }
    $zig = if ($env:ZIG) { $env:ZIG } else { 'zig' }
    $driver = & $zig version
    if ($LASTEXITCODE -ne 0) { throw 'Expected Zig for native tests' }
    $version = & .\pepola.exe --version
    if ($LASTEXITCODE -ne 0 -or $version -notmatch '^pepola ([0-9.]+) ') { throw 'Compiler version' }
    $report = [ordered]@{tool_version=$Matches[1]; compiler_sha256=(Get-FileHash .\pepola.exe).Hash.ToLowerInvariant()
        processor=$cpu.Name.Trim(); powershell=$PSVersionTable.PSVersion.ToString(); zig=$driver
        os=[Environment]::OSVersion.VersionString; harnesses=[ordered]@{}}
    $total = 0
    foreach ($suite in 'main','commands','native') {
        $path = Join-Path $PSScriptRoot ($suite + '.exe')
        $lines = @(& $path --test-threads 1)
        if ($LASTEXITCODE -ne 0) { throw ($lines -join [char]10) }
        $names = @(foreach ($line in $lines) {
            if ($line -cmatch '^test (\S+) \.\.\. ok$') { $Matches[1] }
        })
        $passed = $names.Count
        $ok = @($lines | Where-Object { $_.StartsWith("test result: ok. $passed passed; 0 failed; 0 ignored; 0 measured; 0 filtered out;") })
        if ($ok.Count -ne 1 -or !$passed) { throw "Incomplete $suite" }
        $report.harnesses[$suite] = [ordered]@{sha256=(Get-FileHash -LiteralPath $path).Hash.ToLowerInvariant()
            passed=$passed; tests=$names}
        $total += $passed
    }
    $report['passed'] = $total
    $bytes = [Text.UTF8Encoding]::new($false).GetBytes(($report | ConvertTo-Json -Depth 8))
    $file = [IO.File]::Open($dest, [IO.FileMode]::CreateNew)
    try { $file.Write($bytes,0,$bytes.Length); $file.Flush() } finally { $file.Dispose() }
    Write-Output "Passed $total tests"
} finally { Pop-Location }
