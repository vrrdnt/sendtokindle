@echo off
REM qBittorrent post-download hook for sendtokindle.
REM Usage in qBittorrent > Options > Downloads > Run external program:
REM   C:\path\to\qbit-hook.bat "%F"
REM
REM %F = content path (file or folder).
REM Sends EPUBs first. If none found, sends PDFs.

setlocal enabledelayedexpansion

set "CONTENT=%~1"
set "SENDTOKINDLE=sendtokindle"
set "FOUND="

REM --- Single file download ---
if not exist "%CONTENT%\" (
    set "EXT=%~x1"
    if /i "!EXT!"==".epub" (
        "%SENDTOKINDLE%" send "%CONTENT%"
        exit /b
    )
    if /i "!EXT!"==".pdf" (
        "%SENDTOKINDLE%" send "%CONTENT%"
        exit /b
    )
    REM Not a supported type, ignore silently.
    exit /b
)

REM --- Folder download: look for EPUBs first ---
for /r "%CONTENT%" %%f in (*.epub) do (
    "%SENDTOKINDLE%" send "%%f"
    set "FOUND=1"
)
if defined FOUND exit /b

REM --- No EPUBs: fall back to PDFs ---
for /r "%CONTENT%" %%f in (*.pdf) do (
    "%SENDTOKINDLE%" send "%%f"
)
