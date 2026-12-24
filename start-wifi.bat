@echo off
rem Like start.bat, but phones and computers on the same Wi-Fi can open it too.
rem Use it only on a home network you trust: the connection is not encrypted.
set MONEY_LAN=1
call "%~dp0start.bat"
