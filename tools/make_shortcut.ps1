# Puts the ShortsFactory icon on the desktop. Run it again if the project folder moves.
$root = Split-Path $PSScriptRoot
$desktop = [Environment]::GetFolderPath('Desktop')
$link = (New-Object -ComObject WScript.Shell).CreateShortcut("$desktop\ShortsFactory.lnk")
$link.TargetPath = "$root\.venv\Scripts\pythonw.exe"
$link.Arguments = "`"$root\tools\open_app.pyw`""
$link.WorkingDirectory = $root
$link.IconLocation = "$root\assets\app_icon.ico"
$link.Description = "Open ShortsFactory"
$link.Save()
Write-Output "$desktop\ShortsFactory.lnk"
