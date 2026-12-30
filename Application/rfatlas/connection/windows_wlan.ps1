# Windows host WLAN helper for RF Atlas connection diagnostics.
# Returns one JSON object per stdin line. Uses Native WLAN API where possible.
$ErrorActionPreference = "Stop"
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$script:NicByDescription = $null
$script:IpConfigs = $null
$script:IpConfigsAt = $null
$script:GatewayCache = @{}
$script:GatewayCacheAt = @{}

Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
using System.Text;

public static class RFAtlasWlan {
    public const uint WLAN_CLIENT_VERSION = 2;
    public const uint WLAN_INTF_OPCODE_CURRENT_CONNECTION = 7;
    public const uint WLAN_INTF_OPCODE_CHANNEL_NUMBER = 8;
    public const uint WLAN_INTF_OPCODE_STATISTICS = 0x10000101;
    public const uint WLAN_INTF_OPCODE_RSSI = 0x10000102;

    [DllImport("wlanapi.dll")]
    public static extern int WlanOpenHandle(uint dwClientVersion, IntPtr pReserved, out uint pdwNegotiatedVersion, out IntPtr phClientHandle);
    [DllImport("wlanapi.dll")]
    public static extern int WlanCloseHandle(IntPtr hClientHandle, IntPtr pReserved);
    [DllImport("wlanapi.dll")]
    public static extern int WlanEnumInterfaces(IntPtr hClientHandle, IntPtr pReserved, out IntPtr ppInterfaceList);
    [DllImport("wlanapi.dll")]
    public static extern int WlanQueryInterface(IntPtr hClientHandle, ref Guid pInterfaceGuid, uint OpCode, IntPtr pReserved, out uint pdwDataSize, out IntPtr ppData, IntPtr pWlanOpcodeValueType);
    [DllImport("wlanapi.dll")]
    public static extern void WlanFreeMemory(IntPtr pMemory);

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    public struct WLAN_INTERFACE_INFO {
        public Guid InterfaceGuid;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)]
        public string strInterfaceDescription;
        public uint isState;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct DOT11_SSID {
        public uint uSSIDLength;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 32)]
        public byte[] ucSSID;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct WLAN_ASSOCIATION_ATTRIBUTES {
        public DOT11_SSID dot11Ssid;
        public uint dot11BssType;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 6)]
        public byte[] dot11Bssid;
        public uint dot11PhyType;
        public uint uDot11PhyIndex;
        public uint wlanSignalQuality;
        public uint ulRxRate;
        public uint ulTxRate;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    public struct WLAN_CONNECTION_ATTRIBUTES {
        public uint isState;
        public uint wlanConnectionMode;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)]
        public string strProfileName;
        public WLAN_ASSOCIATION_ATTRIBUTES wlanAssociationAttributes;
        public uint dot11AuthAlgorithm;
        public uint dot11CipherAlgorithm;
        public int bSecurityEnabled;
        public int bOneXEnabled;
    }
}
"@

function Get-WlanHandle {
    $negotiated = 0
    $handle = [IntPtr]::Zero
    $rc = [RFAtlasWlan]::WlanOpenHandle(2, [IntPtr]::Zero, [ref]$negotiated, [ref]$handle)
    if ($rc -ne 0) { throw "WlanOpenHandle failed: $rc" }
    return $handle
}

function Convert-Bssid([byte[]]$bytes) {
    if (-not $bytes) { return $null }
    return (($bytes | ForEach-Object { $_.ToString("x2") }) -join ":")
}

function Convert-Ssid($ssid) {
    if ($ssid.uSSIDLength -le 0) { return $null }
    $len = [Math]::Min([int]$ssid.uSSIDLength, 32)
    return [System.Text.Encoding]::UTF8.GetString($ssid.ucSSID, 0, $len)
}

function Get-WlanInterfaces {
    $handle = Get-WlanHandle
    try {
        $listPtr = [IntPtr]::Zero
        $rc = [RFAtlasWlan]::WlanEnumInterfaces($handle, [IntPtr]::Zero, [ref]$listPtr)
        if ($rc -ne 0) { throw "WlanEnumInterfaces failed: $rc" }
        try {
            $count = [System.Runtime.InteropServices.Marshal]::ReadInt32($listPtr, 0)
            $offset = 8
            $size = [System.Runtime.InteropServices.Marshal]::SizeOf([type][RFAtlasWlan+WLAN_INTERFACE_INFO])
            $items = @()
            for ($i = 0; $i -lt $count; $i++) {
                $info = [System.Runtime.InteropServices.Marshal]::PtrToStructure([IntPtr]($listPtr.ToInt64() + $offset), [type][RFAtlasWlan+WLAN_INTERFACE_INFO])
                $alias = Get-AdapterAlias $info.strInterfaceDescription
                $items += [pscustomobject]@{
                    adapter_id = $info.InterfaceGuid.ToString()
                    name = $alias
                    description = $info.strInterfaceDescription
                    mac = Get-Mac $info.strInterfaceDescription
                    state_code = [int]$info.isState
                    connected = ([int]$info.isState -eq 1)
                }
                $offset += $size
            }
            Get-IpConfigTable | Out-Null
            return $items
        } finally {
            [RFAtlasWlan]::WlanFreeMemory($listPtr)
        }
    } finally {
        [RFAtlasWlan]::WlanCloseHandle($handle, [IntPtr]::Zero) | Out-Null
    }
}

