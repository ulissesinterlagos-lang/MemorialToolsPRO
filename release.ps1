$ErrorActionPreference = "Stop"

Write-Host "[1/4] Validando sintaxe e rodando testes..." -ForegroundColor Cyan
uv run python -m compileall -q .
if (Test-Path "tests") {
    uv run pytest -q
}

Write-Host "[2/4] Salvando código no GitHub..." -ForegroundColor Cyan
git add .
if (-not (git diff --staged --quiet)) {
    $msg = if ($args[0]) { $args[0] } else { "feat(local): atualizacao VitaCAD" }
    git commit -m $msg
    git push
}

Write-Host "[3/4] Compilando VitaCAD.exe localmente..." -ForegroundColor Cyan
uv run pyinstaller --noconfirm --onefile --windowed --name "VitaCAD" main.py

Write-Host "[4/4] Publicando VitaCAD.exe na Release..." -ForegroundColor Cyan
gh release view latest-build 2>$null
if ($LASTEXITCODE -ne 0) {
    gh release create latest-build --title "Última Compilação (VitaCAD)" --notes "Build local VitaCAD"
}
gh release upload latest-build dist/VitaCAD.exe --clobber

Write-Host "Pronto! Código salvo e VitaCAD.exe atualizado." -ForegroundColor Green
