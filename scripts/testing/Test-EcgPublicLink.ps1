#Requires -Version 7
# Read-only live checks. No form submission, account session or ECG upload.
[CmdletBinding()]
param([string]$VercelOrigin)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath $EcgRoot).Path
if ($root -notlike 'D:\*') {throw 'Run in the provisioned project on D.'}
$vault=Join-Path $root '.runtime/staging/ngrok'
$account=Join-Path $vault 'account.dpapi'
$envFile=Join-Path $root '.env'
$who=[Security.Principal.WindowsIdentity]::GetCurrent().Name
foreach ($p in $envFile,$vault,$account) {
    if (((Get-Item -LiteralPath $p -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ((Get-Acl -LiteralPath $p).Access | Where-Object {$_.IdentityReference.Value -ne $who})) {
        throw 'Owner-only files required on D.'
    }
}
if ((Get-FileHash -LiteralPath $account).Hash -ne (Get-Content -LiteralPath (Join-Path $vault 'enabled.sha256') -Raw).Trim()) {
    throw 'Activate the matching enrollment first.'
}
# Select only non-secret settings. Never import the administrative .env into the web process.
$values=@{}
foreach ($line in [IO.File]::ReadLines($envFile)) {
    if ($line -match '^(ECG_NGROK_HOST|ECG_NGROK_ACCOUNT_FILE|ECG_VERCEL_ORIGIN)=(.*)$') {
        if ($values.ContainsKey($Matches[1])) {throw 'Duplicate deployment setting'}
        $values[$Matches[1]]=$Matches[2].Trim()
    }
}
if ($values.ECG_NGROK_ACCOUNT_FILE -cne '.runtime/staging/ngrok/account.dpapi') {throw 'Check ECG_NGROK_ACCOUNT_FILE in .env'}
if (!$VercelOrigin) {$VercelOrigin=$values.ECG_VERCEL_ORIGIN}
if ($VercelOrigin -and $VercelOrigin -cnotmatch '\Ahttps://[a-z0-9][a-z0-9-]{0,62}\.vercel\.app\z') {throw 'Use the Vercel HTTPS origin without path.'}
$handler=[Net.Http.HttpClientHandler]::new()
$handler.AllowAutoRedirect=$false
$handler.UseCookies=$false
$handler.UseProxy=$false
$http=[Net.Http.HttpClient]::new($handler)
$http.Timeout=[timespan]::FromSeconds(35)
$http.MaxResponseContentBufferSize=4MB
$http.DefaultRequestHeaders.UserAgent.ParseAdd('ECG-Staging-Check/1.0')
function Confirm-EcgUrl([string]$Url,[int]$Expected) {
    $response=$http.GetAsync($Url).GetAwaiter().GetResult()
    if ([int]$response.StatusCode -ne $Expected) {
        $code=[int]$response.StatusCode
        $response.Dispose()
        throw "Unexpected HTTP $code from $Url. Expected $Expected."
    }
    return $response
}
$encrypted=Get-Content -LiteralPath $account | ConvertTo-SecureString
try {
    $config=[pscredential]::new('agent',$encrypted).GetNetworkCredential().Password | ConvertFrom-Json -AsHashtable
    if ($config.host -cnotmatch '\A[a-z0-9][a-z0-9-]{0,62}\.ngrok-free\.(app|dev)\z' -or $values.ECG_NGROK_HOST -cne $config.host) {
        throw 'Encrypted hostname differs from ECG_NGROK_HOST. Check your enrollment.'
    }
    $base='https://'+$config.host
    $export=Join-Path $root '.runtime/docker/ngrok/vercel-site'
    $files=@(Get-ChildItem -LiteralPath $export -Force)
    if ($files.Count -ne 1 -or $files[0].Name -cne 'index.html' -or
        ($files[0].Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ((Get-Item -LiteralPath $export).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Only the single generated index.html may be published.'
    }
    $page=[IO.File]::ReadAllText($files[0].FullName)
    $expected=[IO.File]::ReadAllText((Join-Path $root 'vercel-link/index.html')).Replace('https://research.example.org/signin',"$base/open").Replace('Use the workspace only with authorized data.','Invite-only demo. Use synthetic ECGs only.')
    if ($page.Replace("`r","") -cne $expected.Replace("`r","")) {throw 'Unexpected landing page content.'}
    if ($VercelOrigin) {
        $response=Confirm-EcgUrl "$VercelOrigin/" 200
        if ($response.Content.ReadAsStringAsync().GetAwaiter().GetResult().Replace("`r","").Trim() -cne $page.Replace("`r","").Trim()) {throw 'Production page differs from the approved export.'}
        $response.Dispose()
        Write-Host "Vercel page matches the single-file export at $VercelOrigin"
    }
    $local=& wsl.exe -d ECG-Docker-D --exec docker exec ecg-ngrok-agent-1 cat /tmp/instance
    if ($LASTEXITCODE) {throw 'Active ngrok agent required.'}
    $identity=$local|ConvertFrom-Json
    if ($identity[0] -cne $config.host -or $identity[1] -cnotmatch '\A[0-9a-f]{32}\z') {throw 'Unexpected agent identity.'}
    $challenge=Confirm-EcgUrl "$base/open" 401
    if (!$challenge.Headers.Contains('X-ECG-Instance') -or ($challenge.Headers.GetValues('X-ECG-Instance') -join '') -cne $identity[1]) {throw 'Wrong gateway instance.'}
    $challenge.Dispose()
    Write-Host 'Unauthenticated HTTPS challenge matched the local agent.'
    $auth=[Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes('guest:'+$config.invite))
    $http.DefaultRequestHeaders.Authorization=[Net.Http.Headers.AuthenticationHeaderValue]::new('Basic',$auth)
    $open=Confirm-EcgUrl "$base/open" 200
    if (!$open.Content.ReadAsStringAsync().GetAwaiter().GetResult().Contains('url=/signin')) {throw 'Missing handoff to sign-in.'}
    $signin=Confirm-EcgUrl "$base/signin" 200
    $cookie=$signin.Headers.GetValues('Set-Cookie') -join ' '
    if ($cookie -notmatch 'Secure' -or $cookie -notmatch 'HttpOnly' -or $cookie -notmatch 'SameSite=Lax' -or !$signin.Headers.CacheControl.NoStore) {throw 'Check cookie and cache headers.'}
    $admin=Confirm-EcgUrl "$base/admin" 303
    if ($admin.Headers.Location -notmatch '^/signin') {throw 'Unexpected admin redirect.'}
    (Confirm-EcgUrl "$base/api/ready" 404).Dispose()
    $catalog=Confirm-EcgUrl "$base/api/workflow" 200
    $items=@($catalog.Content.ReadAsStringAsync().GetAwaiter().GetResult() | ConvertFrom-Json)
    if ($items.Count -ne 7 -or @($items|Where-Object {$_.available -is [bool] -and $_.available}).Count -ne 7) {throw 'Expected seven available configurations.'}
    $defaults=@($items | Where-Object {$_.default -eq $true})
    $optional=@($items | Where-Object {$_.default -eq $false})
    if ($defaults.Count -ne 6 -or $optional.Count -ne 1 -or
        $optional[0].architecture -cne 'bilstm' -or $optional[0].rate -ne 500 -or
        $optional[0].mode -cne 'weight') {throw 'Unexpected research option.'}
    foreach ($architecture in 'bilstm','transformer','resnet1d') {
        foreach ($rate in 100,500) {
            if (@($defaults | Where-Object {$_.architecture -ceq $architecture -and $_.rate -eq $rate}).Count -ne 1) {
                throw "Unexpected defaults for $architecture at $rate Hz."
            }
        }
    }
    foreach ($r in $open,$signin,$admin,$catalog) {$r.Dispose()}
    Write-Host 'Invitation, sign-in, cookie flags, cache policy, admin denial, hidden probe and seven model entries passed.'
} finally {
    $http.Dispose()
    $encrypted.Dispose()
    $config=$null
    $auth=$null
    $cookie=$null
}
