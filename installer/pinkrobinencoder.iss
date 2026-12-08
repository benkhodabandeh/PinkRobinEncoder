; Inno Setup script for Pink Robin Encoder.
; Build with:  ISCC.exe /DAppVersion=2.0-beta installer\pinkrobinencoder.iss
; The application itself is already a single self-contained executable produced
; by build.py; this script wraps it in a normal Windows installer.

#ifndef AppVersion
  #define AppVersion "2.0-beta"
#endif

#define AppName "Pink Robin Encoder"
#define AppExe "PinkRobinEncoder.exe"
#define AppPublisher "Benyamin Khodabandeh"
#define AppURL "https://github.com/benkhodabandeh/PinkRobinEncoder"
#define BuildRoot ".."

[Setup]
AppId={{6C1F2A54-8F3D-4B7E-9E1B-2D5A7C4E9B31}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
VersionInfoVersion=2.0.0.0
VersionInfoCompany={#AppPublisher}
VersionInfoDescription={#AppName} installer
VersionInfoProductName={#AppName}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
LicenseFile={#BuildRoot}\LICENSE
OutputDir={#BuildRoot}\dist
OutputBaseFilename=PinkRobinEncoder-{#AppVersion}-setup
SetupIconFile={#BuildRoot}\src\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Per-user install by default: no UAC prompt, nothing written outside the
; user's own profile, and the uninstaller removes every trace.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
MinVersion=10.0

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#BuildRoot}\dist\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#BuildRoot}\README.md"; DestDir: "{app}"; Flags: ignoreversion isreadme
Source: "{#BuildRoot}\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\Pink_Robin_Encoder_Temp"
