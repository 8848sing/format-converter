# 代码签名与 SmartScreen

## 当前状态

- Windows 发布包目前**未签名**（没有购买/申请到公开信任的代码签名证书）。
- 未签名时 SmartScreen 会显示「未知发布者」，用户需要点「更多信息 → 仍要运行」。
- 启动器源码已经改成**签名安全**：Authenticode 证书表追加在文件末尾后，启动器会从末尾向前扫描 1 MB 查找 `FCPORT1` footer。已用自签名证书实测，签名后 `--self-test` 仍然 44/44 通过。当前 Release 仍是未签名的旧构建；下一次正式签名时会用新启动器重新打包。

## 为什么不能直接弄一个免费证书

公开信任的代码签名证书必须由 CA 签发，Windows 才认。免费渠道都有门槛：

| 渠道 | 费用 | 当前项目能否用 |
| --- | --- | --- |
| [Certum 开源证书](https://certumcodesign.cn/shop/product/open-source-code-signing-cloud/) | 符合条件免费（否则 €329/年） | **暂不符合**：要求 GitHub 项目 **Star > 1,000**、至少一个 Release、申请人中国国籍；本仓库目前 1 Star |
| [SignPath Foundation](https://signpath.org/) | 开源项目免费 | **可以申请，但不保证通过**：要求项目有可验证的声誉、持续维护、已发布、CI 构建；证书主体是 SignPath Foundation，不是个人 |
| 微软 Artifact Signing（原 Trusted Signing） | $9.99/月起 | **中国大陆个人/企业不符合公共信任证书条件**：组织仅限美国、加拿大、欧盟、英国、澳大利亚、新西兰、日本、韩国、新加坡、瑞士、挪威、以色列；个人必须居住在美国或加拿大 |
| Microsoft Store | 开发者账号（个人约 $19 一次性） | 商店应用由微软签名、不会弹 SmartScreen；但 700 MB 桌面工具 + 内置 LibreOffice/FFmpeg 不适合直接上架 |
| 自签名证书 | 0 元 | 可以签，但 Windows 不信任该根证书，**仍然显示未知发布者**，不能解决警告 |

官方说明：[SmartScreen reputation for Windows app developers](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation) 明确写了：OV/EV 签名后新文件仍可能提示，信誉要慢慢积累；**EV 不再绕过 SmartScreen**。

## 现实可行的免费路线

1. **先申请 SignPath Foundation**（免费，需审核 + CI 构建）。
   - 申请：<https://signpath.org/apply>
   - 条件：OSI 开源许可证、无恶意代码、持续维护、已发布、有下载页/文档。
   - 代价：要把构建接到 GitHub Actions，并配置签名策略；证书发布者显示为 SignPath Foundation。
   - 以本仓库目前的 Star 数/创建时间，审核存在不确定性，但申请本身免费。
2. **等项目成长到 1,000+ Star**，再申请 Certum 开源证书（免费）。
3. 如果只是自己/小范围使用，可继续未签名发布；或在有公司/预算时购买 Certum 个人版（约 600 元/年）——这是最快的付费路线，但不是免费。

## 拿到证书后怎么签

1. 完成最终打包（先生成 exe，再签名；签名后不要再改文件）。
2. 确认 `signtool.exe` 可用（安装 Windows SDK 的 Signing Tools）。
3. 用证书指纹（云签名/已安装证书）或 PFX 签名：

```powershell
# 证书已安装到当前用户证书库（云签名常见）
powershell -ExecutionPolicy Bypass -File scripts\sign.ps1 `
  -Exe .\format-converter.exe `
  -Thumbprint <证书指纹>

# 或者 PFX 文件
powershell -ExecutionPolicy Bypass -File scripts\sign.ps1 `
  -Exe .\format-converter.exe `
  -Pfx .\codesign.pfx
```

4. 校验：

```powershell
Get-AuthenticodeSignature .\format-converter.exe |
  Format-List Status, StatusMessage, SignerCertificate, TimeStamperCertificate

signtool verify /pa /v .\format-converter.exe
```

5. 重新计算 SHA-256，更新 `SHA256SUMS.txt` 和 GitHub Release 资产：

```powershell
Get-FileHash .\format-converter.exe -Algorithm SHA256
```

## 代码签名策略（用于 SignPath / 企业审核）

- **项目**：format-converter，MIT License，仓库 <https://github.com/8848sing/format-converter>。
- **维护者**：8848sing（唯一维护者），对源码、构建脚本和发布产物负责。
- **构建来源**：所有签名产物必须由本仓库源码构建；构建脚本为 `build_portable.py`、`格式转换工具-便携核心.spec`、`portable_launcher.cs`。
- **发布流程**：打 tag → 构建 onedir 内核 → 组装单文件 → 运行 44 项自检 → 计算 SHA-256 → 签名 → 上传 Release。
- **无私自修改**：发布产物不得在构建后手工替换文件；签名前必须通过自检。
- **无恶意软件**：项目不包含恶意代码、广告、捆绑安装、遥测或后台下载。
- **第三方组件**：FFmpeg（LGPL）、LibreOffice（MPL 2.0）等按各自许可证分发；不包含专有代码。
- **私钥管理**：证书私钥保存在 CA 的云 HSM 或硬件令牌中，绝不提交到仓库；签名操作需要 MFA。
- **漏洞报告**：通过 GitHub Issues 报告；确认后尽快修复并发布新版本。
- **版本**：语义化版本；签名只针对正式 Release，不对开发中间产物签名。

## 自签名测试（不用于发布）

如果只想验证签名不会破坏单文件启动，可以临时生成自签名证书：

```powershell
$cert = New-SelfSignedCertificate -Type CodeSigningCert `
  -Subject "CN=FC Test" -CertStoreLocation Cert:\CurrentUser\My `
  -KeyUsage DigitalSignature `
  -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3")
Set-AuthenticodeSignature -FilePath .\format-converter.exe -Certificate $cert
```

自签名后 `Get-AuthenticodeSignature` 的状态会是 `UnknownError`（根证书不受信任），SmartScreen 仍然提示；**不要把这个版本当作正式发布**。
