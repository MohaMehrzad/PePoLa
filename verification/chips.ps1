# Use a file for the Intel PC. The local PowerShell rehearsal also checks stream input.
$disk = $false
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$utf8 = [Text.UTF8Encoding]::new($false,$true)
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
if ($cpu.Manufacturer -ne 'GenuineIntel' -or $cpu.Architecture -ne 9 -or
    $cpu.AddressWidth -ne 64 -or ![Environment]::Is64BitProcess) { throw 'Expected Intel x64' }
if ($disk) {
    $dest = Join-Path $PSScriptRoot 'result.json'
    if ([IO.File]::Exists($dest)) { throw 'Use a fresh folder' }
}
$dir = Join-Path ([IO.Path]::GetTempPath()) ('pepola-' + [guid]::NewGuid().ToString('N'))
$restoreEncoding = $false
$null = New-Item -Path $dir -ItemType Directory
try {
    $zip = Join-Path $dir 'tests.zip'
    if ($disk) { [IO.File]::Copy((Join-Path $PSScriptRoot 'tests.zip'),$zip) }
    else { [IO.File]::WriteAllBytes($zip, [Convert]::FromBase64String([Console]::In.ReadToEnd())) }
    $digest = (Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash
    if ($digest -ne 'ARCHIVE_SHA256') { throw 'Transfer mismatch' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($zip, $dir)
    $plan = Get-Content -LiteralPath (Join-Path $dir 'plan.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $hashes = @{}
    foreach ($item in $plan.files) {
        $actual = (Get-FileHash -LiteralPath (Join-Path $dir $item.name) -Algorithm SHA256).Hash
        if ($actual -ne $item.sha256) { throw 'File mismatch' }
        $hashes[$item.name] = $actual.ToLowerInvariant()
    }

    # Use an explicit BOM-free encoder where the runtime exposes one.
    # Windows PowerShell 5.1 instead obtains the encoding from the console.
    $explicitInput = $null -ne ([Diagnostics.ProcessStartInfo]::new()).PSObject.Properties['StandardInputEncoding']
    if (!$explicitInput) {
        try {
            $originalEncoding = [Console]::InputEncoding
            if ($originalEncoding.GetPreamble().Length) {
                [Console]::InputEncoding = $utf8
                $restoreEncoding = $true
            }
        } catch {
            throw 'Cannot select BOM-free child input on this console. Use the offline verifier from a Windows console.'
        }
    }
    function Get-RemainingMilliseconds($timer) {
        $remaining = 10000 - $timer.ElapsedMilliseconds
        if ($remaining -le 0) { throw 'Child I/O deadline reached' }
        return [int]$remaining
    }
    function Wait-ChildTask($task, $timer) {
        if (!$task.Wait((Get-RemainingMilliseconds $timer))) { throw 'Child I/O timed out' }
    }
    $results = @(foreach ($case in $plan.cases) {
        $path = Join-Path $dir $case.binary
        $p = [Diagnostics.Process]::new()
        $outBytes = [IO.MemoryStream]::new()
        $errBytes = [IO.MemoryStream]::new()
        $started = $false
        $output = ''
        $errors = ''
        $status = 'unavailable'
        try {
            $s = $p.StartInfo
            $s.FileName = $path
            $s.WorkingDirectory = $dir
            $s.Arguments = $case.cli
            $s.UseShellExecute = $false
            $s.RedirectStandardInput = $true
            $s.RedirectStandardOutput = $true
            $s.RedirectStandardError = $true
            if ($explicitInput) { $s.StandardInputEncoding = $utf8 }
            $s.StandardOutputEncoding = $utf8
            $s.StandardErrorEncoding = $utf8
            $timer = [Diagnostics.Stopwatch]::StartNew()
            $started = $p.Start()
            if (!$started) { throw 'Child failed to start' }
            $read = $p.StandardOutput.BaseStream.CopyToAsync($outBytes)
            $readErrors = $p.StandardError.BaseStream.CopyToAsync($errBytes)
            $stream = $p.StandardInput.BaseStream
            if ($case.input -or $case.shared) {
                if ($case.shared) {
                    # Reuse large fixed records across fuel cases. The full
                    # input digest includes any leading spaces at the line limit.
                    if ($case.shared -cnotmatch '^input-[0-9a-f]{64}\.bin$' -or
                        !$hashes.ContainsKey($case.shared)) { throw 'Unknown input fixture' }
                    $tail = [IO.File]::ReadAllBytes((Join-Path $dir $case.shared))
                    $spaces = [int]$case.spaces
                    if ($spaces -lt 0 -or $spaces + $tail.Length -gt 16777218) { throw 'Input length' }
                    if ($spaces) {
                        $data = [byte[]]::new($spaces + $tail.Length)
                        $prefix = [Text.Encoding]::ASCII.GetBytes(' ' * $spaces)
                        [Array]::Copy($prefix, $data, $spaces)
                        [Array]::Copy($tail, 0, $data, $spaces, $tail.Length)
                    } else { $data = $tail }
                    $hash = [Security.Cryptography.SHA256]::Create()
                    try { $identity = [BitConverter]::ToString($hash.ComputeHash($data)).Replace('-','') }
                    finally { $hash.Dispose() }
                    if ($identity -ne $case.input_sha256) { throw 'Recreated input mismatch' }
                } else { $data = [Convert]::FromBase64String($case.input) }
                $write = $stream.WriteAsync($data,0,$data.Length)
                Wait-ChildTask $write $timer
            }
            $stream.Close()
            if (!$p.WaitForExit((Get-RemainingMilliseconds $timer))) { throw 'Child timed out' }
            $status = $p.ExitCode
            Wait-ChildTask $read $timer
            Wait-ChildTask $readErrors $timer
            $output = $utf8.GetString($outBytes.ToArray())
            $errors = $utf8.GetString($errBytes.ToArray())
            if ($status -ne $case.exit -or $errors.Length) { throw 'Unexpected exit or stderr' }
            if (!$output.StartsWith('{') -or !$output.EndsWith([char]10) -or $output.Contains([char]13) -or
                $output.IndexOf([char]10) -ne $output.Length - 1) { throw 'Expected one LF-terminated JSON line' }
            @{index=$case.index;binary=$case.binary;exit=$status;result=($output | ConvertFrom-Json)}
        } catch {
            $note = $_.Exception.Message
            if ($started -and $p.HasExited) { $status = $p.ExitCode }
            $detail = ($errors + ' ' + $output).Trim()
            if ($detail.Length -gt 280) { $detail = $detail.Substring(0,280) }
            throw "PePoLa case $($case.index) $($case.binary) expected $($case.exit) got $status. $note $detail"
        } finally {
            try {
                if ($started -and !$p.HasExited) {
                    $p.Kill()
                    if (!$p.WaitForExit(2000)) { Write-Warning 'Child did not confirm exit' }
                }
            } finally { $p.Dispose(); $outBytes.Dispose(); $errBytes.Dispose() }
        }
    })
    $report = @{processor=$cpu.Name.Trim(); os=[Environment]::OSVersion.VersionString
        powershell=$PSVersionTable.PSVersion.ToString(); lf_records=$results.Count; archive=$digest.ToLowerInvariant(); files=$hashes; runs=$results}
} finally {
    try { Remove-Item -Recurse -Force -LiteralPath $dir }
    finally {
        if ($restoreEncoding) {
            try { [Console]::InputEncoding = $originalEncoding }
            catch { [Console]::Error.WriteLine('Could not restore console input encoding') }
        }
    }
}
if (Test-Path -LiteralPath $dir) { throw 'Cleanup failed' }
$report.cleaned = $true
$bytes = $utf8.GetBytes(($report | ConvertTo-Json -Depth 12 -Compress))
if ($disk) { $out = [IO.File]::Open($dest,[IO.FileMode]::CreateNew) }
else { $out = [Console]::OpenStandardOutput() }
try { $out.Write($bytes,0,$bytes.Length); $out.Flush() } finally { $out.Dispose() }
