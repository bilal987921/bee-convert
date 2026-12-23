; Inno Setup Script for Bee Convert v3.2.0
; Download free Inno Setup from: https://jrsoftware.org/isdl.php

[Setup]
AppName=Bee Convert
AppVersion=3.2.0
AppPublisher=Bee Convert
DefaultDirName={autopf}\Bee Convert
DefaultGroupName=Bee Convert
OutputDir=release_installer
OutputBaseFilename=BeeConvert_Setup_v3.2.0
SetupIconFile=bee_logo.ico
UninstallDisplayIcon={app}\Bee Convert.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Additional icons:"
Name: "contextmenu"; Description: "Add 'Convert with Bee Convert' to Windows Right-Click menu"; GroupDescription: "Windows Integration:"

[Files]
Source: "dist\Bee Convert.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Bee Convert"; Filename: "{app}\Bee Convert.exe"
Name: "{group}\Uninstall Bee Convert"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Bee Convert"; Filename: "{app}\Bee Convert.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Classes\*\shell\BeeConvert"; ValueType: string; ValueName: ""; ValueData: "Convert with Bee Convert"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKCU; Subkey: "Software\Classes\*\shell\BeeConvert"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\Bee Convert.exe"",0"; Tasks: contextmenu
Root: HKCU; Subkey: "Software\Classes\*\shell\BeeConvert\command"; ValueType: string; ValueName: ""; ValueData: """{app}\Bee Convert.exe"" --donut ""%1"""; Tasks: contextmenu

[Run]
Filename: "{app}\Bee Convert.exe"; Description: "Launch Bee Convert"; Flags: nowait postinstall skipifsilent
