# Sign in with a registered account and return the cookie session for local API requests.
param(
    [uri]$BaseUrl = 'http://127.0.0.1:8080',
    [pscredential]$EcgCredential = (Get-Credential -Message 'Sign in with your registered ECG account')
)
$ErrorActionPreference = 'Stop'
if (!$BaseUrl.IsLoopback -and $BaseUrl.Scheme -ne 'https') { throw 'Use HTTPS or a loopback address.' }
$login = [uri]::new($BaseUrl,'/signin')
$null = Invoke-WebRequest -Uri $login -SessionVariable localSession
$token = $localSession.Cookies.GetCookies($login)['ecg_form_token'].Value
$null = Invoke-WebRequest -Method Post -Uri $login -WebSession $localSession -Body @{
    username = $EcgCredential.UserName
    password = $EcgCredential.GetNetworkCredential().Password
    csrf = $token
}
if (!$localSession.Cookies.GetCookies($login)['ecg_session']) { throw 'Sign-in failed.' }
$localSession.Headers['X-CSRF-Token'] = $localSession.Cookies.GetCookies($login)['ecg_form_token'].Value
return $localSession
