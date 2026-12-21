#define MyAppVersion "1.0.4"

[Setup]
AppId={{9E5B7C3F-4A2D-4F8B-B3E2-6D0F4C8E2B51}
AppName=BrassFork
AppVersion={#MyAppVersion}
AppPublisher=BrassFork
DefaultDirName={localappdata}\Programs\BrassFork
DefaultGroupName=BrassFork
AllowNoIcons=yes
PrivilegesRequired=lowest
OutputDir=installer_output
OutputBaseFilename=BrassFork-{#MyAppVersion}-Setup
SetupIconFile=BrassFork.ico
UninstallDisplayIcon={app}\BrassFork.exe
VersionInfoVersion={#MyAppVersion}.0
VersionInfoCompany=BrassFork
VersionInfoDescription=BrassFork BitTorrent Client and Download Manager
VersionInfoProductName=BrassFork
VersionInfoProductVersion={#MyAppVersion}
VersionInfoCopyright=Copyright (c) BrassFork Contributors
Compression=lzma2/normal
SolidCompression=no
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesAssociations=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "torrentassoc"; Description: "Register BrassFork for .torrent files and magnet: links"; GroupDescription: "BitTorrent Associations:"
Name: "explorercontextmenu"; Description: "Add 'Create .torrent with BrassFork' to Windows Explorer right-click menu"; GroupDescription: "BitTorrent Associations:"

[Files]
Source: "dist\BrassFork\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\BrassFork"; Filename: "{app}\BrassFork.exe"
Name: "{group}\Uninstall BrassFork"; Filename: "{uninstallexe}"
Name: "{autodesktop}\BrassFork"; Filename: "{app}\BrassFork.exe"; Tasks: desktopicon

[Registry]
; Register BrassFork in Windows Settings -> Default Apps (per-user HKCU, no admin required)
Root: HKCU; Subkey: "Software\Classes\BrassFork.Torrent"; ValueType: string; ValueName: ""; ValueData: "BitTorrent File"; Flags: uninsdeletekey; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\Classes\BrassFork.Torrent\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\BrassFork.exe"",0"; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\Classes\BrassFork.Torrent\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\BrassFork.exe"" ""%1"""; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\Classes\.torrent\OpenWithProgids"; ValueType: string; ValueName: "BrassFork.Torrent"; ValueData: ""; Flags: uninsdeletevalue; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\Classes\BrassFork.Magnet"; ValueType: string; ValueName: ""; ValueData: "URL:Magnet Protocol"; Flags: uninsdeletekey; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\Classes\BrassFork.Magnet"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\Classes\BrassFork.Magnet\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\BrassFork.exe"",0"; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\Classes\BrassFork.Magnet\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\BrassFork.exe"" ""%1"""; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\Classes\magnet"; ValueType: string; ValueName: ""; ValueData: "URL:Magnet Protocol"; Flags: uninsdeletekey; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\Classes\magnet"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\Classes\magnet\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\BrassFork.exe"",0"; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\Classes\magnet\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\BrassFork.exe"" ""%1"""; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\BrassFork\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "BrassFork"; Flags: uninsdeletekey; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\BrassFork\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "BrassFork All-in-One Download Manager and BitTorrent Client"; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\BrassFork\Capabilities\FileAssociations"; ValueType: string; ValueName: ".torrent"; ValueData: "BrassFork.Torrent"; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\BrassFork\Capabilities\URLAssociations"; ValueType: string; ValueName: "magnet"; ValueData: "BrassFork.Magnet"; Tasks: torrentassoc
Root: HKCU; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "BrassFork"; ValueData: "Software\BrassFork\Capabilities"; Flags: uninsdeletevalue; Tasks: torrentassoc

; Add cascading "BrassFork -> Create .torrent with BrassFork" submenu to Windows Explorer (per-user HKCU)
Root: HKCU; Subkey: "Software\Classes\*\shell\BrassFork"; ValueType: string; ValueName: "MUIVerb"; ValueData: "BrassFork"; Flags: uninsdeletekey; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\*\shell\BrassFork"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\BrassFork.exe"",0"; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\*\shell\BrassFork"; ValueType: string; ValueName: "SubCommands"; ValueData: ""; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\*\shell\BrassFork"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\*\shell\BrassFork\shell\CreateTorrent"; ValueType: string; ValueName: ""; ValueData: "Create .torrent with BrassFork"; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\*\shell\BrassFork\shell\CreateTorrent"; ValueType: string; ValueName: "MUIVerb"; ValueData: "Create .torrent with BrassFork"; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\*\shell\BrassFork\shell\CreateTorrent"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\BrassFork.exe"",0"; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\*\shell\BrassFork\shell\CreateTorrent"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\*\shell\BrassFork\shell\CreateTorrent\command"; ValueType: string; ValueName: ""; ValueData: """{app}\BrassFork.exe"" --create-torrent ""%1"""; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\Directory\shell\BrassFork"; ValueType: string; ValueName: "MUIVerb"; ValueData: "BrassFork"; Flags: uninsdeletekey; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\Directory\shell\BrassFork"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\BrassFork.exe"",0"; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\Directory\shell\BrassFork"; ValueType: string; ValueName: "SubCommands"; ValueData: ""; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\Directory\shell\BrassFork"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\Directory\shell\BrassFork\shell\CreateTorrent"; ValueType: string; ValueName: ""; ValueData: "Create .torrent with BrassFork"; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\Directory\shell\BrassFork\shell\CreateTorrent"; ValueType: string; ValueName: "MUIVerb"; ValueData: "Create .torrent with BrassFork"; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\Directory\shell\BrassFork\shell\CreateTorrent"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\BrassFork.exe"",0"; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\Directory\shell\BrassFork\shell\CreateTorrent"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: explorercontextmenu
Root: HKCU; Subkey: "Software\Classes\Directory\shell\BrassFork\shell\CreateTorrent\command"; ValueType: string; ValueName: ""; ValueData: """{app}\BrassFork.exe"" --create-torrent ""%1"""; Tasks: explorercontextmenu

[Run]
Filename: "{app}\BrassFork.exe"; Description: "{cm:LaunchProgram,BrassFork}"; Flags: nowait postinstall