function Query-InterfaceValue($handle, [guid]$guid, [uint32]$opcode, [type]$type) {
    $size = 0
    $ptr = [IntPtr]::Zero
    $rc = [RFAtlasWlan]::WlanQueryInterface($handle, [ref]$guid, $opcode, [IntPtr]::Zero, [ref]$size, [ref]$ptr, [IntPtr]::Zero)
    if ($rc -ne 0 -or $ptr -eq [IntPtr]::Zero) { return $null }
    try {
        if ($type -eq [int]) { return [System.Runtime.InteropServices.Marshal]::ReadInt32($ptr) }
        return [System.Runtime.InteropServices.Marshal]::PtrToStructure($ptr, $type)
    } finally {
        [RFAtlasWlan]::WlanFreeMemory($ptr)
    }
}

function Read-CurrentConnection($handle, [guid]$guid) {
    $size = 0
    $ptr = [IntPtr]::Zero
    $rc = [RFAtlasWlan]::WlanQueryInterface($handle, [ref]$guid, 7, [IntPtr]::Zero, [ref]$size, [ref]$ptr, [IntPtr]::Zero)
    if ($rc -ne 0 -or $ptr -eq [IntPtr]::Zero) { return $null }
    try {
        $state = [System.Runtime.InteropServices.Marshal]::ReadInt32($ptr, 0)
        $ssidLen = [System.Runtime.InteropServices.Marshal]::ReadInt32($ptr, 520)
        $ssidBytes = New-Object byte[] 32
        [System.Runtime.InteropServices.Marshal]::Copy([IntPtr]($ptr.ToInt64() + 524), $ssidBytes, 0, 32)
        $ssid = $null
        if ($ssidLen -gt 0) {
            $ssid = [System.Text.Encoding]::UTF8.GetString($ssidBytes, 0, [Math]::Min($ssidLen, 32))
        }
        $bssidBytes = New-Object byte[] 6
        [System.Runtime.InteropServices.Marshal]::Copy([IntPtr]($ptr.ToInt64() + 560), $bssidBytes, 0, 6)
        $quality = [System.Runtime.InteropServices.Marshal]::ReadInt32($ptr, 576)
        $rx = [uint32][System.Runtime.InteropServices.Marshal]::ReadInt32($ptr, 580)
        $tx = [uint32][System.Runtime.InteropServices.Marshal]::ReadInt32($ptr, 584)
        return @{
            isState = $state
            ssid = $ssid
            bssid = Convert-Bssid $bssidBytes
            quality = $quality
            rx = $rx
            tx = $tx
        }
    } finally {
        [RFAtlasWlan]::WlanFreeMemory($ptr)
    }
}

function Get-NicTable {
    if ($null -eq $script:NicByDescription) {
        $script:NicByDescription = @{}
        try {
            Get-NetAdapter | ForEach-Object {
                $script:NicByDescription[$_.InterfaceDescription] = $_
            }
        } catch {}
    }
    return $script:NicByDescription
}

function Get-IpConfigTable {
    if ($null -ne $script:IpConfigs) {
        return $script:IpConfigs
    }
    $script:IpConfigs = @()
    try {
        $script:IpConfigs = @(Get-NetIPConfiguration)
    } catch {}
    $script:IpConfigsAt = [DateTime]::UtcNow
    return $script:IpConfigs
}

function Get-DefaultGateway([string]$adapterName) {
    $now = [DateTime]::UtcNow
    if ($script:GatewayCache.ContainsKey($adapterName) -and $script:GatewayCacheAt.ContainsKey($adapterName)) {
        $age = ($now - [DateTime]$script:GatewayCacheAt[$adapterName]).TotalSeconds
        if ($age -lt 60) { return $script:GatewayCache[$adapterName] }
    }
    $gateway = $null
    try {
        $configs = @(Get-IpConfigTable)
        $cfg = $configs | Where-Object { $_.InterfaceAlias -eq $adapterName -or $_.NetAdapter.InterfaceDescription -eq $adapterName }
        if (-not $cfg) {
            $cfg = $configs | Where-Object { $_.IPv4DefaultGateway -ne $null -and $_.NetAdapter.Status -eq "Up" } | Select-Object -First 1
        }
        if ($cfg -and $cfg.IPv4DefaultGateway) { $gateway = [string]$cfg.IPv4DefaultGateway.NextHop }
    } catch {}
    $script:GatewayCache[$adapterName] = $gateway
    $script:GatewayCacheAt[$adapterName] = $now
    return $gateway
}

