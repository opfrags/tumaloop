# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
$ErrorActionPreference = 'Stop'
$references = @('System.dll', 'System.Core.dll', 'System.Web.Extensions.dll',
    "$env:WINDIR\System32\WinMetadata\Windows.ApplicationModel.winmd",
    "$env:WINDIR\System32\WinMetadata\Windows.Foundation.winmd")
Get-ChildItem -LiteralPath "$env:WINDIR\Microsoft.NET\assembly\GAC_MSIL" -Directory |
    Where-Object { $_.Name -in @('System.Runtime', 'System.Threading.Tasks', 'System.Collections',
        'System.Runtime.InteropServices.WindowsRuntime') } | ForEach-Object {
        $references += @(Get-ChildItem -LiteralPath $_.FullName -Recurse -Filter '*.dll' |
            Select-Object -ExpandProperty FullName)
    }
$parameters = New-Object System.CodeDom.Compiler.CompilerParameters
$parameters.GenerateExecutable = $true
$parameters.GenerateInMemory = $false
$parameters.OutputAssembly = Join-Path $PSScriptRoot 'NativeCalls.exe'
foreach ($reference in $references) { $null = $parameters.ReferencedAssemblies.Add($reference) }
$provider = New-Object Microsoft.CSharp.CSharpCodeProvider
$result = $provider.CompileAssemblyFromFile($parameters, (Join-Path $PSScriptRoot 'NativeCalls.cs'))
if ($result.Errors.HasErrors) {
    $result.Errors | ForEach-Object { Write-Output $_.ToString() }
    throw 'Native call monitor build failed.'
}
Write-Output 'Native call monitor compiled with built-in Windows libraries.'
