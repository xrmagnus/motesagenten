; Inno Setup: gör ett vanligt installationsprogram av PyInstaller-mappen
#define AppVersion GetEnv("APP_VERSION")
#if AppVersion == ""
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6B0E2A51-8C3F-4E4B-9C5A-4D2E7A1F0B21}
AppName=MötesAgenten
AppVersion={#AppVersion}
AppPublisher=MötesAgenten
DefaultDirName={localappdata}\Programs\MotesAgenten
DefaultGroupName=MötesAgenten
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=MotesAgenten-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\MotesAgenten.exe

[Languages]
#if FileExists(AddBackslash(CompilerPath) + "Languages\Swedish.isl")
Name: "swedish"; MessagesFile: "compiler:Languages\Swedish.isl"
#else
Name: "default"; MessagesFile: "compiler:Default.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "Skapa en genväg på skrivbordet"; GroupDescription: "Genvägar:"

[Files]
Source: "..\dist\MotesAgenten\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\MötesAgenten"; Filename: "{app}\MotesAgenten.exe"
Name: "{userdesktop}\MötesAgenten"; Filename: "{app}\MotesAgenten.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\MotesAgenten.exe"; Description: "Starta MötesAgenten"; Flags: nowait postinstall skipifsilent
