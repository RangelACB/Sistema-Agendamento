@echo off
REM ======= CONFIGURAÇÕES =======
set PGPATH="C:\Program Files\PostgreSQL\18\bin"
set BACKUPDIR="C:\agenda\BKP"
set DBNAME=agenda
set USER=postgres
set /p PASSWORD="Digite a senha do PostgreSQL: "

REM ======= DATA E HORA =======
set DATESTAMP=%date:~6,4%-%date:~3,2%-%date:~0,2%
set TIMESTAMP=%time:~0,2%-%time:~3,2%
set FILENAME=%DBNAME%_%DATESTAMP%_%TIMESTAMP%.backup

REM ======= CRIA BACKUP =======
echo Iniciando backup do banco %DBNAME% em %DATESTAMP% %TIMESTAMP%
set PGPASSWORD=%PASSWORD%
%PGPATH%\pg_dump.exe -U %USER% -F c -b -v -f "%BACKUPDIR%\%FILENAME%" %DBNAME%

echo Backup concluído: %BACKUPDIR%\%FILENAME%
echo.
pause
