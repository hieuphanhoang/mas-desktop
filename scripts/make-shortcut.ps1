# Makes a "MAS Desktop" shortcut that starts the app without a console window.
param([string]$Folder = (Split-Path $PSScriptRoot))

$app = Split-Path $PSScriptRoot
$electron = Join-Path $app 'node_modules\electron\dist\electron.exe'
if (-not (Test-Path $electron) -or -not (Test-Path (Join-Path $app 'dist\main.js'))) {
    throw 'Do the set-up steps in README.md first.'
}

$link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $Folder 'MAS Desktop.lnk'))
$link.TargetPath = $electron
$link.Arguments = '"{0}"' -f $app
$link.WorkingDirectory = $app
$link.IconLocation = Join-Path $app 'assets\icon.ico'
$link.Save()
"Made $($link.FullName)"
