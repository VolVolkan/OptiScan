@echo off
REM ============================================================
REM  OptiScan - Windows .exe derleme betigi
REM  Gereken: Windows 10/11 + Python 3.12 (python.org, kurulumda
REM  "Add python.exe to PATH" kutusunu isaretleyin)
REM  Kullanim: proje klasorunu Windows'a kopyalayin, bu dosyaya
REM  cift tiklayin. Sonuc: cikti\OptiScan.exe
REM  Ayrinti: derleme\DERLEME_REHBERI.md
REM ============================================================
setlocal
cd /d "%~dp0\.."

where py >nul 2>nul
if errorlevel 1 (
    echo [HATA] Python bulunamadi. python.org'dan Python 3.12 kurun.
    pause & exit /b 1
)
py -3.12 --version >nul 2>nul
if errorlevel 1 (
    echo [UYARI] Python 3.12 bulunamadi; baska bir Python 3 surumu denenecek.
    echo         Sorun cikarsa python.org'dan Python 3.12 kurun.
)

if not exist derleme_ortami (
    echo [1/3] Sanal ortam olusturuluyor...
    py -3.12 -m venv derleme_ortami || py -3 -m venv derleme_ortami || (echo [HATA] venv olusturulamadi & pause & exit /b 1)
)
call derleme_ortami\Scripts\activate.bat

echo [2/3] Kutuphaneler kuruluyor...
python -m pip install --upgrade pip >nul
python -m pip install -r derleme\gereksinimler.txt || (echo [HATA] pip install basarisiz & pause & exit /b 1)

echo [3/3] OptiScan.exe derleniyor...
pyinstaller --noconfirm --onefile --windowed --name OptiScan ^
    --icon derleme\OptiScan.ico ^
    --add-data "derleme\OptiScan.ico;." ^
    --collect-submodules google.genai ^
    --hidden-import serial.tools.list_ports ^
    --workpath derleme_ortami\build --specpath derleme_ortami ^
    --distpath cikti ^
    microscope.py || (echo [HATA] Derleme basarisiz & pause & exit /b 1)

echo.
echo Tamam: cikti\OptiScan.exe
echo Program verilerini (OptiScanDocs) exe'nin yanina yazar; yazilamazsa %%LOCALAPPDATA%%\OptiScan altina.
pause
