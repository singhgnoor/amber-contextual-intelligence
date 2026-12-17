@echo off
rem Double-click to start everything (dashboard, map, MCP, Ask Amber, Blender). Same options as run.ps1, e.g. -Reset.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
