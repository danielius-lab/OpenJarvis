// 2>nul||@goto :install
/*
:install
@echo off
rem Windows runs this part. The C# compiler skips it and builds the rest.
setlocal
title Jarvis clap helper
echo Setting up the Jarvis clap helper...
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%CSC%" goto :failed
set "FOLDER=%LOCALAPPDATA%\JarvisClap"
if not exist "%FOLDER%" mkdir "%FOLDER%"
taskkill /im JarvisClap.exe /f >nul 2>nul && timeout /t 2 /nobreak >nul
"%CSC%" /nologo /optimize /target:winexe /out:"%FOLDER%\JarvisClap.exe" /r:System.Windows.Forms.dll /r:System.Drawing.dll "%~f0"
if errorlevel 1 goto :failed
start "" "%FOLDER%\JarvisClap.exe" "__JARVIS_URL__"
echo.
echo Done. Clap twice and Jarvis opens.
echo His icon is next to the clock. Right-click it to pause or remove him.
timeout /t 10
exit /b 0
:failed
echo.
echo It did not work. Send Claude a picture of this window.
pause
exit /b 1
*/
