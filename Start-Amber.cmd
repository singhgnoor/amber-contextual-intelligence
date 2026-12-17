@echo off
rem Double-click to start Site Memory for Amber (dashboard, map, MCP, Ask Amber, Open in Blender).
rem Add -Reset to start the demo data again from scratch.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-amber.ps1" %*