function Get-AdapterAlias([string]$description) {
    try {
        $table = Get-NicTable
        if ($table.ContainsKey($description) -and $table[$description]) {
            return [string]$table[$description].Name
        }
    } catch {}
    return $description
}

function Get-Mac([string]$description) {
    try {
        $table = Get-NicTable
        if ($table.ContainsKey($description) -and $table[$description] -and $table[$description].MacAddress) {
            return ($table[$description].MacAddress -replace "-", ":").ToLower()
        }
    } catch {}
    return $null
}

function Query-WlanStatistics($handle, [guid]$guid) {
    $size = 0
    $ptr = [IntPtr]::Zero
    $rc = [RFAtlasWlan]::WlanQueryInterface($handle, [ref]$guid, 0x10000101, [IntPtr]::Zero, [ref]$size, [ref]$ptr, [IntPtr]::Zero)
    if ($rc -ne 0 -or $ptr -eq [IntPtr]::Zero -or $size -lt 368) { return $null }
    try {
        $phys = [System.Runtime.InteropServices.Marshal]::ReadInt32($ptr, 216)
        if ($phys -lt 1) { return $null }
        $phy = $ptr.ToInt64() + 224
        $retry = [System.Runtime.InteropServices.Marshal]::ReadInt64([IntPtr]$phy, 24)
        $failed = [System.Runtime.InteropServices.Marshal]::ReadInt64([IntPtr]$phy, 16)
        $fcs = [System.Runtime.InteropServices.Marshal]::ReadInt64([IntPtr]$phy, 136)
        return @{
            retry_count = $retry
            failed_count = $failed
            fcs_errors = $fcs
        }
    } catch {
        return $null
    } finally {
        [RFAtlasWlan]::WlanFreeMemory($ptr)
    }
}

function Sample-Adapter([string]$adapterId) {
    $ifaces = @(Get-WlanInterfaces)
    $chosen = $null
    if ($adapterId) {
        $chosen = $ifaces | Where-Object { $_.adapter_id -eq $adapterId } | Select-Object -First 1
    }
    if (-not $chosen) {
        $chosen = $ifaces | Where-Object { $_.connected } | Select-Object -First 1
    }
    if (-not $chosen) { $chosen = $ifaces | Select-Object -First 1 }
    if (-not $chosen) {
        return @{
            state = "unavailable"
            notes = @("No Windows WLAN interface was reported by the Native WLAN API.")
        }
    }
    $handle = Get-WlanHandle
    try {
        $guid = [guid]$chosen.adapter_id
        $conn = Read-CurrentConnection $handle $guid
        $channel = Query-InterfaceValue $handle $guid 8 ([int])
        $rssi = Query-InterfaceValue $handle $guid 0x10000102 ([int])
        $stats = Query-WlanStatistics $handle $guid
        $alias = Get-AdapterAlias $chosen.description
        $gateway = Get-DefaultGateway $alias
        $state = "disconnected"
        $ssid = $null
        $bssid = $null
        $quality = $null
        $rx = $null
        $tx = $null
        if ($conn -ne $null) {
            if ([int]$conn.isState -eq 1) { $state = "connected" }
            $ssid = $conn.ssid
            $bssid = $conn.bssid
            $quality = [double]$conn.quality
            if ($conn.rx -gt 0) { $rx = [double]$conn.rx / 1000.0 }
            if ($conn.tx -gt 0) { $tx = [double]$conn.tx / 1000.0 }
        } elseif ($chosen.connected) {
            $state = "connected"
        }
        $band = $null
        $centre = $null
        if ($channel -ne $null) {
            if ($channel -ge 1 -and $channel -le 14) { $band = "2.4ghz"; $centre = if ($channel -eq 14) { 2484 } else { 2407 + 5 * $channel } }
            elseif ($channel -ge 36 -and $channel -le 177) { $band = "5ghz"; $centre = 5000 + 5 * $channel }
            elseif ($channel -ge 1 -and $channel -le 233) { $band = "6ghz"; $centre = 5950 + 5 * $channel }
        }
        $notes = @()
        if (-not $ssid -and $state -eq "connected") {
            $notes += "SSID unavailable; Windows privacy or location permission may be restricting WLAN details."
        }
        if ($stats -eq $null) {
            $notes += "Adapter retry and failure statistics are unavailable."
        }
        return @{
            adapter_id = $chosen.adapter_id
            adapter_name = $alias
            adapter_description = $chosen.description
            adapter_mac = Get-Mac $chosen.description
            state = $state
            ssid = $ssid
            bssid = $bssid
            band = $band
            channel = $channel
            centre_mhz = $centre
            rssi_dbm = $rssi
            signal_quality_pct = $quality
            tx_mbps = $tx
            rx_mbps = $rx
            retry_count = $(if ($stats -ne $null) { $stats.retry_count } else { $null })
            failed_count = $(if ($stats -ne $null) { $stats.failed_count } else { $null })
            fcs_errors = $(if ($stats -ne $null) { $stats.fcs_errors } else { $null })
            gateway = $gateway
            notes = $notes
        }
    } finally {
        [RFAtlasWlan]::WlanCloseHandle($handle, [IntPtr]::Zero) | Out-Null
    }
}

