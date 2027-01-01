# Đóng gói tool thành 1 tệp .zip để chép sang máy khác.
# Bỏ qua: môi trường Python (.venv, máy mới tự tạo lại), video gốc / video xuất / video đối thủ (rất nặng).
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
$root = (Split-Path -Parent $MyInvocation.MyCommand.Path).TrimEnd('\')
$outDir = Join-Path $root 'xuat_ban'
New-Item -ItemType Directory -Force $outDir | Out-Null
$zip = Join-Path $outDir 'Tool_Edit_Video.zip'
if (Test-Path $zip) { Remove-Item $zip }

$skip = @('.git', '.venv','__pycache__', 'xuat_ban', 'video_goc', 'video_xuat', 'video_doi_thu', 'video_dai', 'video_cat', '_tam_cat_canh', 'video_san_pham', 'video_ban_hang', '_tam_ban_hang', '.claude', '_da_xoa')
$top = 'Tool edit video'
# cai_dat.json là cài đặt riêng của máy này (thư mục, tên máy) nên không mang theo.
# ket_noi.json ĐƯỢC mang theo để máy mới tự báo lỗi và tự cập nhật ngay.
$files = Get-ChildItem -LiteralPath $root -Recurse -File | Where-Object {
    $rel = $_.FullName.Substring($root.Length + 1)
    ($rel -ne 'cai_dat.json') -and ($_.Extension -ne '.pyc') -and
    -not ($rel.Split('\') | Where-Object { $skip -contains $_ })
}

$archive = [System.IO.Compression.ZipFile]::Open($zip, 'Create')
try {
    foreach ($f in $files) {
        $rel = $f.FullName.Substring($root.Length + 1).Replace('\', '/')
        [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $f.FullName, "$top/$rel", 'Optimal') | Out-Null
    }
    # thư mục trống cần có sẵn trên máy mới
    foreach ($d in 'video_goc', 'video_xuat', 'video_doi_thu') { $archive.CreateEntry("$top/$d/") | Out-Null }
} finally {
    $archive.Dispose()
}

$mb = [math]::Round((Get-Item $zip).Length / 1MB, 1)
Write-Host ""
Write-Host "Da dong goi xong $($files.Count) tep ($mb MB):"
Write-Host "  $zip"
Write-Host "Chep tep nay sang may khac, giai nen, roi bam dup MO_TOOL.bat."
