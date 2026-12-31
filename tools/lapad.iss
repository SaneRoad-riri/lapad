; Inno Setup script. Makes dist\LaPad-Setup.exe from dist\LaPad. No administrator rights needed.
[Setup]
AppId={{6B0E4C0E-6E0B-4B7C-9C55-2D1A9E7F4A31}
AppName=LaPad
; the same as VERSION in lapad.py
AppVersion=1.8.0
DefaultDirName={autopf}\LaPad
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
DisableDirPage=yes
SetupIconFile=..\lapad.ico
UninstallDisplayIcon={app}\LaPad.exe
WizardStyle=modern
ChangesAssociations=yes
OutputDir=..\dist
OutputBaseFilename=LaPad-Setup

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\LaPad\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\LaPad"; Filename: "{app}\LaPad.exe"
Name: "{autodesktop}\LaPad"; Filename: "{app}\LaPad.exe"

[Run]
Filename: "{app}\LaPad.exe"; Description: "Open LaPad"; Flags: nowait postinstall skipifsilent
