; Inno Setup script for BodyProt. Built by packaging/build.py, which passes:
;   /DAppVersion=0.1.0 /DSourceDir=<PyInstaller dist\BodyProt> /DOutputDir=<dir> /DIconFile=<bodyprot.ico>
; Installs per user by default (no admin prompt); the user can pick "all users" in the wizard.

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{3193AA75-415C-4DC8-B48D-52F88641AF67}
AppName=BodyProt
AppVersion={#AppVersion}
AppVerName=BodyProt {#AppVersion}
AppPublisher=BodyProt
AppPublisherURL=https://github.com/maurobedoya/bodyprot
DefaultDirName={autopf}\BodyProt
DefaultGroupName=BodyProt
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir={#OutputDir}
OutputBaseFilename=BodyProt-Setup-{#AppVersion}-windows-x64
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\BodyProt.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\..\LICENSE

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\BodyProt"; Filename: "{app}\BodyProt.exe"
Name: "{group}\BodyProt (open in browser)"; Filename: "{app}\BodyProt.exe"; Parameters: "--browser"
Name: "{group}\{cm:UninstallProgram,BodyProt}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\BodyProt"; Filename: "{app}\BodyProt.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\BodyProt.exe"; Description: "{cm:LaunchProgram,BodyProt}"; Flags: nowait postinstall skipifsilent

; User data (%LOCALAPPDATA%\BodyProt: runs, library, downloaded demo PDFs) is kept on uninstall.
