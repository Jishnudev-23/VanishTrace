; VanishTrace installer (Inno Setup 6). Built by: tools\build_desktop.ps1 -Installer
; Installs for the current user only, so it needs no administrator rights.
#ifndef AppVersion
  #error Pass /DAppVersion=x.y.z
#endif

[Setup]
AppId={{8C0B8B1E-6B0F-4B7C-9D55-3C1E0F6A2D47}
AppName=VanishTrace
AppVersion={#AppVersion}
VersionInfoVersion={#AppVersion}
AppPublisher=VanishTrace
AppPublisherURL=https://github.com/Jishnudev-23/VanishTrace
DefaultDirName={localappdata}\Programs\VanishTrace
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
AppMutex=VanishTraceRunning
OutputDir=..\dist
OutputBaseFilename=VanishTrace-setup
SetupIconFile=vanishtrace.ico
UninstallDisplayIcon={app}\VanishTrace.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: desktopicon; Description: "Add a desktop shortcut"; Flags: unchecked

[InstallDelete]
; Files of an older version that the new one no longer has.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\VanishTrace\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\VanishTrace"; Filename: "{app}\VanishTrace.exe"
Name: "{userdesktop}\VanishTrace"; Filename: "{app}\VanishTrace.exe"; Tasks: desktopicon

[Registry]
; The installer never switches "start with Windows" on; uninstalling removes it if the user did.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "VanishTrace"; Flags: dontcreatekey uninsdeletevalue

[Run]
Filename: "{app}\VanishTrace.exe"; Description: "Open VanishTrace"; Flags: nowait postinstall skipifsilent

[Code]
const
  Phrase = 'DELETE MY VANISHTRACE DATA';

{ Returns what the user typed; empty means "keep my data". }
function AskForPhrase(const Folder: String): String;
var
  Form: TSetupForm;
  Info: TNewStaticText;
  Edit: TNewEdit;
  Keep, Del: TNewButton;
begin
  Result := '';
  Form := CreateCustomForm(ScaleX(460), ScaleY(230), False, False);
  try
    Form.Caption := 'Keep or delete your VanishTrace data?';
    Info := TNewStaticText.Create(Form);
    Info.Parent := Form;
    Info.AutoSize := False;
    Info.WordWrap := True;
    Info.SetBounds(ScaleX(16), ScaleY(14), ScaleX(428), ScaleY(124));
    Info.Caption := 'Your findings, consents, letters and audit log are stored in:' + #13#10 +
      Folder + #13#10#13#10 +
      'They stay there unless you delete them. Deleting cannot be undone, so save any report ' +
      'or letter you still need first. The data key and email password in Windows are deleted ' +
      'too.' + #13#10#13#10 + 'To delete everything, type: ' + Phrase;
    Edit := TNewEdit.Create(Form);
    Edit.Parent := Form;
    Edit.SetBounds(ScaleX(16), ScaleY(146), ScaleX(428), ScaleY(23));
    Keep := TNewButton.Create(Form);
    Keep.Parent := Form;
    Keep.Caption := 'Keep my data';
    Keep.SetBounds(ScaleX(204), ScaleY(188), ScaleX(116), ScaleY(26));
    Keep.ModalResult := mrCancel;
    Keep.Default := True;
    Keep.Cancel := True;
    Del := TNewButton.Create(Form);
    Del.Parent := Form;
    Del.Caption := 'Delete my data';
    Del.SetBounds(ScaleX(328), ScaleY(188), ScaleX(116), ScaleY(26));
    Del.ModalResult := mrOk;
    Form.ActiveControl := Keep;
    if Form.ShowModal() = mrOk then
      Result := Edit.Text;
  finally
    Form.Free();
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Folder, Typed: String;
  Code: Integer;
begin
  if (CurUninstallStep <> usUninstall) or UninstallSilent() then
    Exit;  { a silent uninstall always keeps the data }
  Folder := ExpandConstant('{localappdata}\VanishTrace\data');
  if not DirExists(Folder) then
    Exit;
  Typed := AskForPhrase(Folder);
  if Typed = Phrase then begin
    { The app itself deletes its data, with the same checks as inside the app. }
    if Exec(ExpandConstant('{app}\VanishTrace.exe'), '--remove-data "' + Phrase + '"', '',
        SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0) then
      MsgBox('Your VanishTrace data was deleted. Deleted files can sometimes still be recovered ' +
        'with special tools.', mbInformation, MB_OK)
    else
      MsgBox('Not everything could be deleted. Check this folder:' + #13#10 + Folder,
        mbError, MB_OK);
  end else if Typed <> '' then
    MsgBox('The text did not match, so your data was kept in:' + #13#10 + Folder,
      mbInformation, MB_OK);
end;
