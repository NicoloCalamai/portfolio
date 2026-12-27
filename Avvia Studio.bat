@echo off
rem Doppio clic per aprire lo studio del portfolio (si apre nel browser).
rem Per chiuderlo, chiudi questa finestra.
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Studio portfolio
set PYTHONUTF8=1
set "PATH=%USERPROFILE%\.local\bin;%PATH%"

where git >nul 2>nul
if not errorlevel 1 goto git_ok
echo.
echo Manca Git. Installalo da https://git-scm.com/download/win
echo (vanno bene tutte le opzioni proposte), poi riapri questo file.
echo.
pause
exit /b 1
:git_ok

where uv >nul 2>nul
if not errorlevel 1 goto uv_ok
echo Prima volta: installo uv, che pensa a Python e alle librerie dello studio...
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
where uv >nul 2>nul
if not errorlevel 1 goto uv_ok
echo.
echo Installazione di uv non riuscita: controlla la connessione e riprova.
pause
exit /b 1
:uv_ok

rem Per pubblicare, git deve sapere chi firma le modifiche (si chiede una volta sola).
git config user.email >nul 2>nul
if not errorlevel 1 goto id_ok
echo.
echo Prima volta: per pubblicare servono un nome e un'email (quella dell'account GitHub).
set /p "GITNAME=Nome e cognome: "
set /p "GITMAIL=Email: "
git config user.name "%GITNAME%"
git config user.email "%GITMAIL%"
:id_ok

rem Scarica le modifiche fatte altrove (altro computer, correzioni al codice) prima di iniziare.
git pull --rebase --autostash --quiet
if errorlevel 1 echo (Non sono riuscito ad aggiornare da GitHub: continuo con la versione che c'e'.)

uv run python -m studio
if errorlevel 1 (
  echo.
  echo Lo studio si e' chiuso con un errore: il messaggio e' qui sopra.
  pause
)
