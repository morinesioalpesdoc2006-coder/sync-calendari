# Avvia il cruscotto delle prenotazioni (dati VERI) e lo apre nel browser.
# Lo lancia l'icona "Prenotazioni Alpes d'OC" sul desktop. Il cruscotto resta acceso finché
# questa finestra è aperta; è raggiungibile solo da questo computer (localhost).
$ErrorActionPreference = "Stop"
$Host.UI.RawUI.WindowTitle = "Prenotazioni Alpes d'OC - non chiudere questa finestra"
Set-Location -LiteralPath $PSScriptRoot
$indirizzo = "http://localhost:8510"

# Già acceso? Basta riaprirlo nel browser.
try {
    Invoke-WebRequest "$indirizzo/_stcore/health" -UseBasicParsing -TimeoutSec 2 | Out-Null
    Start-Process $indirizzo
    exit
} catch {}

# Sul computer niente password: il cruscotto si raggiunge solo da qui (server.address localhost).
$env:CRUSCOTTO_SOLO_QUESTO_PC = "1"
Remove-Item Env:CRUSCOTTO_DEMO -ErrorAction SilentlyContinue      # sempre i dati veri
Write-Host ""
Write-Host "Il cruscotto si sta aprendo nel browser (ci vuole qualche secondo)." -ForegroundColor Green
Write-Host "Lascia aperta questa finestra mentre lo usi; chiudila quando hai finito."
Write-Host ""
# Appena il cruscotto risponde, lo apre nel browser (Streamlit gira "headless": così non fa domande
# nella finestra, come l'email chiesta alla prima esecuzione).
Start-Job -ArgumentList $indirizzo -ScriptBlock {
    param($indirizzo)
    for ($i = 0; $i -lt 120; $i++) {
        Start-Sleep -Seconds 1
        try {
            Invoke-WebRequest "$indirizzo/_stcore/health" -UseBasicParsing -TimeoutSec 2 | Out-Null
            Start-Process $indirizzo
            return
        } catch {}
    }
} | Out-Null
& "$PSScriptRoot\.venv\Scripts\python.exe" -m streamlit run cruscotto.py `
    --server.port 8510 --server.address localhost --server.headless true --browser.gatherUsageStats false
if ($LASTEXITCODE) {
    Read-Host "Qualcosa non ha funzionato (vedi sopra). Premi Invio per chiudere"
}
