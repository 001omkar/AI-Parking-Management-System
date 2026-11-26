@echo off
setlocal
cd /d "%~dp0"

set "PARKING_HOST=0.0.0.0"
set "PARKING_PORT=5000"
set "PORT=5000"

echo For devices on the same Wi-Fi, open http://<this-laptop-IPv4>:5000
echo Find the laptop IPv4 address below:
ipconfig | findstr /i "IPv4 Address"
echo.
echo Starting the demo on the local network. Do not expose this version to the public internet.
call "%~dp0run.bat"
