; LS 拟合绿色版 installer (Inno Setup 6)
; 编译：ISCC.exe packaging\ls_fit_installer.iss
; 复用 bmdrt_fit 的封面图标（Nyquist 弧 + EIS 字样）与简体中文语言包。
;
; 与 bmdrt_fit 的区别：
;   1) AppId 是新 GUID，两个软件可共存，互不覆盖；
;   2) 只走 sidecar 形态：runtime\pythonw.exe + app\launcher.py；
;   3) 不打包绿色版的 data\（里面有测试残留），安装后数据放安装目录
;      下的 data\（workspace 状态、results、figures、logs），会话快照在
;      安装目录的 app\results\（与旧版 D:/EIS/LSFit/app/results 同一
;      位置）。2026-12-15 起不再写 %LOCALAPPDATA%\ls_fit；旧版留在
;      LOCALAPPDATA 的数据由 launcher 首次启动时自动拷到 data\ 与
;      app\results\（只拷不删）；
;   4) 不能用 Excludes: "data\*"——recursesubdirs 下它会删掉嵌套的
;      site-packages 里的 data 目录（2026-12-07 arviz 事故）。这里用
;      多条 Source 精确取目录，根本不需要 Excludes。
;
; 关窗口连带关后台已内置于 app\panel\panel.html（pagehide -> sendBeacon
; /api/shutdown）与 app\panel\server.py（POST /api/shutdown）。

#define AppName "LS拟合"
#define AppVersion "0.1.0"
#define AppPublisher "blwsh-1"
#define AppLauncher "app\launcher.py"

[Setup]
; 升级靠 AppId 识别，永远不要改成 bmdrt_fit 的 GUID。
AppId={{EFCF0268-F1CB-4B7D-9A74-A2F8AE281C93}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
VersionInfoVersion={#AppVersion}

; 装到用户目录，免 UAC；允许命令行显式要管理员安装。
DefaultDirName={autopf}\LSFit
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; 必须显式写 no：默认 auto 在检测到同 AppId 的旧安装时会跳过位置选择页，
; 用户就以为"没问安装位置"。升级时也会显示，默认目录由 UsePreviousAppDir 预填。
DisableDirPage=no
UsePreviousAppDir=yes
DisableProgramGroupPage=yes
AllowNoIcons=yes

OutputDir=..\dist
OutputBaseFilename=LS拟合_setup
SetupIconFile=ls_fit.ico
UninstallDisplayIcon={app}\ls_fit.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
MinVersion=10.0

[Languages]
Name: "chinesesimplified"; MessagesFile: "ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; 精确取目录：app / runtime / 图标 / 说明。绿色版 data\ 不进安装包。
; app 只取 *.py + panel.html + panel.css + panel.js：不把编辑备份(*.bak*/ *.orig)、__pycache__、
; app\panel\workspace（开发机 state.json）、app\results 等运行残留打进安装包。
; 不用 createallsubdirs：它会把空的 __pycache__/workspace 目录也建出来；
; recursesubdirs 会按实际匹配到的 .py 自动建 panel 子目录。
Source: "..\app\*.py"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs
Source: "..\app\panel\panel.html"; DestDir: "{app}\app\panel"; Flags: ignoreversion
Source: "..\app\panel\panel.css"; DestDir: "{app}\app\panel"; Flags: ignoreversion
Source: "..\app\panel\panel.js"; DestDir: "{app}\app\panel"; Flags: ignoreversion
Source: "..\runtime\*"; DestDir: "{app}\runtime"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "ls_fit.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\使用说明.txt"; DestDir: "{app}"; Flags: ignoreversion
; 安装目录也放 bat（与绿色版同一套：数据固定在本目录 data\，快照在
; data\results\）。以前安装版只有开始菜单快捷方式，用户找不到 bat。
Source: "..\LS拟合.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LS拟合_debug.bat"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\{#AppLauncher}"""; WorkingDir: "{app}"; IconFilename: "{app}\ls_fit.ico"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\{#AppLauncher}"""; WorkingDir: "{app}"; Tasks: desktopicon; IconFilename: "{app}\ls_fit.ico"

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\{#AppLauncher}"""; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 只清安装目录的运行时残留；用户数据在本目录 data\，卸载时保留。
Type: filesandordirs; Name: "{app}\data"
Type: filesandordirs; Name: "{app}\logs"
Type: files; Name: "{app}\installed.flag"

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
var
  Lines: TStringList;
begin
  if CurStep = ssPostInstall then
  begin
    Lines := TStringList.Create;
    try
      Lines.Add('installed');
      Lines.SaveToFile(ExpandConstant('{app}\installed.flag'));
    finally
      Lines.Free;
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    if DirExists(ExpandConstant('{app}\data')) then
      if MsgBox('是否同时删除安装目录里的用户数据（导入的谱、拟合结果、会话快照）？' + #13#10
                + ExpandConstant('{app}\data'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(ExpandConstant('{app}\data'), True, True, True);
  end;
end;
