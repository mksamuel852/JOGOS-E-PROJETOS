@echo off
chcp 65001 >nul
title IQ Bot v8 Elite - Gerador de Executavel
cd /d "%~dp0"

echo ============================================================
echo    GERADOR DE EXECUTAVEL - IQ BOT v8 ELITE EDITION
echo ============================================================
echo.

REM Verifica se o Python esta instalado e acessivel no PATH
where python >nul 2>nul
if errorlevel 1 (
    echo [ERRO] Python nao foi encontrado no PATH deste computador.
    echo         Instale o Python ^(python.org^) e marque a opcao
    echo         "Add Python to PATH" durante a instalacao.
    echo.
    pause
    exit /b 1
)

REM Verifica se o compiler.py existe na mesma pasta do .bat
if not exist "compiler.py" (
    echo [ERRO] compiler.py nao encontrado nesta pasta:
    echo         %cd%
    echo         Coloque este .bat na MESMA pasta do compiler.py,
    echo         iq_bot_ui.py, iq_bot_engine.py e broker_connection.py.
    echo.
    pause
    exit /b 1
)

python compiler.py

echo.
echo ============================================================
echo Janela finalizada. Pressione qualquer tecla para fechar.
echo ============================================================
pause >nul
