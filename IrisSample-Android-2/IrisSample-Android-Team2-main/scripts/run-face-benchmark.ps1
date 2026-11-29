param(
    [string]$AvdName = 'Medium_Phone_API_37.0',
    [string]$TestClass = 'com.iritech.irissample.FaceBenchmarkTest',
    [string]$ResultsRoot = 'docs/benchmark-results',
    [string]$GpuMode = 'swiftshader_indirect',
    [int]$BootTimeoutSeconds = 180,
    [int]$SettleSeconds = 30,
    [string]$FacesDir = '',
    [switch]$SkipEmulatorStart,
    [switch]$SkipAppClear,
    [switch]$KeepEmulator,
    [switch]$ShowWindow,
    [switch]$AdbInstrumentation
)

$ErrorActionPreference = 'Continue'

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $repoRoot

function Resolve-SdkPath {
    $localProperties = Join-Path $repoRoot 'local.properties'
    if (Test-Path -LiteralPath $localProperties) {
        foreach ($line in Get-Content -LiteralPath $localProperties) {
            if ($line -match '^\s*sdk\.dir\s*=\s*(.+)$') {
                $candidate = $Matches[1].Trim().Replace('\\', '\').Replace('\:', ':')
                if (Test-Path -LiteralPath $candidate) { return $candidate }
            }
        }
    }
    if ($env:ANDROID_HOME -and (Test-Path -LiteralPath $env:ANDROID_HOME)) { return $env:ANDROID_HOME }
    if ($env:ANDROID_SDK_ROOT -and (Test-Path -LiteralPath $env:ANDROID_SDK_ROOT)) { return $env:ANDROID_SDK_ROOT }
    $defaultSdk = Join-Path $env:LOCALAPPDATA 'Android\Sdk'
    if (Test-Path -LiteralPath $defaultSdk) { return $defaultSdk }
    throw 'Android SDK not found. Set sdk.dir in local.properties or ANDROID_HOME.'
}

$sdk = Resolve-SdkPath
$adb = Join-Path $sdk 'platform-tools\adb.exe'
$emulator = Join-Path $sdk 'emulator\emulator.exe'
$gradlew = Join-Path $repoRoot 'gradlew.bat'

if (-not (Test-Path -LiteralPath $adb)) { throw "adb not found: $adb" }
if (-not (Test-Path -LiteralPath $gradlew)) { throw "gradlew not found: $gradlew" }

function Get-ConnectedDevices {
    $devices = @()
    foreach ($line in (& $adb devices)) {
        if ($line -match '^(\S+)\s+device$') { $devices += $Matches[1] }
    }
    return $devices
}

function Wait-ForBoot {
    param([string]$Serial)
    $deadline = (Get-Date).AddSeconds($BootTimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if ($emulatorProcess -and $emulatorProcess.HasExited) {
            throw "Emulator exited before boot completed (exit code $($emulatorProcess.ExitCode))."
        }
        $boot = (& $adb -s $Serial shell getprop sys.boot_completed 2>$null) -join ''
        if ($boot.Trim() -eq '1') { return }
        Start-Sleep -Seconds 2
    }
    throw "Emulator $Serial did not finish booting within $BootTimeoutSeconds seconds."
}

$emulatorProcess = $null
$startedEmulator = $false
$devices = @(Get-ConnectedDevices)

if ($devices.Count -gt 0) {
    $serial = @($devices | Where-Object { $_ -like 'emulator-*' } | Select-Object -First 1) | Select-Object -First 1
    if (-not $serial) { $serial = $devices[0] }
} elseif ($SkipEmulatorStart) {
    throw 'No connected device and -SkipEmulatorStart was specified.'
} else {
    if (-not (Test-Path -LiteralPath $emulator)) { throw "emulator not found: $emulator" }
    $emulatorArgs = @(
        '-avd', $AvdName,
        '-no-snapshot-load',
        '-no-snapshot-save',
        '-no-boot-anim',
        '-no-audio',
        '-gpu', $GpuMode
    )
    if (-not $ShowWindow) { $emulatorArgs += '-no-window' }
    Write-Host "Starting emulator $AvdName ..."
    $emulatorProcess = Start-Process -FilePath $emulator -ArgumentList $emulatorArgs -PassThru
    $startedEmulator = $true

    $deadline = (Get-Date).AddSeconds($BootTimeoutSeconds)
    $serial = $null
    while ((Get-Date) -lt $deadline -and -not $serial) {
        Start-Sleep -Seconds 2
        $serial = Get-ConnectedDevices | Where-Object { $_ -like 'emulator-*' } | Select-Object -First 1
    }
    if (-not $serial) { throw "No emulator device appeared within $BootTimeoutSeconds seconds." }
}

Write-Host "Using device $serial"
Wait-ForBoot -Serial $serial

& $adb -s $serial shell input keyevent KEYCODE_WAKEUP | Out-Null
& $adb -s $serial shell wm dismiss-keyguard | Out-Null
& $adb -s $serial shell settings put global window_animation_scale 0 | Out-Null
& $adb -s $serial shell settings put global transition_animation_scale 0 | Out-Null
& $adb -s $serial shell settings put global animator_duration_scale 0 | Out-Null
& $adb -s $serial shell cmd connectivity airplane-mode enable 2>&1 | Out-Null
if ($SettleSeconds -gt 0) {
    Write-Host "Waiting $SettleSeconds seconds for the host/emulator to settle ..."
    Start-Sleep -Seconds $SettleSeconds
}
if (-not $SkipAppClear) {
    & $adb -s $serial shell pm clear com.iritech.android.irissample 2>&1 | Out-Null
}
if ($FacesDir) {
    $facesPath = (Resolve-Path -LiteralPath $FacesDir).Path
    $deviceFacesDir = '/sdcard/Android/data/com.iritech.android.irissample/files/benchmark_faces'
    & $adb -s $serial shell rm -rf $deviceFacesDir 2>&1 | Out-Null
    & $adb -s $serial shell mkdir -p $deviceFacesDir 2>&1 | Out-Null
    Get-ChildItem -LiteralPath $facesPath -File | ForEach-Object {
        & $adb -s $serial push $_.FullName "$deviceFacesDir/" 2>&1 | Out-Null
    }
}
& $adb -s $serial logcat -c 2>&1 | Out-Null

$commit = (& git rev-parse --short HEAD).Trim()
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$outDir = Join-Path $repoRoot (Join-Path $ResultsRoot "$stamp-$commit")
New-Item -ItemType Directory -Path $outDir -Force | Out-Null

$cpuName = (Get-CimInstance Win32_Processor | Select-Object -First 1).Name
$hostRamGb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
$emulatorVersion = ($(if (Test-Path -LiteralPath $emulator) { & $emulator -version 2>&1 } else { 'not found' }) | Select-Object -First 1)
$avdReportedName = (& $adb -s $serial emu avd name 2>$null | Select-Object -First 1)
$avdMetadata = if ($serial -like 'emulator-*' -and -not [string]::IsNullOrWhiteSpace($avdReportedName)) { $avdReportedName } else { 'n/a' }
$gitBranch = (& git rev-parse --abbrev-ref HEAD).Trim()
if ([string]::IsNullOrWhiteSpace($gitBranch)) { $gitBranch = 'detached' }
$metadata = @(
    "timestamp=$stamp",
    "git_commit=$commit",
    "git_branch=$gitBranch",
    "avd=$avdMetadata",
    "avd_reported=$avdReportedName",
    "device_serial=$serial",
    "gpu_mode=$GpuMode",
    "settle_seconds=$SettleSeconds",
    "faces_dir=$FacesDir",
    "app_cleared=$(-not $SkipAppClear)",
    "test_class=$TestClass",
    "test_runner=$(if ($AdbInstrumentation) { 'adb-instrumentation' } else { 'gradle-connected' })",
    "host_cpu=$cpuName",
    "host_ram_gb=$hostRamGb",
    "emulator_version=$emulatorVersion"
)
$metadata | Out-File -FilePath (Join-Path $outDir 'metadata.txt') -Encoding utf8

& $adb -s $serial shell getprop | Out-File -FilePath (Join-Path $outDir 'device-getprop.txt') -Encoding utf8
& $adb -s $serial shell dumpsys battery | Out-File -FilePath (Join-Path $outDir 'battery-before.txt') -Encoding utf8
& $adb -s $serial shell dumpsys meminfo com.iritech.android.irissample | Out-File -FilePath (Join-Path $outDir 'meminfo-before.txt') -Encoding utf8

$env:ANDROID_SERIAL = $serial
Write-Host "Running $TestClass ..."
if ($AdbInstrumentation) {
    $appApk = Join-Path $repoRoot 'app\build\outputs\apk\debug\app-debug.apk'
    $testApk = Join-Path $repoRoot 'app\build\outputs\apk\androidTest\debug\app-debug-androidTest.apk'
    & $gradlew ':app:assembleDebug' ':app:assembleDebugAndroidTest' --console=plain 2>&1 |
        Tee-Object -FilePath (Join-Path $outDir 'build.log')
    if ($LASTEXITCODE -ne 0) { throw 'Failed to build APKs.' }

    foreach ($apk in @($appApk, $testApk)) {
        $installOutput = & $adb -s $serial install -r -t -g -i com.android.vending $apk 2>&1
        $installOutput | Tee-Object -FilePath (Join-Path $outDir 'adb-install.log') -Append
        if ($LASTEXITCODE -ne 0 -or ($installOutput -join "`n") -match 'Failure \[') {
            throw "Failed to install $apk"
        }
    }

    $instrumentOutput = & $adb -s $serial shell am instrument -w -e class $TestClass `
        com.iritech.android.irissample.test/androidx.test.runner.AndroidJUnitRunner 2>&1
    $exitCode = $LASTEXITCODE
    $instrumentOutput | Tee-Object -FilePath (Join-Path $outDir 'instrumentation.log')
    if (($instrumentOutput -join "`n") -match 'FAILURES!!!|INSTRUMENTATION_FAILED|Process crashed') {
        $exitCode = 1
    }
} else {
    & $gradlew ':app:connectedDebugAndroidTest' "-Pandroid.testInstrumentationRunnerArguments.class=$TestClass" 2>&1 |
        Tee-Object -FilePath (Join-Path $outDir 'gradle-test.log')
    $exitCode = $LASTEXITCODE
}

