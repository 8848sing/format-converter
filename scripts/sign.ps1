# 用真实代码签名证书给单文件 exe 签名。
# 用法：
#   powershell -ExecutionPolicy Bypass -File scripts\sign.ps1 -Exe .\format-converter.exe -Thumbprint <证书指纹>
#   powershell -ExecutionPolicy Bypass -File scripts\sign.ps1 -Exe .\format-converter.exe -Pfx .\codesign.pfx
#
# 注意：必须先完成最终打包再签名；签名后不要再用 PyInstaller/脚本改动 exe。
# 本项目的启动器会从文件末尾向前扫描 footer，因此 Authenticode 追加证书表不会破坏启动。

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Exe,

    [string]$Thumbprint,

    [string]$Pfx,

    [SecureString]$PfxPassword,

    [string]$TimestampServer = "http://timestamp.digicert.com"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $Exe)) {
    throw "找不到文件：$Exe"
}

$signtool = Get-Command signtool.exe -ErrorAction SilentlyContinue
if (-not $signtool) {
    throw "找不到 signtool.exe。请安装 Windows SDK（勾选 Windows SDK Signing Tools），或从已安装的 SDK 的 bin 目录运行本脚本。"
}

$arguments = @("sign", "/fd", "SHA256", "/td", "SHA256", "/tr", $TimestampServer)
if ($Thumbprint) {
    $arguments += @("/sha1", $Thumbprint)
}
elseif ($Pfx) {
    if (-not (Test-Path -LiteralPath $Pfx)) {
        throw "找不到 PFX：$Pfx"
    }
    $arguments += @("/f", (Resolve-Path -LiteralPath $Pfx).Path)
    if ($PfxPassword) {
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($PfxPassword)
        try {
            $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
            $arguments += @("/p", $plain)
        }
        finally {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        }
    }
}
else {
    throw "必须提供 -Thumbprint 或 -Pfx。云签名（SimplySign/Artifact Signing）通常用 -Thumbprint。"
}

$arguments += (Resolve-Path -LiteralPath $Exe).Path

Write-Host "signtool $($arguments -join ' ')"
& $signtool.Source @arguments
if ($LASTEXITCODE -ne 0) {
    throw "signtool 签名失败，退出码 $LASTEXITCODE"
}

$result = Get-AuthenticodeSignature -FilePath $Exe
$result | Format-List Status, StatusMessage, SignerCertificate, TimeStamperCertificate

if ($result.Status -ne "Valid") {
    Write-Warning "签名已写入，但证书链状态是 $($result.Status)。自签名证书出现 UnknownError 是正常的；正式证书应为 Valid。"
}
else {
    Write-Host "签名校验通过：$Exe" -ForegroundColor Green
}

Write-Host "下一步：重新计算 SHA-256，更新 SHA256SUMS.txt 和 GitHub Release 资产。"
