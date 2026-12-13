param(
    [string]$DesktopDirectory,
    [switch]$ResolveDesktopOnly
)

$ErrorActionPreference = 'Stop'
if (-not $DesktopDirectory) {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class ImageToolboxKnownFolder {
    [DllImport("shell32.dll")]
    private static extern int SHGetKnownFolderPath(ref Guid id, uint flags, IntPtr token, out IntPtr path);
    public static string Desktop() {
        Guid id = new Guid("B4BFCC3A-DB2C-424C-B029-7FE99A87C641");
        IntPtr path;
        int result = SHGetKnownFolderPath(ref id, 0x4000, IntPtr.Zero, out path);
        try {
            Marshal.ThrowExceptionForHR(result);
            return Marshal.PtrToStringUni(path);
        } finally {
            if (path != IntPtr.Zero) Marshal.FreeCoTaskMem(path);
        }
    }
}
'@
    $DesktopDirectory = [ImageToolboxKnownFolder]::Desktop()
}
if ($ResolveDesktopOnly) {
    Write-Output $DesktopDirectory
    exit
}
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\pythonw.exe'
$main = Join-Path $projectRoot 'main.py'
$icon = Join-Path $projectRoot 'assets\icons\icon.ico'

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Run install.bat before creating the shortcut.'
}
if (-not (Test-Path -LiteralPath $icon -PathType Leaf)) {
    throw 'The Image Toolbox ICO file is missing.'
}
if (-not $DesktopDirectory -or -not (Test-Path -LiteralPath $DesktopDirectory -PathType Container)) {
    throw 'The Windows desktop directory could not be found.'
}

$destination = Join-Path $DesktopDirectory 'Image Toolbox.lnk'
$shell = New-Object -ComObject WScript.Shell
$exists = Test-Path -LiteralPath $destination
if ($exists) {
    $inspection = Join-Path ([IO.Path]::GetTempPath()) ('ImageToolbox-' + [Guid]::NewGuid().ToString('N') + '.lnk')
    try {
        [IO.File]::Copy($destination, $inspection, $false)
        $current = $shell.CreateShortcut($inspection)
        if ($current.TargetPath -ne $python -or $current.Arguments -ne ('"' + $main + '"') -or
            $current.WorkingDirectory -ne $projectRoot) {
            throw 'An unrelated Image Toolbox shortcut already exists at the destination.'
        }
        if ($current.IconLocation -eq ($icon + ',0')) {
            Write-Output $destination
            exit
        }
    } finally {
        if (Test-Path -LiteralPath $inspection) { Remove-Item -LiteralPath $inspection }
    }
}
$staging = Join-Path ([IO.Path]::GetTempPath()) ('ImageToolbox-' + [Guid]::NewGuid().ToString('N') + '.lnk')
try {
    $shortcut = $shell.CreateShortcut($staging)
    $shortcut.TargetPath = $python
    $shortcut.Arguments = '"' + $main + '"'
    $shortcut.WorkingDirectory = $projectRoot
    $shortcut.IconLocation = $icon + ',0'
    $shortcut.Description = 'Image Toolbox'
    $shortcut.Save()
    [IO.File]::Copy($staging, $destination, $exists)
} finally {
    if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging }
}
Write-Output $destination
