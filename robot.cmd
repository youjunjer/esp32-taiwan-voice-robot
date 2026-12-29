@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -X utf8 -W ignore::DeprecationWarning:__main__ realtime.py %*
