; Inno Setup script: wraps dist\WeRepair.exe in a per-user installer (no admin rights needed to install).
; Build:  iscc packaging\installer.iss   ->  dist\WeRepair-Setup-1.0.0.exe
#define AppVersion "1.0.0"

[Setup]
AppId={{6C1B2E8F-3A4D-4E5F-9A7B-2C3D4E5F6A7B}
AppName=We Repair
AppVersion={#AppVersion}
AppPublisher=We Repair
DefaultDirName={localappdata}\Programs\We Repair
DefaultGroupName=We Repair
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=WeRepair-Setup-{#AppVersion}
SetupIconFile=werepair.ico
UninstallDisplayIcon={app}\WeRepair.exe
UninstallDisplayName=We Repair
CloseApplications=yes
DisableProgramGroupPage=yes
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Files]
Source: "..\dist\WeRepair.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\We Repair"; Filename: "{app}\WeRepair.exe"
Name: "{userdesktop}\We Repair"; Filename: "{app}\WeRepair.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"

[Run]
Filename: "{app}\WeRepair.exe"; Description: "Launch We Repair"; Flags: nowait postinstall skipifsilent
