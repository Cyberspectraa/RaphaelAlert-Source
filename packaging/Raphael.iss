#define MyAppName "Raphael TTS"
#ifndef MyAppVersion
  #define MyAppVersion "4.52.0"
#endif
#ifndef MySourceDir
  #define MySourceDir "..\dist\Raphael"
#endif
[Setup]
AppId={{675E8C07-34EF-4B16-9EC9-7D9B6B29C420}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=CyberSpectra
DefaultDirName={localappdata}\Programs\Raphael
DefaultGroupName=Raphael TTS
PrivilegesRequired=lowest
Uninstallable=yes
OutputDir=..\release
OutputBaseFilename=Raphael-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
AppMutex=Local\RaphaelTTS_SingleInstance_v1
CloseApplications=no
RestartApplications=no
UsePreviousAppDir=yes
DisableProgramGroupPage=yes
SetupIconFile=..\assets\raphael.ico
UninstallDisplayIcon={app}\Raphael.exe
[Files]
Source: "{#MySourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{group}\Raphael TTS"; Filename: "{app}\Raphael.exe"
Name: "{autodesktop}\Raphael TTS"; Filename: "{app}\Raphael.exe"; Tasks: desktopicon
[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked
[Run]
Filename: "{app}\Raphael.exe"; Description: "Launch Raphael in the system tray"; Flags: nowait postinstall skipifsilent unchecked
