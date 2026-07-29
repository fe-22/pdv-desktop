#define MyAppName "FTHEC ERP Enterprise"
#ifndef MyAppVersion
#define MyAppVersion "0.1.0"
#endif
#define MyAppPublisher "FTHEC"
#define MyAppExeName "FTHEC_ERP.exe"
#ifndef SourceDir
#define SourceDir "..\dist\FTHEC_ERP"
#endif

[Setup]
AppId={{F075E7BA-C04B-48C8-9731-35160E6C3B4F}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\FTHEC ERP Enterprise
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\dist\installer
OutputBaseFilename=FTHEC_ERP_Setup_{#MyAppVersion}
Compression=lzma
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\{#MyAppExeName}
CloseApplications=yes
CloseApplicationsFilter={#MyAppExeName}
RestartApplications=no

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na area de trabalho"; GroupDescription: "Atalhos:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Abrir {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
function BackupExistingDatabase(): String;
var
  DbPath: String;
  BackupDir: String;
  BackupPath: String;
begin
  Result := '';
  DbPath := ExpandConstant('{localappdata}\FTHEC ERP\storage.db');
  if not FileExists(DbPath) then
    Exit;

  BackupDir := ExpandConstant('{localappdata}\FTHEC ERP\backups');
  if not ForceDirectories(BackupDir) then
  begin
    Result := 'Nao foi possivel criar a pasta de backup do banco: ' + BackupDir;
    Exit;
  end;

  BackupPath := BackupDir + '\pre_update_' + GetDateTimeString('yyyymmdd_hhnnss', '', '') + '_storage.db';
  if not FileCopy(DbPath, BackupPath, False) then
    Result := 'Nao foi possivel criar backup do banco antes da atualizacao: ' + BackupPath;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM "{#MyAppExeName}" /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := BackupExistingDatabase();
end;
