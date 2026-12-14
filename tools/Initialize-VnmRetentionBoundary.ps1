[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$admin = 'S-1-5-21-3709245559-1221102809-3453343041-1001'
$system = 'S-1-5-18'
$current = [Security.Principal.WindowsIdentity]::GetCurrent()
if ($current.User.Value -ne $admin) { throw 'Expected the pinned Owner identity' }

function Get-Digest([byte[]] $Bytes) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { [BitConverter]::ToString($sha.ComputeHash($Bytes)).Replace('-', '').ToLowerInvariant() }
    finally { $sha.Dispose() }
}

function Get-DirectoryId([string] $Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if (-not $item.PSIsContainer -or $item.FullName -cne $Path -or
        ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Unexpected directory: $Path" }
    $result = & "$env:SystemRoot\System32\fsutil.exe" file queryfileid $Path
    if ($LASTEXITCODE -ne 0 -or "$result" -notmatch '(0x[0-9a-fA-F]{32})\s*$') { throw "File ID unavailable: $Path" }
    $Matches[1].ToLowerInvariant()
}

function Confirm-DirectoryAcl([string] $Path) {
    $acl = Get-Acl -LiteralPath $Path
    $rules = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
    if ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $admin -or
        -not $acl.AreAccessRulesProtected -or $rules.Count -ne 2 -or
        @($rules.IdentityReference.Value | Sort-Object -Unique).Count -ne 2) { throw "Unexpected ACL: $Path" }
    foreach ($rule in $rules) {
        if ($rule.IdentityReference.Value -notin @($admin, $system) -or $rule.IsInherited -or
            $rule.AccessControlType -ne 'Allow' -or [int]$rule.FileSystemRights -ne 0x1F01FF -or
            [int]$rule.InheritanceFlags -ne 3 -or [int]$rule.PropagationFlags -ne 0) { throw "Unexpected ACE: $Path" }
    }
}

$drive = [IO.DriveInfo]::new('D')
$serial = & "$env:SystemRoot\System32\cmd.exe" /d /c vol D:
if ($LASTEXITCODE -ne 0 -or "$serial" -notmatch '\b42A8-7F53\b' -or -not $drive.IsReady -or
    $drive.DriveType -ne 'Fixed' -or $drive.DriveFormat -ne 'NTFS') { throw 'D volume differs from preflight' }
$rootId = Get-DirectoryId 'D:\'
$rootAcl = (Get-Acl -LiteralPath 'D:\').GetSecurityDescriptorSddlForm('Owner,Group,Access')
if ($rootId -ne '0x00000000000000000005000000000005' -or
    (Get-Digest ([Text.Encoding]::UTF8.GetBytes($rootAcl))) -ne '638a2f7c393c454628587f4bf2e6ac6fda7ccf90b98bc735282631283ebbb208') {
    throw 'D root identity or ACL differs from preflight'
}

if (Test-Path -LiteralPath 'D:\FinAgentRuntime') { throw 'Unexpected existing chain; stop for identity review' }

Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;

public static class VnmRetentionDirectory {
    [StructLayout(LayoutKind.Sequential)]
    private struct Attributes {
        public int Length;
        public IntPtr Descriptor;
        public int InheritHandle;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool CreateDirectory(string path, ref Attributes attributes);

    public static void Create(string path, byte[] descriptor) {
        GCHandle pin = GCHandle.Alloc(descriptor, GCHandleType.Pinned);
        try {
            var attributes = new Attributes { Length = Marshal.SizeOf(typeof(Attributes)), Descriptor = pin.AddrOfPinnedObject() };
            if (!CreateDirectory(path, ref attributes)) throw new Win32Exception(Marshal.GetLastWin32Error());
        } finally { pin.Free(); }
    }
}
'@

$descriptor = [Security.AccessControl.RawSecurityDescriptor]::new("O:${admin}D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;${admin})")
$descriptorBytes = New-Object byte[] $descriptor.BinaryLength
$descriptor.GetBinaryForm($descriptorBytes, 0)
$path = 'D:\'
$ids = [ordered]@{}
foreach ($name in @('FinAgentRuntime', 'RealDev', 'Public', 'Retained', 'VNM-B02')) {
    $path = Join-Path $path $name
    [VnmRetentionDirectory]::Create($path, $descriptorBytes)
    $ids[$path] = Get-DirectoryId $path
    [pscustomobject]@{ Event = 'DIRECTORY_CREATED'; Path = $path; FileId = $ids[$path] }
    Confirm-DirectoryAcl $path
}
foreach ($entry in $ids.GetEnumerator()) {
    if ((Get-DirectoryId $entry.Key) -ne $entry.Value) { throw 'Created directory identity changed' }
    Confirm-DirectoryAcl $entry.Key
}
if ((Get-DirectoryId 'D:\') -ne $rootId -or
    (Get-Acl -LiteralPath 'D:\').GetSecurityDescriptorSddlForm('Owner,Group,Access') -cne $rootAcl) {
    throw 'D root identity or ACL changed'
}

$fixture = Join-Path $path ('.vnm-probe-' + [guid]::NewGuid().ToString('N'))
$content = [Text.Encoding]::UTF8.GetBytes('FinAgent harmless retention boundary probe')
$pin = Get-Digest $content
$stream = [IO.File]::Open($fixture, 'CreateNew', 'Write', 'None')
try {
    $stream.Write($content, 0, $content.Length)
    $stream.Flush($true)
} finally { $stream.Dispose() }

function Read-Probe([DateTimeOffset] $Expires) {
    if ([DateTimeOffset]::UtcNow -ge $Expires) { throw [InvalidOperationException]::new('FIXTURE_EXPIRED') }
    $item = Get-Item -LiteralPath $fixture -Force
    if ($item.Length -ne $content.Length -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        (Get-Digest ([IO.File]::ReadAllBytes($fixture))) -ne $pin) { throw 'Fixture identity or seal differs' }
}

try {
    $expires = [DateTimeOffset]::UtcNow.AddSeconds(2)
    Read-Probe $expires
    Start-Sleep -Seconds 3
    try { Read-Probe $expires; throw 'Expired fixture was read' }
    catch [InvalidOperationException] { if ($_.Exception.Message -ne 'FIXTURE_EXPIRED') { throw } }
    [pscustomobject]@{ Event = 'FIXTURE_WRITE_SEAL_REOPEN_EXPIRY_VERIFIED'; Sha256 = $pin; Bytes = $content.Length }
} finally {
    if ((Get-DirectoryId $path) -ne $ids[$path]) { throw 'Stop fixture cleanup: root identity changed' }
    Confirm-DirectoryAcl $path
    [IO.File]::Delete($fixture)
    if (Test-Path -LiteralPath $fixture) { throw 'Fixture purge incomplete' }
    [pscustomobject]@{ Event = 'FIXTURE_PURGE_VERIFIED'; Root = $path }
}

[pscustomobject]@{ Event = 'ACL_AND_FIXTURE_VERIFIED_STORAGE_STILL_BLOCKED'; Root = $path; RetentionSeconds = 86400 }
