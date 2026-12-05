#define AppVersion "1.01"
#ifndef RepoRoot
#define RepoRoot AddBackslash(SourcePath) + ".."
#endif

[Setup]
AppId={{F13CB3D3-CE79-4AE0-89BE-AB0597BD0101}
AppName=StreamCap 修复测试版
AppVersion={#AppVersion}
AppVerName=StreamCap 修复测试版 {#AppVersion}
AppPublisher=StreamCap
AppPublisherURL=https://github.com/rkdawn/StreamCap-Portable
DefaultDirName={localappdata}\Programs\StreamCap-Test
DefaultGroupName=StreamCap 修复测试版
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
UninstallDisplayName=StreamCap 修复测试版 {#AppVersion}
UninstallDisplayIcon={app}\StreamCap.exe
SetupIconFile={#RepoRoot}\build\windows-test-1.01-r3\setup-icon.ico
OutputDir={#RepoRoot}\outputs
OutputBaseFilename=StreamCap-1.01-Windows-x64-Setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
SetupLogging=yes
VersionInfoVersion=1.1.0.0
VersionInfoProductVersion=1.01

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式："; Flags: unchecked

[Files]
Source: "{#RepoRoot}\dist\windows-test-1.01-r3\StreamCap\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\StreamCap 修复测试版"; Filename: "{app}\StreamCap.exe"; WorkingDir: "{app}"
Name: "{group}\卸载 StreamCap 修复测试版"; Filename: "{uninstallexe}"
Name: "{autodesktop}\StreamCap 修复测试版"; Filename: "{app}\StreamCap.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\StreamCap.exe"; Description: "启动 StreamCap 修复测试版"; Flags: nowait postinstall skipifsilent
