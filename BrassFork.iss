[Setup]
AppId={{9E5B7C3F-4A2D-4F8B-B3E2-6D0F4C8E2B51}
AppName=BrassFork
AppVersion=1.0.0
AppPublisher=BrassFork (Fork of SilverSpoon by billysams21)
DefaultDirName={localappdata}\Programs\BrassFork
DefaultGroupName=BrassFork
AllowNoIcons=yes
PrivilegesRequired=lowest
OutputDir=installer_output
OutputBaseFilename=BrassFork-1.0.0-Setup
SetupIconFile=BrassFork.ico
UninstallDisplayIcon={app}\BrassFork.exe
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\BrassFork\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\BrassFork"; Filename: "{app}\BrassFork.exe"
Name: "{group}\Uninstall BrassFork"; Filename: "{uninstallexe}"
Name: "{autodesktop}\BrassFork"; Filename: "{app}\BrassFork.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\BrassFork.exe"; Description: "{cm:LaunchProgram,BrassFork}"; Flags: nowait postinstall skipifsilent
