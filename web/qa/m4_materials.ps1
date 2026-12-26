# After generating the synthetic speech clip with night_materials.py
$ErrorActionPreference='Stop'
[IO.Directory]::CreateDirectory((Join-Path $PWD '.runtime/m4')) | Out-Null
foreach ($name in 'night.mp4','night.png'){
    Copy-Item -LiteralPath (Join-Path $PWD ".runtime/$name") -Destination '.runtime/m4'
}
Add-Type -AssemblyName System.Drawing
$n=0
foreach ($t in @("Лимонный крем`n`nСахар 117 г`nСок лимона 95 мл`nСмешать, уварить.","Поход по долине`n`nВстреча в 7 утра`nТермос и карта`nС собой фонарик")){
$n++
$b=[Drawing.Bitmap]::new(720,680)
$g=[Drawing.Graphics]::FromImage($b)
$g.Clear([Drawing.Color]::Ivory)
$f=[Drawing.Font]::new('Arial',31)
$g.DrawString($t,$f,[Drawing.Brushes]::DarkGreen,44,80)
$b.Save("$PWD\.runtime\m4\test$n.png",[Drawing.Imaging.ImageFormat]::Png)
$f.Dispose();$g.Dispose();$b.Dispose()
}
