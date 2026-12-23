@echo off
title Bee Convert v1.1 - Secure EXE Builder
echo ============================================
echo   Installing libraries & building EXE...
echo ============================================
python -m pip install --upgrade pip
pip install -r requirements.txt
echo.
echo Building "Bee Convert.exe" with Bee icon (please wait 1-2 minutes)...
pyinstaller --noconsole --onefile --name "Bee Convert" --icon="bee_logo.ico" --add-data "bee_logo.png;." --collect-all imageio_ffmpeg --collect-all pypdfium2 --collect-all fpdf bee_convert.py
echo.
echo Generating SHA-256 Checksum...
powershell -NoProfile -Command "$h=(Get-FileHash 'dist\Bee Convert.exe' -Algorithm SHA256).Hash; \"$h  Bee Convert.exe\" | Out-File -Encoding ascii 'dist\SHA256SUMS.txt'"
type "dist\SHA256SUMS.txt"
echo.
echo ============================================
echo   DONE! Open "dist" for Bee Convert.exe
echo   and SHA256SUMS.txt
echo ============================================
pause
