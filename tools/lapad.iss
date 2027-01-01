; Inno Setup script. Makes dist\LaPad-Setup.exe from dist\LaPad. No administrator rights needed.
[Setup]
AppId={{6B0E4C0E-6E0B-4B7C-9C55-2D1A9E7F4A31}
AppName=LaPad
; the same as VERSION in lapad.py
AppVersion=2.0.0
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

[UninstallDelete]
; what WebView2 keeps for the window. The settings stay, as before
Type: filesandordirs; Name: "{localappdata}\LaPad\WebView2"

[Run]
Filename: "{app}\LaPad.exe"; Description: "Open LaPad"; Flags: nowait postinstall skipifsilent

[Code]
{ When LaPad updates itself, it starts this with /UPDATEFROM= and its own process number. Setup then waits until that
  LaPad is closed, and opens LaPad again at the end, also if something went wrong. }
function OpenProcess(Access: LongWord; Inherit: Boolean; Id: LongWord): THandle; external 'OpenProcess@kernel32.dll stdcall';
function WaitForSingleObject(Handle: THandle; Milliseconds: LongWord): LongWord; external 'WaitForSingleObject@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): Boolean; external 'CloseHandle@kernel32.dll stdcall';

function OldLaPad: LongWord;
begin
  Result := StrToIntDef(ExpandConstant('{param:UPDATEFROM|0}'), 0);
end;

function InitializeSetup: Boolean;
var
  Handle: THandle;
begin
  Result := True;
  if OldLaPad <> 0 then begin
    Handle := OpenProcess($100000, False, OldLaPad);
    if Handle <> 0 then begin
      WaitForSingleObject(Handle, 30000);
      CloseHandle(Handle);
    end;
  end;
end;

procedure DeinitializeSetup;
var
  Code: Integer;
begin
  if OldLaPad <> 0 then
    try
      Exec(ExpandConstant('{app}\LaPad.exe'), '', ExpandConstant('{app}'), SW_SHOWNORMAL, ewNoWait, Code);
    except
    end;
end;

{ Microsoft's WebView2 draws LaPad's window. Windows 11 and most Windows 10 laptops have it. If this one doesn't, get
  Microsoft's own small installer for it. Without internet, LaPad itself says what to do when it opens. }
function HasWebView2: Boolean;
var
  Version: String;
  Key: String;
begin
  Key := 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  Result := (RegQueryStringValue(HKLM32, 'SOFTWARE\' + Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0'))
    or (RegQueryStringValue(HKCU, 'Software\' + Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0'));
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
begin
  if (CurStep = ssPostInstall) and not HasWebView2 then
    try
      WizardForm.StatusLabel.Caption := 'Getting Microsoft WebView2, which draws the window. This can take a few minutes.';
      DownloadTemporaryFile('https://go.microsoft.com/fwlink/p/?LinkId=2124703', 'WebView2Setup.exe', '', nil);
      Exec(ExpandConstant('{tmp}\WebView2Setup.exe'), '/silent /install', '', SW_SHOWNORMAL, ewWaitUntilTerminated, Code);
    except
      Log('WebView2: ' + GetExceptionMessage);
    end;
end;
