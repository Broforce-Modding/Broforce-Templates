# PowerShell tab completion for broforce-tools (bt)
# Add to your PowerShell profile: . "/path/to/broforce-tools-completion.ps1"

function _bt_get_projects {
    param([string]$Mode)
    try {
        $output = bt __complete $Mode 2>$null
        if ($output) {
            return ($output -split "`n" | Where-Object { $_ -ne '' })
        }
    } catch {}
    return @()
}

function _bt_complete_list {
    param(
        [string[]]$Candidates,
        [string]$WordToComplete,
        [string]$Type = 'ParameterValue'
    )
    $Candidates | Where-Object { $_ -like "$WordToComplete*" } | ForEach-Object {
        $text = if ($_ -match '\s') { "`"$_`"" } else { $_ }
        [System.Management.Automation.CompletionResult]::new($text, $_, $Type, $_)
    }
}

function _bt_complete_paths {
    param([string]$WordToComplete, [switch]$Files)
    $word = $WordToComplete.Trim('"', "'")
    $cut = $word.LastIndexOfAny([char[]]@('/', '\'))
    $prefix = if ($cut -ge 0) { $word.Substring(0, $cut + 1) } else { '' }
    $leaf = $word.Substring($cut + 1)
    $searchDir = if ($prefix) { $prefix } else { '.' }
    if ($searchDir -like '~*') { $searchDir = $HOME + $searchDir.Substring(1) }
    $sep = if ($cut -ge 0) { $word[$cut] } else { [System.IO.Path]::DirectorySeparatorChar }
    try {
        $items = Get-ChildItem -LiteralPath $searchDir -Directory:(-not $Files) -Force:($leaf -like '.*') -ErrorAction Stop
    } catch { return }
    $items | Where-Object { $_.Name.StartsWith($leaf, [System.StringComparison]::OrdinalIgnoreCase) } | ForEach-Object {
        $isDir = $_.PSIsContainer
        $path = if ($isDir) { "$prefix$($_.Name)$sep" } else { "$prefix$($_.Name)" }
        $text = if ($path -match "[\s']") { "'" + ($path -replace "'", "''") + "'" } else { $path }
        $type = if ($isDir) { 'ProviderContainer' } else { 'ProviderItem' }
        [System.Management.Automation.CompletionResult]::new($text, $path, $type, $path)
    }
}

function _bt_complete {
    param($wordToComplete, $commandAst, $cursorPosition)

    $tokens = @($commandAst.CommandElements | ForEach-Object { $_.Extent.Text })

    # Cursor past the last element means a new, empty word is being completed
    if ($cursorPosition -gt $commandAst.Extent.EndOffset) {
        $wordToComplete = ''
        $tokens += ''
    }
    $tokenCount = $tokens.Count

    $commands = @('create', 'init-thunderstore', 'package', 'unreleased', 'compat-check', 'doctor', 'update-build-files', 'init-repo', 'changelog', 'config', 'deps', 'list', 'search', 'install', 'stamp', 'log')
    $globalFlags = @('--help', '-h', '--clear-cache', '--version')

    # Position 1: complete commands and global flags
    if ($tokenCount -le 2) {
        _bt_complete_list -Candidates ($commands + $globalFlags) -WordToComplete $wordToComplete -Type 'ParameterName'
        return
    }

    $subcommand = $tokens[1]
    $prev = $tokens[$tokenCount - 2]

    switch ($subcommand) {
        'create' {
            if ($prev -eq '-t' -or $prev -eq '--type') {
                _bt_complete_list @('mod', 'bro', 'wardrobe', 'json-bro') $wordToComplete
            } elseif ($prev -eq '-o' -or $prev -eq '--output-repo') {
                _bt_complete_list (_bt_get_projects 'repos') $wordToComplete
                _bt_complete_paths $wordToComplete
            } elseif ($prev -eq '--game-path') {
                _bt_complete_paths $wordToComplete
            } elseif ($wordToComplete -like '-*') {
                $flags = @('-t', '--type', '-n', '--name', '-a', '--author', '-o', '--output-repo',
                           '-r', '--with-rocketlib', '-y', '--non-interactive', '--no-thunderstore', '--game-path', '--no-license', '--help', '-h')
                _bt_complete_list $flags $wordToComplete 'ParameterName'
            }
        }
        'init-thunderstore' {
            if ($prev -in @('-n', '--namespace', '-d', '--description', '-w', '--website-url', '-p', '--package-name')) {
                return
            } elseif ($wordToComplete -like '-*') {
                $flags = @('-y', '--non-interactive', '-n', '--namespace', '-d', '--description',
                           '-w', '--website-url', '-p', '--package-name', '--all-repos', '--help', '-h')
                _bt_complete_list $flags $wordToComplete 'ParameterName'
            } else {
                _bt_complete_list (_bt_get_projects 'init') $wordToComplete
            }
        }
        'package' {
            if ($prev -eq '--version' -or $prev -eq '--package') {
                return
            } elseif ($wordToComplete -like '-*') {
                $flags = @('-y', '--non-interactive', '--version', '--all-repos',
                           '--allow-outdated-changelog', '--overwrite', '--update-deps',
                           '--no-update-deps', '--add-missing-deps', '--no-add-missing-deps',
                           '--keep-unreleased', '--check', '--json', '--help', '-h')
                _bt_complete_list $flags $wordToComplete 'ParameterName'
            } else {
                _bt_complete_list (_bt_get_projects 'package') $wordToComplete
            }
        }
        'unreleased' {
            if ($prev -eq '--package') {
                _bt_complete_list (_bt_get_projects 'package') $wordToComplete
            } elseif ($wordToComplete -like '-*') {
                $flags = @('-y', '--non-interactive', '--all-repos', '--package-all', '--package',
                           '--allow-outdated-changelog', '--overwrite', '--keep-unreleased', '--update-deps',
                           '--no-update-deps', '--add-missing-deps', '--no-add-missing-deps', '--json', '--help', '-h')
                _bt_complete_list $flags $wordToComplete 'ParameterName'
            }
        }
        'compat-check' {
            if ($prev -eq '--corpus' -or $prev -eq '--libs') {
                _bt_complete_paths $wordToComplete
            } elseif ($prev -eq '--with') {
                _bt_complete_paths $wordToComplete -Files
            } elseif ($wordToComplete -like '-*') {
                _bt_complete_list @('--corpus', '--with', '--libs', '--help', '-h') $wordToComplete 'ParameterName'
            } else {
                _bt_complete_list (_bt_get_projects 'package') $wordToComplete
            }
        }
        'doctor' {
            if ($wordToComplete -like '-*') {
                _bt_complete_list @('--json', '--help', '-h') $wordToComplete 'ParameterName'
            }
        }
        'update-build-files' {
            if ($wordToComplete -like '-*') {
                _bt_complete_list @('--dry-run', '--force', '--overwrite', '--help', '-h') $wordToComplete 'ParameterName'
            }
        }
        'init-repo' {
            if ($wordToComplete -like '-*') {
                _bt_complete_list @('--game-path', '--no-license', '--help', '-h') $wordToComplete 'ParameterName'
            } else {
                _bt_complete_paths $wordToComplete
            }
        }
        'install' {
            if ($prev -eq '--version' -or $prev -eq '--profile') {
                return
            } elseif ($wordToComplete -like '-*') {
                _bt_complete_list @('--version', '--profile', '--help', '-h') $wordToComplete 'ParameterName'
            }
        }
        'log' {
            if ($prev -in @('--profile', '--tail', '--mod')) {
                return
            } elseif ($wordToComplete -like '-*') {
                _bt_complete_list @('--profile', '--tail', '--mod', '-f', '--follow', '--help', '-h') $wordToComplete 'ParameterName'
            }
        }
        'deps' {
            if ($wordToComplete -like '-*') {
                $flags = @('-r', '--refresh', '--json', '--help', '-h')
                _bt_complete_list $flags $wordToComplete 'ParameterName'
            }
        }
        'list' {
            if ($wordToComplete -like '-*') {
                _bt_complete_list @('--all-repos', '--json', '--help', '-h') $wordToComplete 'ParameterName'
            }
        }
        'search' {
            if ($wordToComplete -like '-*') {
                _bt_complete_list @('--json', '--help', '-h') $wordToComplete 'ParameterName'
            }
        }
        'stamp' {
            if ($tokenCount -le 3) {
                _bt_complete_list @('resolve', 'remap', 'reconcile', '--help', '-h') $wordToComplete 'ParameterName'
            } elseif ($wordToComplete -like '-*') {
                _bt_complete_list @('--help', '-h') $wordToComplete 'ParameterName'
            } else {
                _bt_complete_paths $wordToComplete -Files
            }
        }
        'changelog' {
            # Position 2: complete changelog subcommands
            if ($tokenCount -le 3) {
                _bt_complete_list @('add', 'show', 'edit', '--help', '-h') $wordToComplete 'ParameterName'
            } else {
                $changelogSub = $tokens[2]
                if ($changelogSub -in @('add', 'show', 'edit')) {
                    $positional = @($tokens[3..($tokenCount - 2)] | Where-Object { $_ -and $_ -notlike '-*' }).Count
                    if ($tokenCount -le 4) { $positional = 0 }
                    if ($wordToComplete -like '-*') {
                        $flags = @('-y', '--non-interactive', '--all-repos', '--help', '-h')
                        _bt_complete_list $flags $wordToComplete 'ParameterName'
                    } elseif ($positional -eq 0) {
                        _bt_complete_list (_bt_get_projects 'package') $wordToComplete
                    }
                }
            }
        }
        'config' {
            if ($tokenCount -le 3) {
                _bt_complete_list @('show', 'path', 'edit', 'set', 'add-repo', 'remove-repo', 'init', '--help', '-h') $wordToComplete 'ParameterName'
            } else {
                $configSub = $tokens[2]
                switch ($configSub) {
                    'set' {
                        if ($tokenCount -le 4) {
                            $keys = @('repos_parent', 'release_dir', 'templates_dir', 'defaults.namespace', 'defaults.website_url')
                            _bt_complete_list $keys $wordToComplete
                        }
                    }
                    'add-repo' {
                        if ($tokenCount -le 4) {
                            _bt_complete_paths $wordToComplete
                        }
                    }
                    'remove-repo' {
                        if ($tokenCount -le 4) {
                            _bt_complete_list (_bt_get_projects 'repos') $wordToComplete
                        }
                    }
                    'init' {
                        if ($wordToComplete -like '-*') {
                            _bt_complete_list @('-y', '--non-interactive', '--help', '-h') $wordToComplete 'ParameterName'
                        }
                    }
                }
            }
        }
    }
}

Register-ArgumentCompleter -Native -CommandName @('broforce-tools', 'bt') -ScriptBlock {
    param($wordToComplete, $commandAst, $cursorPosition)

    $results = @(_bt_complete $wordToComplete $commandAst $cursorPosition)
    if ($results.Count -eq 0) {
        # With no candidates PowerShell falls back to file names. Returning one empty string
        # suppresses that fallback from PowerShell 7.7; earlier versions throw on it, so they keep the fallback.
        $v = $PSVersionTable.PSVersion
        if ($v.Major -gt 7 -or ($v.Major -eq 7 -and $v.Minor -ge 7)) {
            return ''
        }
        return
    }
    $results
}
