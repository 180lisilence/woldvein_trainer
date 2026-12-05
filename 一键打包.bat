@echo off
chcp 936 >nul
cd /d "%~dp0"
title һ����� - ƽҰ�º��޸��� v0.5.0�����ߣ�
echo ============================================================
echo   ƽҰ�º��޸��� v0.5.0�����ߣ�
echo   spec : woldvein_trainer.spec
echo   ģʽ : onefile
echo   ���� : dist\woldvein_trainer.exe
echo ============================================================
echo.

set "TOOLS=%~dp0..\..\tools"
set "SELFTEST=%TOOLS%\post_build.py"

set "PY=E:\tool\pythonpath\python.exe"

if not exist "%PY%" (
  echo [����] δ�ҵ� Python: %PY%
  echo        ���޸ı� bat ��� PY ������ָ����� Python
  echo        ע��: GUI ��Ŀ�����ô� tkinter �� Python
  echo        ^(�й� Python ͨ��û�� tkinter^)
  pause
  exit /b 1
)

echo [1/3] �������
"%PY%" -c "import sys;print('       Python', sys.version.split()[0])"
"%PY%" -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
  echo       PyInstaller δ��װ�����ڰ�װ...
  "%PY%" -m pip install pyinstaller
  if errorlevel 1 (
    echo [����] PyInstaller ��װʧ��
    echo        ���ֶ�ִ��: "%PY%" -m pip install pyinstaller
    pause
    exit /b 1
  )
)
"%PY%" -c "import PyInstaller;print('       PyInstaller', PyInstaller.__version__)"

echo.
echo [2/3] �����ɹ���
if exist build rmdir /s /q build
if exist "dist\woldvein_trainer.exe" del /q "dist\woldvein_trainer.exe"

echo.
echo [3/4] ����У����Ժ� ^(Լ 10-60 ��^)...
rem ���������� rmdir build�����ﲻ�ټ� --clean��--clean �ᴥ��һ��
rem ��ʮ���ϰٸ��ļ�������ɾ�������ܹܿػ�������ܱ����ص��¹����ж�
"%PY%" -m PyInstaller --noconfirm woldvein_trainer.spec
if errorlevel 1 (
  echo.
  echo [ʧ��] ����������뿴�Ϸ�������Ϣ
  pause
  exit /b 1
)

echo.
echo [4/4] �����Լ� ^(��Դ�Ƿ���Ĵ��ȥ / ע�����Ƿ�����^)
if not exist "%SELFTEST%" (
  echo       ^(δ�ҵ� %SELFTEST%�������Լ�^)
) else (
  "%PY%" "%SELFTEST%" "%~dp0" "dist\woldvein_trainer.exe"
  if errorlevel 1 (
    echo.
    echo [ʧ��] �����Լ�δͨ�����뿴�Ϸ� [*] ��Ŀ
    pause
    exit /b 1
  )
)

echo.
echo ============================================================
if exist "dist\woldvein_trainer.exe" (
  echo   ������
  echo   ����: %CD%\dist\woldvein_trainer.exe
  for %%F in ("dist\woldvein_trainer.exe") do echo   ��С: %%~zF �ֽ�
) else (
  echo   δ�ҵ� dist\woldvein_trainer.exe�������Ϸ����
)
echo ============================================================
if /i not "%1"=="/nopause" pause
