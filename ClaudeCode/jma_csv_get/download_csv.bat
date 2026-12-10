@echo off
setlocal

rem 気象庁「最新の1時間降水量（全観測所）」CSVをダウンロードして csv フォルダに保存する
rem 処理の開始・終了とエラー内容は logs フォルダのログファイルに記録する

set "URL=https://www.data.jma.go.jp/stats/data/mdrr/pre_rct/alltable/pre1h00_rct.csv"
set "OUT_DIR=%~dp0csv"
set "LOG_DIR=%~dp0logs"

if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

rem 実行日時（yyyyMMdd_HHmmss）を取得してファイル名に付ける
call :get_now TIMESTAMP yyyyMMdd_HHmmss
set "OUT_FILE=%OUT_DIR%\pre1h00_rct_%TIMESTAMP%.csv"
rem ログファイルは日付ごとに1ファイル（追記）
set "LOG_FILE=%LOG_DIR%\download_csv_%TIMESTAMP:~0,8%.log"
rem curl のエラーメッセージを一時的に受け取るファイル
set "ERR_FILE=%TEMP%\download_csv_%TIMESTAMP%.err"

call :log_info 処理開始

if not exist "%OUT_DIR%" mkdir "%OUT_DIR%"
if not exist "%OUT_DIR%" (
    call :log_error 保存先フォルダを作成できませんでした: %OUT_DIR%
    goto :failed
)

echo ダウンロード中: %URL%
curl.exe -f -s -S -L -o "%OUT_FILE%" "%URL%" 2>"%ERR_FILE%"
set "CURL_RC=%errorlevel%"
if not "%CURL_RC%"=="0" (
    call :log_error ダウンロードに失敗しました（curl 終了コード: %CURL_RC%）: %URL%
    rem curl が出力したエラーメッセージをログに書き出す
    for /f "usebackq delims=" %%e in ("%ERR_FILE%") do call :log_error %%e
    rem 途中まで書き込まれたファイルが残っていれば削除する
    if exist "%OUT_FILE%" del "%OUT_FILE%"
    goto :failed
)

if exist "%ERR_FILE%" del "%ERR_FILE%"
echo 保存しました: %OUT_FILE%
call :log_info 処理終了（正常） 保存先: %OUT_FILE%
endlocal
exit /b 0

:failed
if exist "%ERR_FILE%" del "%ERR_FILE%"
call :log_error 処理終了（異常）
endlocal
exit /b 1

rem ---------------------------------------------------------------
rem 現在日時を指定の書式で取得する  使い方: call :get_now 変数名 書式
:get_now
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format %~2"') do set "%~1=%%i"
exit /b 0

rem 通常のログを1行追記する  使い方: call :log_info メッセージ
:log_info
call :get_now LOG_TIME "yyyy-MM-dd_HH:mm:ss"
>>"%LOG_FILE%" echo [%LOG_TIME:_= %] [INFO]  %*
exit /b 0

rem エラーログを1行追記し、画面にも表示する  使い方: call :log_error メッセージ
:log_error
call :get_now LOG_TIME "yyyy-MM-dd_HH:mm:ss"
>>"%LOG_FILE%" echo [%LOG_TIME:_= %] [ERROR] %*
>&2 echo [ERROR] %*
exit /b 0