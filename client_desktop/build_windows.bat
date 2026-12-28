@echo off
setlocal
echo === Compilando NoteHurts.exe para Windows ===
python -m pip install --upgrade pip pyinstaller pillow
pyinstaller --clean --noconfirm "%~dp0build_windows.spec"
echo.
echo Listo! El ejecutable se genero en:
echo   dist\NoteHurts.exe
pause
