@echo off
rem Like start.bat, but people anywhere can open PennyWise with your link.
rem It needs the free Tailscale app, signed in. Closing this window takes it offline.
set MONEY_ONLINE=1
call "%~dp0start.bat"
