# Offline verification. Pass -Build to also compile in a fresh temporary directory.
# Pass -Hosted on hosted Windows x64 runners (AMD or Intel x64) for hosted kit reports.
param([switch]$Build, [switch]$Hosted)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$windows = [Environment]::OSVersion.Platform -eq 'Win32NT'
$cpuVendor = $null
if ($windows) {
    $cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
    $cpuVendor = $cpu.Manufacturer.Trim()
    if ($cpu.Architecture -ne 9 -or $cpu.AddressWidth -ne 64 -or ![Environment]::Is64BitProcess) {
        throw 'Expected 64-bit x64 Windows'
    }
    if ($Hosted) {
        if ($cpuVendor -cnotmatch '^[A-Za-z0-9_]+$') { throw "Unexpected CPU vendor $cpuVendor" }
        $family = 'Windows-x86_64-' + $cpuVendor
    } else {
        if ($cpuVendor -cne 'GenuineIntel') { throw 'Expected Intel x64' }
        $family = 'GenuineIntel-x86_64'
    }
    $device = $cpu.Name.Trim()
    $suffix = '.exe'
} elseif (!$Hosted -and $IsMacOS -and [Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture.ToString() -eq 'Arm64') {
    $device = & sysctl -n machdep.cpu.brand_string
    $family = 'Apple-arm64'
    $suffix = ''
} else { throw 'Expected Intel Windows (or hosted x64 with -Hosted) or Apple silicon macOS' }

# Fixed argument lines go directly to the program. Capture the redirected
# bytes before any shell newline conversion or console-code-page decoding.
function Invoke-PePoLaCapture {
    param([string]$Program, [string]$Line, [int]$Expected = 0, [switch]$PlainError)
    $child = [Diagnostics.Process]::new()
    $out = [IO.MemoryStream]::new()
    $err = [IO.MemoryStream]::new()
    $utf8 = [Text.UTF8Encoding]::new($false,$true)
    $started = $false
    try {
        $s = $child.StartInfo
        $s.WorkingDirectory = (Get-Location).Path
        $s.FileName = $Program
        $s.Arguments = $Line
        $s.UseShellExecute = $false
        $s.RedirectStandardOutput = $true
        $s.RedirectStandardError = $true
        $started = $child.Start()
        if (!$started) { throw 'Process did not start' }
        $stdout = $child.StandardOutput.BaseStream.CopyToAsync($out)
        $stderr = $child.StandardError.BaseStream.CopyToAsync($err)
        if (!$child.WaitForExit(120000) -or !$stdout.Wait(2000) -or !$stderr.Wait(2000)) {
            throw "Timed out running $Program"
        }
        $text = $utf8.GetString($out.ToArray())
        $diagnostic = $utf8.GetString($err.ToArray())
        if ($child.ExitCode -ne $Expected) {
            throw "$Program returned $($child.ExitCode), expected $Expected. $text $diagnostic"
        }
        if ($PlainError) {
            if ($text.Length -or !$diagnostic.EndsWith([char]10) -or $diagnostic.Contains([char]13)) {
                throw "Unexpected stderr framing from $Program"
            }
            return
        }
        if ($diagnostic.Length -or !$text.EndsWith([char]10) -or $text.Contains([char]13) -or
            $text.IndexOf([char]10) -ne $text.Length - 1 -or !$text.StartsWith('{')) {
            throw "Expected one UTF-8 JSON line from $Program"
        }
        return [pscustomobject]@{raw=$text; result=($text | ConvertFrom-Json)}
    } finally {
        try {
            if ($started -and !$child.HasExited) { $child.Kill(); $null = $child.WaitForExit(2000) }
        } finally { $out.Dispose(); $err.Dispose(); $child.Dispose() }
    }
}

function Read-PePoLaResult {
    param([string]$Program, [string[]]$Arguments)
    return (Invoke-PePoLaCapture $Program ($Arguments -join ' ')).result
}

function Read-PePoLaSuite {
    param([string]$Tool, [string]$Source, [string]$Expected)
    $actual = Invoke-PePoLaCapture $Tool ('test ' + $Source + ' --json')
    if (![string]::Equals($actual.raw,($Expected + [char]10),[StringComparison]::Ordinal)) {
        throw "Unexpected test inventory or result for $Source"
    }
    return $actual.result
}

function Test-PePoLaBuilds {
    param([string]$Tool)
    $scratch = Join-Path ([IO.Path]::GetTempPath()) ('PePoLa local ' + [guid]::NewGuid().ToString('N'))
    $compiler = if ($windows) {
        $driver = if ($env:ZIG) { $env:ZIG } else { 'zig' }
        $version = & $driver version
        if ($LASTEXITCODE -ne 0) { throw 'Zig is required for a native Windows build' }
        'Zig ' + $version
    } else {
        $version = & cc --version
        if ($LASTEXITCODE -ne 0) { throw 'Apple Clang is required for a native macOS build' }
        $version[0]
    }
    $checks = 'checks/boundaries.pep'
    $specs = @(
        @{key='core';source='examples/core.pep';entry='main';input='';value='42'}
        @{key='scene';source='examples/scene';entry='main';input='4 0.5';value='vec3(5.0,2.0,1.0)'}
        @{key='packet';source=$checks;entry='main';input='255 [2,3,4] some(u8(9)) unit i32(-1) 4294967295 -0.0';value='packet(u8(0),[2,3,4],some(u8(3)),9,0,255.0,-1.0,4.2949673e9,true,true,unit)'}
        @{key='blend';source=$checks;entry='blend';input='-2.0e38 2.0e38 0.5';value='0.0'}
        @{key='magnitude';source=$checks;entry='magnitude';input='vec3(1.0e20,0.0,0.0)';value='1.00000002e20'}
        @{key='norm';source=$checks;entry='norm';input='vec3(2.7e-23,0.0,0.0)';value='some(vec3(1.0,0.0,0.0))'}
        @{key='snapshot';source=$checks;entry='snapshot';input='';value='some(10)'}
        @{key='tie';source='examples/real.pep';entry='main';input='1.001953125';value='1.00195312'}
    )
    $null = New-Item -ItemType Directory -Path $scratch
    try {
        $badPath = Join-Path $scratch 'no output'
        $rejected = 0
        $extraValues = 0
        foreach ($dot in '/.','\.') {
            $invalid = Invoke-PePoLaCapture $Tool ('build examples/core.pep --json -o "'+$badPath+$dot+'"') 2
            if ($invalid.result.code -cne 'usage' -or (Test-Path -LiteralPath $badPath)) { throw 'Output path validation' }
            $rejected++
        }
        $runs = @(foreach ($opt in '0','2') {
            foreach ($spec in $specs) {
                $path = Join-Path $scratch ($spec.key + ' program ' + $opt + $suffix)
                $request = $spec.source + ' --entry ' + $spec.entry + ' --json'
                $built = Invoke-PePoLaCapture $Tool ('build ' + $request + ' --opt ' + $opt + ' -o "' + $path + '"')
                if (!$built.result.ok -or $built.result.target -cne 'host' -or !(Test-Path -LiteralPath $path -PathType Leaf)) {
                    throw 'No fresh host output'
                }
                $values = ' -- ' + $spec.input
                $ref = Invoke-PePoLaCapture $Tool ('run ' + $request + $values)
                $native = Invoke-PePoLaCapture $path ('--json' + $values)
                if (!$native.result.ok -or ![string]::Equals($native.raw,$ref.raw,[StringComparison]::Ordinal) -or $native.result.value -cne $spec.value -or
                    $native.result.source_id -cne $built.result.source_id) { throw "Bad local result for $($spec.key)" }
                if ($spec.key -eq 'scene' -and $native.result.steps -ne 245) { throw 'Scene step count' }
                if ($spec.key -eq 'blend') {
                    $endpoint = Invoke-PePoLaCapture $path '--json 33554432.0 1.0 1.0'
                    if ($endpoint.result.value -cne '1.0') { throw 'Endpoint mismatch' }
                    $extraValues++
                }
                if ($spec.key -eq 'norm') {
                    foreach ($axis in '1.0e-45','1.0e-23','4.5e-23','41.0','1.0e20','3.4028235e38') {
                        $check = Invoke-PePoLaCapture $path ("--json vec3($axis,0.0,0.0)")
                        if ($check.result.value -cne $spec.value) { throw "Bad unit axis at $axis" }
                        $extraValues++
                    }
                }
                if ($spec.key -eq 'magnitude') {
                    $over = Invoke-PePoLaCapture $path '--json vec3(3.4028235e38,1.0e35,0.0)' 3
                    if ($over.result.code -cne 'trap.nonfinite' -or $over.result.steps -ne 9) { throw 'Overflow mismatch' }
                    $extraValues++
                    foreach ($case in @(
                        @{v='vec3(2.72225918e38,2.04169367e38,0.0)'; answer='3.40282347e38'}
                        @{v='vec3(12000003.0,16000004.0,0.0)'; answer='2.0000004e7'}
                        @{v='vec3(12000003.0,16000004.0,1.0e-45)'; answer='2.0000006e7'}
                    )) {
                        $observed = Invoke-PePoLaCapture $path ('--json ' + $case.v)
                        if ($observed.result.value -cne $case.answer -or $observed.result.steps -ne 9) { throw 'Length rounding mismatch' }
                        $extraValues++
                    }
                }
                if ($spec.key -eq 'tie') {
                    $zero = Invoke-PePoLaCapture $path '--json -- -0.0'
                    if ($zero.result.value -cne '0.0') { throw 'Signed zero mismatch' }
                    $extraValues++
                }
                Invoke-PePoLaCapture $path '--invalid' 2 -PlainError
                [ordered]@{program=$spec.key;optimization=[int]$opt;sha256=(Get-FileHash -LiteralPath $path).Hash.ToLowerInvariant()
                    value=$native.result.value;steps=$native.result.steps;source_id=$native.result.source_id}
            }
        })
        if ($runs.Count -ne 16) { throw 'Missing host builds' }
        if ($extraValues -ne 24 -or $rejected -ne 2) { throw 'Incomplete boundary checks' }
        $explicitChecked = $false
        if ($Hosted -and $windows) {
            $expPath = Join-Path $scratch 'scene explicit windows-x86_64.exe'
            $expBuilt = Invoke-PePoLaCapture $Tool ('build examples/scene --target windows-x86_64 --opt 2 --json -o "' + $expPath + '"')
            if (!$expBuilt.result.ok -or $expBuilt.result.target -cne 'windows-x86_64' -or !(Test-Path -LiteralPath $expPath -PathType Leaf)) {
                throw 'No explicit windows-x86_64 output'
            }
            $expRef = Invoke-PePoLaCapture $Tool 'run examples/scene --json -- 4 0.5'
            $expRun = Invoke-PePoLaCapture $expPath '--json -- 4 0.5'
            if (!$expRun.result.ok -or ![string]::Equals($expRun.raw,$expRef.raw,[StringComparison]::Ordinal) -or
                $expRun.result.source_id -cne $expBuilt.result.source_id) { throw 'Explicit target mismatch' }
            $explicitChecked = $true
        }
    } finally { Remove-Item -Recurse -Force -LiteralPath $scratch }
    if (Test-Path -LiteralPath $scratch) { throw 'Build cleanup failed' }
    $out = [ordered]@{driver=$compiler;cleaned=$true;spacedPath=$true;invalidPathsRejected=$rejected;lfStdoutAndStderr=$true
        byteComparisons=$runs.Count;extraValues=$extraValues;builds=$runs}
    if ($Hosted) { $out['explicitTargetChecked'] = $explicitChecked }
    return $out
}

Push-Location -LiteralPath $PSScriptRoot
try {
    $required = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    foreach ($file in 'LICENSE','START.md','verify.ps1','checks/frames.bin','checks/scopes.pep','checks/boundaries.pep','checks/suites.jsonl',
             'brand/PePoLa/Logo/PePoLa.svg','brand/PePoLa/Logo/PePoLa-reversed.svg',
             'brand/PePoLa/Editor/pep.svg','brand/PePoLa/Editor/pep-small.svg',
             'integrations/editor/pepola-file-icons.vsix',
             'examples/scene/main.pep','examples/scene/motion.pep') {
        [void]$required.Add($file)
    }
    if ($windows) {
        [void]$required.Add('integrations/windows/file_icon.py')
        [void]$required.Add('integrations/windows/pep.ico')
    } else {
        [void]$required.Add('verify.sh')
        foreach ($file in 'Info.plist','PePoLaSource.icns','icon.sh','check.swift') {
            [void]$required.Add('integrations/macos/' + $file)
        }
    }
    foreach ($file in 'pepola','checks/decoder','checks/scopes') {
        [void]$required.Add($file + $suffix)
    }
    foreach ($program in 'buffer','core','counter','frame','message','previous','real','scene','ticks','transfer') {
        [void]$required.Add('bin/' + $program + $suffix)
        if ($program -ne 'scene') { [void]$required.Add('examples/' + $program + '.pep') }
    }
    $previous = ''
    $seenNames = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    foreach ($line in [IO.File]::ReadAllLines((Join-Path $PSScriptRoot 'SHA256SUMS'))) {
        if ($line -cnotmatch '^([0-9a-f]{64})  ([a-zA-Z0-9_./-]+)$') { throw 'Invalid manifest' }
        $expected = $Matches[1]
        $name = $Matches[2]
        if (!$required.Remove($name) -or [string]::CompareOrdinal($previous,$name) -ge 0) {
            throw "Unexpected, repeated or unordered kit member $name"
        }
        [void]$seenNames.Add($name)
        $previous = $name
        $actual = (Get-FileHash -LiteralPath (Join-Path $PSScriptRoot $name) -Algorithm SHA256).Hash
        if ($actual -ne $expected) { throw "Hash mismatch for $name" }
    }
    if ($required.Count) { throw 'Kit manifest is incomplete' }
    if ($Hosted) {
        $rootLen = $PSScriptRoot.TrimEnd('\','/').Length + 1
        foreach ($item in Get-ChildItem -LiteralPath $PSScriptRoot -Recurse -File) {
            $rel = $item.FullName.Substring($rootLen).Replace('\','/')
            if ($rel -cne 'SHA256SUMS' -and $rel -cne '.DS_Store' -and !$seenNames.Contains($rel)) {
                throw "Unexpected extra kit file $rel"
            }
        }
    }
    $tool = Join-Path $PSScriptRoot ('pepola' + $suffix)
    $suitePath = Join-Path $PSScriptRoot 'checks/suites.jsonl'
    $suites = [IO.File]::ReadAllLines($suitePath)
    if ($suites.Count -ne 10) { throw 'Expected ten suites' }
    $suiteIndex = 0
    $count = 0
    foreach ($name in 'core','ticks','transfer','counter','buffer','message','real','scene') {
        $path = 'examples/' + $name
        if ($name -ne 'scene') { $path += '.pep' }
        $result = Read-PePoLaSuite $tool $path $suites[$suiteIndex]
        $suiteIndex++
        if (!$result.ok -or !$result.complete -or $result.failed -ne 0) { throw "Tests failed for $name" }
        $count += $result.tests.Count
    }
    if ($count -ne 31) { throw "Expected 31 tests, saw $count" }
    $boundary = Read-PePoLaSuite $tool 'checks/boundaries.pep' $suites[9]
    if (!$boundary.ok -or !$boundary.complete -or $boundary.failed -ne 0 -or $boundary.tests.Count -ne 3) { throw 'Boundary mismatch' }
    $scopes = Read-PePoLaSuite $tool 'checks/scopes.pep' $suites[8]
    $sample = Read-PePoLaResult (Join-Path $PSScriptRoot ('checks/scopes' + $suffix)) @('3','1','--json')
    if (!$scopes.ok -or !$scopes.complete -or $scopes.tests.Count -ne 3 -or !$sample.ok -or
        $sample.steps -ne 82 -or $scopes.source_id -cne $sample.source_id -or
        $sample.value -cne 'snapshot(list(1,2),list(1,42),"edited")') { throw 'Scope mismatch' }
    $world = [string][char]0x4e16 + [char]0x754c
    $frame = '[2,255,2,1' + (',0' * 30) + '] 4'
    $examples = @(
        @{key='core';line='';value='42'}
        @{key='frame';line=$frame;value='0'}
        @{key='scene';line='4 0.5';value='vec3(5.0,2.0,1.0)'}
        @{key='buffer';line='1 38';value='42'}
        @{key='message';line=('"\"' + $world + '\""');value=('greeting("Hi, ' + $world + '",10,6)')}
        @{key='previous';line='42';value='some(41)'}
        @{key='ticks';line='5 2 8 100';value='42'}
        @{key='transfer';line='12 10 5';value='ok(7)'}
        @{key='counter';line='i32(42) i32(-1)';value='i32(42)'}
        @{key='real';line='1.001953125';value='1.00195312'}
    )
    foreach ($example in $examples) {
        $name = $example.key
        $path = 'examples/' + $name
        if ($name -ne 'scene') { $path += '.pep' }
        $line = '--json ' + $example.line
        $ref = Invoke-PePoLaCapture $tool ('run ' + $path + ' ' + $line)
        $actual = Invoke-PePoLaCapture (Join-Path $PSScriptRoot ('bin/' + $name + $suffix)) $line
        if (!$actual.result.ok -or ![string]::Equals($actual.raw,$ref.raw,[StringComparison]::Ordinal) -or $actual.result.value -cne $example.value) {
            throw "Result mismatch for $name"
        }
        if ($name -eq 'scene') { $scene = $actual.result }
    }
    if ($examples.Count -ne 10 -or $scene.steps -ne 245) { throw 'Missing or incorrect example' }
    Push-Location -LiteralPath (Join-Path $PSScriptRoot 'checks')
    try {
        $frames = Read-PePoLaResult (Join-Path (Get-Location).Path ('decoder' + $suffix)) @()
        if ($frames.cpu -cne $family -or $frames.rows -ne 11276 -or $frames.one_short -ne 11276 -or
            ($frames.repeat -join ',') -ne '20000,10000,30000') { throw 'Frame mismatch' }
    } finally { Pop-Location }
    $report = [ordered]@{processor=$device; os=[Environment]::OSVersion.VersionString; powershell=$PSVersionTable.PSVersion.ToString()
        tool_version=$scene.tool_version;compiler_sha256=(Get-FileHash -LiteralPath $tool).Hash.ToLowerInvariant()
        suite_sha256=(Get-FileHash -LiteralPath $suitePath).Hash.ToLowerInvariant()
        tests=$count;scopeTests=$scopes.tests.Count;boundaryTests=$boundary.tests.Count;binaries=$examples.Count;scene=$scene;frames=$frames}
    if ($Hosted) {
        $report['hosted'] = $true
        $report['cpu_vendor'] = $cpuVendor
    }
    if ($Build) { $report['local_build'] = Test-PePoLaBuilds $tool }
    $report | ConvertTo-Json -Depth 8
} finally { Pop-Location }
