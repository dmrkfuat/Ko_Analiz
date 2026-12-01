@echo off
chcp 65001 >nul
cd /d "%~dp0"
title KO Takip - tek exe olusturma

rem Bu betik bir kez calistirilir: Python ve Tesseract'in kurulu oldugu bu bilgisayarda,
rem Tesseract'i icine gomulu tek bir KO_Takip.exe uretir. Exe'yi kullanmak icin Python/Tesseract gerekmez.

set "PY="
python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY (
  py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
)
if not defined PY (
  echo Python bulunamadi. Once Kur_ve_Baslat.bat'i calistir.
  pause
  exit /b
)

set "TESS=C:\Program Files\Tesseract-OCR"
if not exist "%TESS%\tesseract.exe" set "TESS=%LOCALAPPDATA%\Programs\Tesseract-OCR"
if not exist "%TESS%\tesseract.exe" (
  echo Tesseract kuruluyor...
  winget install -e --id UB-Mannheim.TesseractOCR --accept-package-agreements --accept-source-agreements
)
if not exist "%TESS%\tesseract.exe" set "TESS=C:\Program Files\Tesseract-OCR"
if not exist "%TESS%\tesseract.exe" (
  echo Tesseract bulunamadi. Kur_ve_Baslat.bat'i calistirip tekrar dene.
  pause
  exit /b
)

echo [1/3] Paketler hazirlaniyor...
%PY% -m pip install --upgrade -r requirements.txt pyinstaller
if errorlevel 1 (
  echo Paket kurulumu basarisiz. Yukaridaki hatayi GitHub'da Issues bolumunden bildir.
  pause
  exit /b
)

echo [2/3] Tesseract kopyalaniyor...
if exist build_tess rmdir /s /q build_tess
mkdir build_tess\tessdata
copy /y "%TESS%\tesseract.exe" build_tess\ >nul
copy /y "%TESS%\*.dll" build_tess\ >nul
copy /y "%TESS%\tessdata\eng.traineddata" build_tess\tessdata\ >nul
if exist "%TESS%\tessdata\osd.traineddata" copy /y "%TESS%\tessdata\osd.traineddata" build_tess\tessdata\ >nul
if exist "%TESS%\tessdata\configs" xcopy /e /i /q /y "%TESS%\tessdata\configs" build_tess\tessdata\configs >nul

rem Pazar servisi anahtari: klasorde .env varsa YALNIZ PAZAR_API_KEY satiri exe'nin icine konur (depoya girmez).
rem Ortak esya listesi (esyalar.json) de exe'nin icine konur: yalniz exe ile acan kisi tam listeyle baslar.
set "ENVDATA="
if exist build_env rmdir /s /q build_env
if exist ".env" (
  mkdir build_env
  findstr /b /c:"PAZAR_API_KEY=" ".env" > "build_env/.env"
  set ENVDATA=--add-data "build_env/.env;."
)

echo [3/3] KO_Takip.exe olusturuluyor (birkac dakika surebilir)...
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --name KO_Takip --icon ikon.ico --add-data "build_tess;tesseract" --add-data "potlar;potlar" --add-data "webui;webui" --add-data "esyalar.json;." %ENVDATA% --hidden-import pystray._win32 --hidden-import windows_capture ko_takip.py
if errorlevel 1 (
  echo Olusturma basarisiz oldu. Yukaridaki hatayi GitHub'da Issues bolumunden bildir.
  pause
  exit /b
)

copy /y dist\KO_Takip.exe KO_Takip.exe >nul
rmdir /s /q build >nul 2>nul
rmdir /s /q build_tess >nul 2>nul
rmdir /s /q build_env >nul 2>nul
rmdir /s /q dist >nul 2>nul
del /q KO_Takip.spec >nul 2>nul
echo.
echo Tamam! KO_Takip.exe hazir.
echo - Bu tek dosyayi istedigin klasore tasiyabilir, baska bilgisayara da kopyalayabilirsin.
echo - Ayarlar, esya listesi, gecmis ve raporlar exe'nin yaninda tutulur.
echo - Ayni klasorde kullanirsan mevcut ayarlarin ve gecmisin aynen devam eder.
pause
