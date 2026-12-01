param([Parameter(Mandatory = $true)][string]$Apk)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $Apk).Path)
$invalid = 0
try {
    foreach ($entry in $zip.Entries) {
        if ($entry.FullName -notmatch '^lib/(arm64-v8a|x86_64)/.*\.so$') { continue }
        $stream = $entry.Open()
        $memory = New-Object System.IO.MemoryStream
        try { $stream.CopyTo($memory); $bytes = $memory.ToArray() }
        finally { $stream.Dispose(); $memory.Dispose() }
        if ($bytes[4] -ne 2) { throw "Expected ELF64: $($entry.FullName)" }
        $offset = [BitConverter]::ToInt64($bytes, 32)
        $size = [BitConverter]::ToUInt16($bytes, 54)
        $count = [BitConverter]::ToUInt16($bytes, 56)
        $alignments = @()
        $valid = $true
        for ($i = 0; $i -lt $count; $i++) {
            $header = [int]($offset + $i * $size)
            if ([BitConverter]::ToUInt32($bytes, $header) -ne 1) { continue }
            $alignment = [BitConverter]::ToInt64($bytes, $header + 48)
            $fileOffset = [BitConverter]::ToInt64($bytes, $header + 8)
            $address = [BitConverter]::ToInt64($bytes, $header + 16)
            $alignments += $alignment
            if ($alignment -lt 16384 -or ($fileOffset % 16384) -ne ($address % 16384)) { $valid = $false }
        }
        if ($alignments.Count -eq 0) { $valid = $false }
        if (!$valid) { $invalid++ }
        [PSCustomObject]@{ Library = $entry.FullName; LoadAlignment = ($alignments -join ','); Supports16KB = $valid }
    }
} finally { $zip.Dispose() }
if ($invalid -gt 0) { throw "$invalid native libraries do not support 16 KB pages" }
