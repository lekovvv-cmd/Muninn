param([switch]$CertificateOnly)
# Ephemeral certificate in the test directory only. No system trust changes.
$ErrorActionPreference='Stop'
$rsa=[Security.Cryptography.RSA]::Create(2048)
$csr=[Security.Cryptography.X509Certificates.CertificateRequest]::new("CN=localhost",$rsa,[Security.Cryptography.HashAlgorithmName]::SHA256,[Security.Cryptography.RSASignaturePadding]::Pkcs1)
$san=[Security.Cryptography.X509Certificates.SubjectAlternativeNameBuilder]::new()
$san.AddDnsName("localhost")
$san.AddIpAddress([IPAddress]::Loopback)
$csr.CertificateExtensions.Add($san.Build())
$cert=$csr.CreateSelfSigned([DateTimeOffset]::UtcNow.AddMinutes(-5),[DateTimeOffset]::UtcNow.AddHours(8))
$env:MUNINN_TLS_CERT=Join-Path $PWD '.smoke/night.crt'
$env:MUNINN_TLS_KEY=Join-Path $PWD '.smoke/night.pem'
[IO.File]::WriteAllText($env:MUNINN_TLS_CERT,$cert.ExportCertificatePem())
[IO.File]::WriteAllText($env:MUNINN_TLS_KEY,$rsa.ExportPkcs8PrivateKeyPem())
$cert.Dispose()
$rsa.Dispose()
$env:GUEST_ORIGIN='https://127.0.0.1:8443'
if(!$CertificateOnly){node web/guest-proxy.mjs --test}