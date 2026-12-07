@echo off
rem OptiERP dev stack: dev start ^| stop ^| restart ^| status ^| logs [mail^|backend^|frontend] [-Open]
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\dev.ps1" %*
