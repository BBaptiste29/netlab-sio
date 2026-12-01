<#
  Installation de NetLab SIO sur un PC Windows 10/11.
  Lancer par double-clic sur Installer.cmd (aucun droit administrateur requis,
  sauf pour l'option pare-feu, qui le demande à part).

  Options (pour les administrateurs / tests) :
    -Destination <dossier>  dossier d'installation (défaut : %USERPROFILE%\NetLab-SIO)
    -Yes                    répondre oui aux questions sauf pare-feu et installation de Python
    -NoShortcut -NoFirewall -NoLaunch
    -Uninstall              retire raccourcis, règle pare-feu et dossier installé
#>
param(
    [string]$Destination = (Join-Path $env:USERPROFILE 'NetLab-SIO'),
    [switch]$Yes,
    [switch]$NoShortcut,
    [switch]$NoFirewall,
    [switch]$NoLaunch,
    [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'
$Source   = $PSScriptRoot
$Port     = 8765
$RuleName = 'NetLab SIO (TCP 8765, réseaux privés)'
$Desktop  = [Environment]::GetFolderPath('Desktop')
$Links    = @(
    @{ Name = 'NetLab SIO.lnk';             Target = 'Lancer.cmd';        Desc = 'NetLab SIO, accessible à toute la salle' },
    @{ Name = 'Arrêter NetLab.lnk';         Target = 'Arreter-NetLab.cmd'; Desc = 'Arrête NetLab SIO s''il tourne encore' }
)
$OldLinks = @('NetLab SIO (réseau).lnk')   # raccourcis des versions précédentes, retirés à la mise à jour

function Say([string]$Text, [string]$Color = 'Gray') { Write-Host $Text -ForegroundColor $Color }
function Ask([string]$Question, [bool]$Default = $true, [switch]$Always) {
    if ($Yes -and -not $Always) { return $Default }
    $hint = if ($Default) { '[O/n]' } else { '[o/N]' }
    $r = Read-Host "$Question $hint"
    if ([string]::IsNullOrWhiteSpace($r)) { return $Default }
    return $r.Trim().ToLower().StartsWith('o') -or $r.Trim().ToLower().StartsWith('y')
}

# Renvoie le chemin de python.exe 3.10+ (en ignorant le faux python du Microsoft Store), sinon $null.
function Find-Python {
    $check = 'import sys; print(sys.executable) if sys.version_info >= (3, 10) else sys.exit(3)'
    foreach ($cmd in @(@('py', '-3'), @('python'), @('python3'))) {
        $exe = Get-Command $cmd[0] -ErrorAction SilentlyContinue
        if (-not $exe -or $exe.Source -like '*\WindowsApps\*') { continue }
        try {
            $pyArgs = @($cmd | Select-Object -Skip 1) + @('-c', $check)
            $out = & $exe.Source @pyArgs 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) { return ($out | Select-Object -Last 1).Trim() }
        } catch { }
    }
    return $null
}

function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}

function Invoke-Admin([string]$Command) {
    $p = Start-Process -FilePath 'powershell.exe' -Verb RunAs -Wait -PassThru `
        -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $Command)
    return $p.ExitCode -eq 0
}

Say ''
Say '=== NetLab SIO — installation ===' 'Cyan'

# ------------------------------------------------------------------ désinstallation
if ($Uninstall) {
    foreach ($l in @($Links) + @($OldLinks | ForEach-Object { @{ Name = $_ } })) {
        $f = Join-Path $Desktop $l.Name
        if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f -Force; Say "Raccourci supprimé : $($l.Name)" }
    }
    if (Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue) {
        if (Ask 'Supprimer la règle du pare-feu (droits administrateur demandés) ?' $true -Always) {
            if (Invoke-Admin "Remove-NetFirewallRule -DisplayName '$RuleName'") { Say 'Règle pare-feu supprimée.' 'Green' }
        }
    }
    $dest = [IO.Path]::GetFullPath($Destination)
    if ((Test-Path -LiteralPath (Join-Path $dest 'server.py')) -and $dest -ne [IO.Path]::GetFullPath($Source)) {
        if (Ask "Supprimer le dossier $dest ? (pensez à exporter vos labs avant)" $false -Always) {
            Remove-Item -LiteralPath $dest -Recurse -Force
            Say "Dossier supprimé : $dest" 'Green'
        }
    } elseif ($dest -eq [IO.Path]::GetFullPath($Source)) {
        Say "Le dossier $dest contient ce désinstallateur : supprimez-le à la main si besoin." 'Yellow'
    }
    Say 'Désinstallation terminée.' 'Green'
    return
}

# ------------------------------------------------------------------ 1. Python
Say ''
Say '1/4  Recherche de Python 3.10 ou plus récent…'
$python = Find-Python
if (-not $python) {
    Say 'Python 3.10+ est introuvable sur ce PC.' 'Yellow'
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if ($winget -and (Ask 'Installer Python 3.12 maintenant avec winget (pour cet utilisateur) ?' $true -Always)) {
        & $winget.Source install --exact --id Python.Python.3.12 --scope user --silent `
            --accept-package-agreements --accept-source-agreements
        Refresh-Path
        $python = Find-Python
    }
    if (-not $python) {
        Say ''
        Say 'Installez Python manuellement puis relancez Installer.cmd :' 'Yellow'
        Say '  https://www.python.org/downloads/  (cocher « Add python.exe to PATH »)' 'Yellow'
        Start-Process 'https://www.python.org/downloads/'
        exit 1
    }
}
Say "Python trouvé : $python" 'Green'

