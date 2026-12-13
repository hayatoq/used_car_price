@echo off
chcp 65001 >nul
setlocal
rem Запускаем команды из папки проекта, а окружение Python храним отдельно.
cd /d "%~dp0" || exit /b 1
if not defined AUTOPRODAZHI_ENV set "AUTOPRODAZHI_ENV=%LocalAppData%\Autoprodazhi\venv"
set "LAB18_ENV=%AUTOPRODAZHI_ENV%"

rem При запуске из ZIP Windows может извлечь только этот скрипт. Проверяем файлы проекта.
for %%F in (app.py catalog.py index.html style.css app.js used_cars.csv photos.zip intelligent_system_model.joblib) do (
    if not exist "%%F" goto extract
)

rem Если окружение уже готово, используем его. Иначе ищем установленный Python.
if exist "%LAB18_ENV%\Scripts\python.exe" goto dependencies
py -3 -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul
if not errorlevel 1 (
    py -3 -m venv "%LAB18_ENV%"
    goto dependencies
)
for /d %%P in ("%LocalAppData%\Programs\Python\Python3*" "%UserProfile%\AppData\Local\Programs\Python\Python3*") do if exist "%%P\python.exe" (
    "%%P\python.exe" -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul
    if not errorlevel 1 (
        "%%P\python.exe" -m venv "%LAB18_ENV%"
        goto dependencies
    )
)
python -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul
if errorlevel 1 (
    echo Для запуска нужен Python 3.12 или новее.
    goto failed
)
python -m venv "%LAB18_ENV%"

:dependencies
rem Устанавливаем библиотеки при первом запуске. Маркер записываем только после успеха.
if not exist "%LAB18_ENV%\Scripts\python.exe" goto failed
if not exist "%LAB18_ENV%\lab18-ready" (
    echo Первый запуск. Устанавливаем зависимости…
    "%LAB18_ENV%\Scripts\python.exe" -m pip --disable-pip-version-check install Flask==3.1.3 joblib==1.6.0 numpy==2.5.5 pandas==3.1.2 scikit-learn==1.9.1 scipy==1.18.1
    if errorlevel 1 goto failed
    type nul > "%LAB18_ENV%\lab18-ready"
)
rem Flask импортирует приложение из app.py и запускает его на http://127.0.0.1:5052.
"%LAB18_ENV%\Scripts\python.exe" -B -m flask --app app run --host 127.0.0.1 --port 5052
if not errorlevel 1 exit /b 0
goto failed

:extract
echo Распакуйте ZIP целиком и запустите start.cmd из распакованной папки.
pause
exit /b 1

:failed
echo Не удалось запустить сайт. Подробности указаны выше.
pause
exit /b 1
