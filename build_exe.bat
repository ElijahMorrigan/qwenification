@echo off
REM ============================================================
REM  Qwenification - build the single-file Windows .exe
REM  Target: Windows 7 SP1+ x64, zero runtime installs for the
REM  end user (tkinter + stdlib only; ffmpeg.exe is bundled).
REM ============================================================

REM [1] Python 3.8.10 is the LAST version that officially runs on Win7.
REM     Download & install it from:
REM     https://www.python.org/ftp/python/3.8.10/python-3.8.10-amd64.exe
REM     (check "Add to PATH"). Nothing else needs to be installed.
py -3.8 -m pip install --upgrade pyinstaller || python -m pip install --upgrade pyinstaller

REM [2] Optional extras (skip if you don't need them):
REM     py -3.8 -m pip install cefpython3   ^-- embedded Chromium preview pane
REM     py -3.8 -m pip install comtypes     ^-- IE ActiveX fallback preview pane

REM [3] Bundle a portable ffmpeg next to the sources (public gyan.dev build):
if not exist ffmpeg.exe (
  echo Getting portable ffmpeg...
  curl -L -o ffmpeg.zip https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip
  tar -xf ffmpeg.zip
  for /r %%f in (ffmpeg.exe) do (copy /y "%%f" ffmpeg.exe >nul & goto :gotff)
  :gotff
)

REM [4] Build: one folder-free exe, windowed, with cloud notebooks as data files
py -3.8 -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name Qwenification ^
  --add-data "qwenification\cloud\colab_proxy.ipynb;cloud" ^
  --add-data "qwenification\cloud\comfy_kernel.py;cloud" ^
  --add-data "qwenification\cloud\sagemaker_studio.ipynb;cloud" ^
  --add-binary "ffmpeg.exe;." ^
  qwenification\main.py

echo.
echo Result: dist\Qwenification.exe  (copy it anywhere on Win7 and double-click)
pause
