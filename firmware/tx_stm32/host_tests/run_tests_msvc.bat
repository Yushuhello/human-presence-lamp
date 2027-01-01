@echo off
rem Host tests with MSVC BuildTools cl.exe (same C sources as run_tests.sh).
setlocal
cd /d "%~dp0"
python gen_vectors.py || exit /b 1
if not exist build mkdir build
where cl >nul 2>nul
if errorlevel 1 (
    for %%P in (
        "%ProgramFiles%\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
        "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"
        "%ProgramFiles%\Microsoft Visual Studio\2022\Professional\VC\Auxiliary\Build\vcvars64.bat"
        "%ProgramFiles%\Microsoft Visual Studio\2022\Enterprise\VC\Auxiliary\Build\vcvars64.bat"
    ) do if exist %%P call %%P >nul
)
cl /nologo /utf-8 /W4 /WX /std:c17 /I.. /I. /Fo:build\ /Fe:build\test_core.exe ^
    test_core.c ..\ld2410_parse.c ..\frame_encode.c ..\tx_schedule.c ..\radar_config.c || exit /b 1
build\test_core.exe
