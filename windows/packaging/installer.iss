; Per-user installation. No admin actions, hidden dependency installers or online bootstrap.
#define MyAppName "VocabCast"
#define MyAppVersion "0.3.1"
#define MyAppExeName "VocabCast.exe"

[Setup]
AppId={{C9D65B77-41F2-49E5-9B6F-7149EF09C104}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=VocabCast
DefaultDirName={localappdata}\Programs\VocabCast
DefaultGroupName=VocabCast
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
OutputDir=..\release
OutputBaseFilename=VocabCast-0.3.1-Windows-x64-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
LicenseFile=..\LICENSE
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\VocabCast\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\VocabCast"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\VocabCast"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Open VocabCast"; Flags: nowait postinstall skipifsilent

; Intentionally no [UninstallDelete] for personal vocabulary, models or backups.