# ------------------------------------------------------------------ 2. copie des fichiers
Say ''
Say '2/4  Copie de l''application…'
foreach ($f in 'server.py', 'assistant.py', 'pdf_export.py', 'static\index.html', 'static\app.js', 'static\core.js', 'static\templates.js', 'static\style.css') {
    if (-not (Test-Path -LiteralPath (Join-Path $Source $f))) { throw "Fichier manquant dans le dossier source : $f" }
}
$dest = [IO.Path]::GetFullPath($Destination)
$src  = [IO.Path]::GetFullPath($Source)
if ($dest.TrimEnd('\') -eq $src.TrimEnd('\')) {
    Say "Installation sur place : $dest" 'Green'
} else {
    if ((Test-Path -LiteralPath (Join-Path $dest 'server.py')) -and -not (Ask "Une installation existe dans $dest. La mettre à jour ?" $true)) {
        Say 'Installation annulée.' 'Yellow'; exit 0
    }
    New-Item -ItemType Directory -Path (Join-Path $dest 'static') -Force | Out-Null
    New-Item -ItemType Directory -Path (Join-Path $dest 'tests') -Force | Out-Null
    $obsolete = Join-Path $dest 'Lancer-reseau.cmd'
    if (Test-Path -LiteralPath $obsolete) { Remove-Item -LiteralPath $obsolete -Force }
    $files = @('server.py', 'assistant.py', 'pdf_export.py', 'Lancer.cmd', 'Lancer.ps1', 'Installer.cmd', 'Desinstaller.cmd', 'install.ps1', 'arreter.ps1', 'Arreter-NetLab.cmd', 'README.md') +
             @(Get-ChildItem -LiteralPath (Join-Path $src 'static') -File | ForEach-Object { "static\$($_.Name)" }) +
             @(Get-ChildItem -LiteralPath (Join-Path $src 'tests') -File -ErrorAction SilentlyContinue | ForEach-Object { "tests\$($_.Name)" })
    foreach ($f in $files) {
        $from = Join-Path $src $f
        if (Test-Path -LiteralPath $from) { Copy-Item -LiteralPath $from -Destination (Join-Path $dest $f) -Force }
    }
    Say "Copié dans : $dest" 'Green'
}
# Une ancienne version encore ouverte garderait l'ancien code en mémoire : on l'arrête.
& (Join-Path $dest 'arreter.ps1') -Quiet
# Vérifie que le serveur démarre (syntaxe, version de Python)
& $python -B (Join-Path $dest 'server.py') --help | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'server.py ne démarre pas avec ce Python.' }

# ------------------------------------------------------------------ 3. raccourcis
Say ''
Say '3/4  Raccourcis sur le Bureau…'
foreach ($old in $OldLinks) {
    $f = Join-Path $Desktop $old
    if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f -Force; Say "Ancien raccourci retiré : $old" }
}
if ($NoShortcut -or -not (Ask 'Créer les raccourcis « NetLab SIO » et « Arrêter NetLab » sur le Bureau ?' $true)) {
    Say 'Raccourcis ignorés.'
} else {
    $shell = New-Object -ComObject WScript.Shell
    foreach ($l in $Links) {
        $lnk = $shell.CreateShortcut((Join-Path $Desktop $l.Name))
        $lnk.TargetPath = Join-Path $dest $l.Target
        $lnk.WorkingDirectory = $dest
        $lnk.Description = $l.Desc
        $lnk.IconLocation = "$env:SystemRoot\System32\shell32.dll,18"
        $lnk.Save()
        Say "Raccourci créé : $($l.Name)" 'Green'
    }
}

# ------------------------------------------------------------------ 4. pare-feu (mode réseau)
Say ''
Say '4/4  Pare-feu (pour que les PC de la salle puissent ouvrir NetLab)…'
if ($NoFirewall) {
    Say 'Pare-feu ignoré.'
} elseif (Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue) {
    Say 'Règle pare-feu déjà présente.' 'Green'
} elseif (Ask "Autoriser les PC du réseau local à joindre NetLab (port $Port, réseaux PRIVÉS seulement, droits administrateur demandés) ?" $true -Always) {
    $cmd = "New-NetFirewallRule -DisplayName '$RuleName' -Direction Inbound -Action Allow -Protocol TCP " +
           "-LocalPort $Port -Profile Private -RemoteAddress LocalSubnet -Program '$python' | Out-Null"
    if (Invoke-Admin $cmd) { Say 'Règle pare-feu créée (réseaux privés, sous-réseau local).' 'Green' }
    else { Say 'Règle non créée (droits refusés ?).' 'Yellow' }
    $public = Get-NetConnectionProfile -ErrorAction SilentlyContinue | Where-Object NetworkCategory -eq 'Public'
    if ($public) {
        Say "Attention : le réseau « $($public[0].InterfaceAlias) » est classé Public : la règle ne s'y applique pas." 'Yellow'
        Say 'Si c''est le réseau de la salle : Paramètres > Réseau et Internet > Ethernet > Profil réseau : Privé.' 'Yellow'
    }
} else {
    Say 'Pare-feu inchangé : les autres PC risquent d''être bloqués (relancer Installer.cmd pour l''ajouter).' 'Yellow'
}

Say ''
Say '=== Installation terminée ===' 'Cyan'
Say "Dossier : $dest"
Say 'Lancer : raccourci « NetLab SIO ». La fenêtre affiche l''adresse à donner aux élèves.'
if (-not $NoLaunch -and (Ask 'Lancer NetLab SIO maintenant ?' $true)) {
    Start-Process -FilePath (Join-Path $dest 'Lancer.cmd') -WorkingDirectory $dest
}
