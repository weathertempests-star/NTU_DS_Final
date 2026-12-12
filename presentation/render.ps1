# Export the deck to PDF and per-slide PNGs with PowerPoint (COM). Usage: powershell -File presentation/render.ps1
$ErrorActionPreference = "Stop"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pptx = Join-Path $dir "DS-Final-PartD-Presentation.pptx"
$pdf = Join-Path $dir "DS-Final-PartD-Presentation.pdf"
$png = Join-Path $dir "render"
New-Item -ItemType Directory -Force $png | Out-Null
Get-ChildItem $png -Filter *.png | Remove-Item -Force
$app = New-Object -ComObject PowerPoint.Application
try {
    $pres = $app.Presentations.Open($pptx, $true, $false, $false)  # ReadOnly, Untitled=false, WithWindow=false
    $pres.SaveAs($pdf, 32)  # ppSaveAsPDF
    $i = 1
    foreach ($s in $pres.Slides) {
        $s.Export((Join-Path $png ("slide-{0:D2}.png" -f $i)), "PNG", 1600, 900)
        $i++
    }
    $pres.Close()
} finally {
    $app.Quit()
}
Write-Output "pdf: $pdf"
Write-Output "png: $png ($($i - 1) slides)"
