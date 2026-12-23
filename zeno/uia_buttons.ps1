# Windows UI Automation. Never reads values from input or password fields.
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
function Write-ZenoResult($Result) {
    [Console]::WriteLine(($Result | ConvertTo-Json -Depth 5 -Compress))
}
try {
    $request = [Console]::In.ReadToEnd() | ConvertFrom-Json
    if ($request.mode -eq 'windows') {
        $found = @(
            Get-Process | Where-Object { $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle } |
                Sort-Object MainWindowTitle | Select-Object -First 50 |
                ForEach-Object { @{ hwnd = $_.MainWindowHandle.ToInt64(); title = $_.MainWindowTitle } }
        )
        Write-ZenoResult @{ ok = $true; windows = $found }
        exit
    }
    $hwnd = [IntPtr]::new([long]$request.hwnd)
    $window = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
    $pidValue = $window.Current.ProcessId
    $scope = [System.Windows.Automation.TreeScope]::Descendants
    $condition = [System.Windows.Automation.PropertyCondition]::new(
        [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
        [System.Windows.Automation.ControlType]::Button)
    $found = @()
    foreach ($item in $window.FindAll($scope, $condition)) {
        $state = $item.Current
        if (!$state.IsEnabled -or $state.IsOffscreen -or $state.IsPassword) { continue }
        if (!$state.Name -or $state.Name.Length -gt 160) { continue }
        $pattern = $null
        if (!$item.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pattern)) { continue }
        $runtime = $item.GetRuntimeId() -join ','
        if ($request.mode -eq 'invoke') {
            if ($pidValue -ne $request.pid -or $runtime -ne $request.runtime_id -or $state.Name -cne $request.name) { continue }
            $pattern.Invoke()
            Write-ZenoResult @{ ok = $true; detail = 'Windows accepted the button invocation.' }
            exit
        }
        $found += @{ name = $state.Name; runtime_id = $runtime }
        if ($found.Count -ge 35) { break }
    }
    if ($request.mode -eq 'invoke') { throw 'The approved button has changed. Inspect the window again.' }
    Write-ZenoResult @{ ok = $true; pid = $pidValue; buttons = $found }
} catch {
    Write-ZenoResult @{ ok = $false; detail = 'The control is unavailable, the approved window changed, or Windows refused access.' }
}