function Invoke-Ping([string]$target, [int]$timeoutMs) {
    if (-not $target) {
        return @{ status = "unavailable"; latency_ms = $null; detail = "No target" }
    }
    try {
        $ping = New-Object System.Net.NetworkInformation.Ping
        $reply = $ping.Send($target, $timeoutMs)
        if ($reply.Status -eq [System.Net.NetworkInformation.IPStatus]::Success) {
            return @{ status = "ok"; latency_ms = [double]$reply.RoundtripTime; detail = [string]$reply.Status }
        }
        return @{ status = "failed"; latency_ms = $null; detail = [string]$reply.Status }
    } catch {
        return @{ status = "failed"; latency_ms = $null; detail = $_.Exception.Message }
    }
}

function Invoke-Dns([string]$name, [int]$timeoutMs) {
    if (-not $name) {
        return @{ status = "unavailable"; latency_ms = $null; detail = "No name" }
    }
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        $task = [System.Net.Dns]::GetHostAddressesAsync($name)
        if (-not $task.Wait($timeoutMs)) {
            return @{ status = "failed"; latency_ms = $null; detail = "timeout" }
        }
        $addrs = $task.Result
        $sw.Stop()
        if ($addrs -and $addrs.Count -gt 0) {
            return @{ status = "ok"; latency_ms = [double]$sw.Elapsed.TotalMilliseconds; detail = $addrs[0].ToString() }
        }
        return @{ status = "failed"; latency_ms = $null; detail = "no addresses" }
    } catch {
        return @{ status = "failed"; latency_ms = $null; detail = $_.Exception.Message }
    }
}

function Get-WlanEvents {
    $events = @()
    try {
        $raw = Get-WinEvent -FilterHashtable @{ LogName = "Microsoft-Windows-WLAN-AutoConfig/Operational"; StartTime = (Get-Date).AddMinutes(-30) } -MaxEvents 80 -ErrorAction Stop
        foreach ($ev in $raw) {
            $reason = $null
            try {
                $xml = [xml]$ev.ToXml()
                $data = $xml.Event.EventData.Data
                foreach ($item in $data) {
                    if ($item.Name -match "Reason") { $reason = [string]$item.'#text' }
                }
            } catch {}
            $events += @{
                event_id = [int]$ev.Id
                utc = $ev.TimeCreated.ToUniversalTime().ToString("o")
                reason = $reason
                record_id = [int64]$ev.RecordId
            }
        }
    } catch {
        return @{ events = @(); notes = @("WLAN AutoConfig operational log unavailable: $($_.Exception.Message)") }
    }
    return @{ events = $events; notes = @() }
}

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    if (-not $line.Trim()) { continue }
    try {
        $req = $line | ConvertFrom-Json
        $cmd = [string]$req.cmd
        $result = $null
        switch ($cmd) {
            "list" { $result = @{ adapters = @(Get-WlanInterfaces) } }
            "sample" { $result = Sample-Adapter ([string]$req.adapter_id) }
            "ping" { $result = Invoke-Ping ([string]$req.target) ([int]$req.timeout_ms) }
            "dns" { $result = Invoke-Dns ([string]$req.name) ([int]$req.timeout_ms) }
            "events" { $result = Get-WlanEvents }
            "quit" { $result = @{ ok = $true }; $json = ($result | ConvertTo-Json -Compress -Depth 6); [Console]::Out.WriteLine($json); break }
            default { $result = @{ error = "unknown command" } }
        }
        $json = ($result | ConvertTo-Json -Compress -Depth 6)
        [Console]::Out.WriteLine($json)
        [Console]::Out.Flush()
        if ($cmd -eq "quit") { break }
    } catch {
        $err = @{ error = $_.Exception.Message } | ConvertTo-Json -Compress
        [Console]::Out.WriteLine($err)
        [Console]::Out.Flush()
    }
}
