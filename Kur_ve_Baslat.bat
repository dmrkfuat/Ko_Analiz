@echo off
chcp 65001 >nul
cd /d "%~dp0"
title KO Takip

rem --- Python'u bul (Microsoft Store kisayolu sahte "python" olabilir, gercekten calisiyor mu diye bakilir)
set "PY="
set "PYW="
python -c "import sys" >nul 2>nul && (set "PY=python" & set "PYW=pythonw")
if not defined PY (
  py -3 -c "import sys" >nul 2>nul && (set "PY=py -3" & set "PYW=pyw -3")
)
if not defined PY (
  echo Python bulunamadi. Kuruluyor...
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  echo.
  echo Python kuruldu. Bu pencereyi kapatip Kur_ve_Baslat.bat'i TEKRAR calistir.
  pause
  exit /b
)

rem --- Tesseract OCR
if not exist "C:\Program Files\Tesseract-OCR\tesseract.exe" if not exist "%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe" (
  echo Tesseract OCR kuruluyor...
  winget install -e --id UB-Mannheim.TesseractOCR --accept-package-agreements --accept-source-agreements
)

rem --- Paketler: eksik varsa kur (her acilista kontrol edilir)
%PY% -c "import numpy, cv2, mss, pytesseract, PIL, pystray, windows_capture" >nul 2>nul
if errorlevel 1 (
  echo Gerekli paketler kuruluyor...
  %PY% -m pip install --upgrade pip
  %PY% -m pip install -r requirements.txt
  if errorlevel 1 (
    echo Paket kurulumu basarisiz oldu. Yukaridaki hatayi GitHub'da Issues bolumunden bildir.
    pause
    exit /b
  )
)

if exist ".kurulum_tamam" del ".kurulum_tamam" >nul 2>nul
start "" %PYW% ko_takip.py
