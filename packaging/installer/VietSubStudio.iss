; Inno Setup 6.3+ installer recipe for VietSub Studio (onedir layout).
; Built via: python tools/build_installer.py  (or build_installer.bat)
;
; Preprocessor defines can be overridden on the ISCC command line:
;   /DMyAppVersion=4.1.2
;   /DMyAppNumericVersion=4.1.2.0
;   /DSourceDir=C:\path\to\dist_installer\VietSub Studio
;   /DOutputDir=C:\path\to\release_installer
;   /DRepoRoot=C:\path\to\VietSub-Studio

#ifndef MyAppVersion
  #define MyAppVersion "4.1.2"
#endif
#ifndef MyAppNumericVersion
  #define MyAppNumericVersion "4.1.2.0"
#endif
#ifndef RepoRoot
  #define RepoRoot "..\.."
#endif
#ifndef SourceDir
  #define SourceDir RepoRoot + "\dist_installer\VietSub Studio"
#endif
#ifndef OutputDir
  #define OutputDir RepoRoot + "\release_installer"
#endif

#define MyAppName "VietSub Studio"
#define MyAppPublisher "Le Quang Vinh (qvinh8726)"
#define MyAppURL "https://github.com/qvinh8726/VietSub-Studio"
#define MyAppSupportURL "https://github.com/qvinh8726/VietSub-Studio/issues"
#define MyAppUpdatesURL "https://github.com/qvinh8726/VietSub-Studio/releases"
#define MyAppExeName "VietSub Studio.exe"

[Setup]
; Keep AppId stable across versions so upgrades and winget replace the existing install cleanly.
AppId={{8F6C6A4E-2B5E-4F1D-9E71-3C4A9B0F21E7}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
VersionInfoVersion={#MyAppNumericVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppSupportURL}
AppUpdatesURL={#MyAppUpdatesURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile={#RepoRoot}\LICENSE
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
UsePreviousPrivileges=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=VietSub-Studio-Setup-v{#MyAppVersion}
SetupIconFile={#RepoRoot}\avatar.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
CloseApplicationsFilter=*.exe,*.dll,*.pyd
RestartApplications=yes
ChangesEnvironment=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; Remove stale PyInstaller onedir libraries before extracting an upgrade in place.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#RepoRoot}\packaging\installer\installer.marker"; DestDir: "{app}"; DestName: ".vietsub-installer"; Flags: ignoreversion
Source: "{#RepoRoot}\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#RepoRoot}\HUONG_DAN_SU_DUNG.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
