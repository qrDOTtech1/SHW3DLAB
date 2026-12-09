; Installeur SHW Agent Ary (Inno Setup 6)
; Construction : "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\SHW_Agent_Ary.iss
; Facultatif : le depot (python ary/installer_ary.py) installe deja Ary et le met a jour avec SHW 3DLAB. Cet installeur
; autonome sert a donner Ary a quelqu'un qui n'a pas le depot. L'interface est embarquee dans l'exe.
; Compiler hors OneDrive : ISCC.exe /O<dossier temporaire> installer\SHW_Agent_Ary.iss
#define AppName "SHW Agent Ary"
#define AppVersion "2.0.0"
#define AppPublisher "SHWork"
#define AppExe "shw-agent-ary.exe"

[Setup]
AppId={{F3A6E9B8-2D5C-4C72-9A6E-6A6B3C5AD001}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\SHW Agent Ary
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
OutputBaseFilename=SHW-Agent-Ary-Setup-{#AppVersion}
OutputDir=..\dist
Compression=lzma2/ultra64
SolidCompression=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
WizardStyle=modern
SetupIconFile=..\src-tauri\icons\icon.ico
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: desktopicon; Description: "Créer un raccourci sur le Bureau"; GroupDescription: "Raccourcis :"

[Files]
Source: "..\src-tauri\target\release\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion
; Serveur MCP : les sessions Claude le lancent depuis ce chemin
Source: "..\src-tauri\target\release\ary-mcp.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\src-tauri\icons\icon.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\SHW Agent Ary"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\icon.ico"
Name: "{autodesktop}\SHW Agent Ary"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\icon.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Lancer SHW Agent Ary"; Flags: nowait postinstall skipifsilent