& $adb -s $serial logcat -d -v threadtime -s 'AI_BENCHMARK:I' 'TestRunner:I' 'AndroidJUnitRunner:I' '*:S' |
    Out-File -FilePath (Join-Path $outDir 'logcat-benchmark.txt') -Encoding utf8
& $adb -s $serial shell dumpsys meminfo com.iritech.android.irissample | Out-File -FilePath (Join-Path $outDir 'meminfo-after.txt') -Encoding utf8
& $adb -s $serial shell dumpsys battery | Out-File -FilePath (Join-Path $outDir 'battery-after.txt') -Encoding utf8

if (-not $AdbInstrumentation) {
    $testResults = Join-Path $repoRoot 'app\build\outputs\androidTest-results\connected\debug'
    if (Test-Path -LiteralPath $testResults) {
        Get-ChildItem -LiteralPath $testResults -File -Filter '*.xml' -ErrorAction SilentlyContinue |
            Copy-Item -Destination $outDir -Force -ErrorAction SilentlyContinue
        $testProto = Join-Path $testResults 'test-result.pb'
        if (Test-Path -LiteralPath $testProto) {
            Copy-Item -LiteralPath $testProto -Destination $outDir -Force -ErrorAction SilentlyContinue
        }
    }
}

if ($startedEmulator -and -not $KeepEmulator) {
    & $adb -s $serial emu kill | Out-Null
}

Write-Host "Benchmark results: $outDir"
if ($exitCode -ne 0) { exit $exitCode }
