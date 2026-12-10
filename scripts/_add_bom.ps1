param([string]$Path = "D:\Self\UniversalCrawler\scripts\smoke_saas.ps1")
$c = [IO.File]::ReadAllText($Path, [Text.Encoding]::UTF8)
[IO.File]::WriteAllText($Path, $c, [Text.UTF8Encoding]::new($true))
Write-Host "BOM added: $Path"