; ============================================================================
; PrintFlow Pro — Official Windows Installer Script (Inno Setup 5.6+ / 6.x)
; Packages dist\PrintFlowPro into a single PrintFlowPro_Setup.exe
;
; Compatibility: Windows 7 SP1, Windows 10, and Windows 11 (32-bit & 64-bit)
; Support / Renewal WhatsApp: 01000640799
;
; Build Steps (on Windows):
;   1. Place portable 32-bit SumatraPDF.exe in bin\SumatraPDF.exe
;   2. Run build.bat (creates dist\PrintFlowPro\PrintFlowPro.exe)
;   3. Open installer.iss in Inno Setup Compiler and press Compile (F9)
;      Output: Output\PrintFlowPro_Setup.exe
; ============================================================================

#define MyAppName "PrintFlow Pro"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "PrintFlow Pro (WhatsApp: 01000640799)"
#define MyAppExeName "PrintFlowPro.exe"

[Setup]
AppId={{8E7C5D34-92A1-4B8F-9F1E-4C2B79A61001}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppSupportPhone=01000640799

; Install directly to C:\PrintFlowPro to avoid Program Files write-permission issues
; for local config.json, batches.json, license.dat, and temp/ PDFs on Win7/10/11.
DefaultDirName=C:\PrintFlowPro
DisableProgramGroupPage=yes
DefaultGroupName={#MyAppName}

; Windows 7 SP1 (6.1sp1), Windows 10, and Windows 11 (32-bit & 64-bit)
MinVersion=6.1sp1

; Output single setup executable
OutputDir=Output
OutputBaseFilename=PrintFlowPro_Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern

; Allow installation with full folder write permissions for standard print-shop users
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x86 x64

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a Desktop shortcut for {#MyAppName}"; GroupDescription: "Additional icons:"; Flags: checkedonce

[Dirs]
; Ensure writable runtime directories exist inside C:\PrintFlowPro
Name: "{app}"; Permissions: users-modify
Name: "{app}\bin"; Permissions: users-modify
Name: "{app}\temp"; Permissions: users-modify

[Files]
; Bundle the entire PyInstaller client build (explicitly excluding admin_keygen & any .pem secrets)
Source: "dist\PrintFlowPro\*"; DestDir: "{app}"; Excludes: "admin_keygen\*,*.pem,customers_log.csv"; Flags: ignoreversion recursesubdirs createallsubdirs

; Explicitly guarantee portable SumatraPDF.exe is installed in {app}\bin\
Source: "dist\PrintFlowPro\bin\SumatraPDF.exe"; DestDir: "{app}\bin"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Clean up temporary converted PDFs on uninstall (keep user config/license unless manually removed)
Type: filesandordirs; Name: "{app}\temp"
