@echo off
chcp 65001 >nul
title YouTube 轉 MP4 / MP3 與片段截取壓縮工具
setlocal

cd /d "%~dp0"
if not exist "Downloads" mkdir "Downloads"

:: ==================================================
:: 1. 自動偵測可用的 Python 環境（排除損壞安裝）
:: ==================================================
set "PY_EXE="
set "PY_ARGS="

call :TEST_PYTHON "py" "-3.12"
if defined PY_EXE goto CHECK_PACKAGES

call :TEST_PYTHON "%LocalAppData%\Programs\Python\Python312\python.exe" ""
if defined PY_EXE goto CHECK_PACKAGES

call :TEST_PYTHON "C:\Program Files\Python312\python.exe" ""
if defined PY_EXE goto CHECK_PACKAGES

call :TEST_PYTHON "python" ""
if defined PY_EXE goto CHECK_PACKAGES

:: ==================================================
:: 2. 未偵測到可用 Python 時，自動安裝 Python 3.12
:: ==================================================
echo [初始化] 未偵測到可用的 Python 環境，正在自動安裝 Python 3.12...
echo （安裝過程約需 1~2 分鐘，請勿關閉視窗）
echo.
winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements

call :TEST_PYTHON "py" "-3.12"
if defined PY_EXE goto CHECK_PACKAGES

call :TEST_PYTHON "%LocalAppData%\Programs\Python\Python312\python.exe" ""
if defined PY_EXE goto CHECK_PACKAGES

call :TEST_PYTHON "C:\Program Files\Python312\python.exe" ""
if defined PY_EXE goto CHECK_PACKAGES

echo.
echo [錯誤] 自動安裝 Python 失敗，請確認網路連線後重試。
pause
exit /b

:: ==================================================
:: 3. 自動檢查並安裝 yt-dlp 與轉檔元件
:: ==================================================
:CHECK_PACKAGES
"%PY_EXE%" %PY_ARGS% -c "import yt_dlp, imageio_ffmpeg" >nul 2>&1
if errorlevel 1 (
    echo [初始化] 正在安裝下載與音訊/視訊轉檔元件，請稍候...
    "%PY_EXE%" %PY_ARGS% -m pip install --disable-pip-version-check --upgrade yt-dlp imageio-ffmpeg
    if errorlevel 1 (
        echo.
        echo [錯誤] 元件安裝失敗，請檢查網路連線後重試。
        pause
        exit /b
    )
)

:: 取得內建 ffmpeg 路徑
"%PY_EXE%" %PY_ARGS% -c "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())" > "%TEMP%\yt_ffmpeg_path.txt"
set /p "FFMPEG_PATH=" < "%TEMP%\yt_ffmpeg_path.txt"
del /f /q "%TEMP%\yt_ffmpeg_path.txt" 2>nul

:: ==================================================
:: 4. 建立下載模組（支援原生防封鎖、片段截取與進度條）
:: ==================================================
set "RUNNER=%TEMP%\yt_dl_progress.py"
> "%RUNNER%" echo # -*- coding: utf-8 -*-
>> "%RUNNER%" echo import os, sys, yt_dlp
>> "%RUNNER%" echo from yt_dlp.utils import download_range_func
>> "%RUNNER%" echo try: sys.stdout.reconfigure(encoding='utf-8')
>> "%RUNNER%" echo except Exception: pass
>> "%RUNNER%" echo url, fmt_type, quality, fps_mode, ffmpeg_path, is_pl, list_file, t_start, t_end = sys.argv[1:10]
>> "%RUNNER%" echo if os.path.exists(list_file): os.remove(list_file)
>> "%RUNNER%" echo def parse_time(t):
>> "%RUNNER%" echo     parts = [float(x) for x in t.strip().split(':')]
>> "%RUNNER%" echo     if len(parts) == 1: return parts[0]
>> "%RUNNER%" echo     if len(parts) == 2: return parts[0]*60 + parts[1]
>> "%RUNNER%" echo     return parts[0]*3600 + parts[1]*60 + parts[2]
>> "%RUNNER%" echo last_title = ['']
>> "%RUNNER%" echo finished_count = [0]
>> "%RUNNER%" echo saved_files = []
>> "%RUNNER%" echo def hook(d):
>> "%RUNNER%" echo     info = d.get('info_dict') or {}
>> "%RUNNER%" echo     title = info.get('title', '')
>> "%RUNNER%" echo     idx = info.get('playlist_index')
>> "%RUNNER%" echo     total_items = info.get('n_entries') or info.get('playlist_count')
>> "%RUNNER%" echo     if title and title != last_title[0]:
>> "%RUNNER%" echo         last_title[0] = title
>> "%RUNNER%" echo         prefix = f'[{idx}/{total_items}] ' if (is_pl == '1' and idx and total_items) else ''
>> "%RUNNER%" echo         print(f'\n正在下載: {prefix}{title}')
>> "%RUNNER%" echo     if d['status'] == 'downloading':
>> "%RUNNER%" echo         total = d.get('total_bytes') or d.get('total_bytes_estimate') or 0
>> "%RUNNER%" echo         dl = d.get('downloaded_bytes', 0)
>> "%RUNNER%" echo         speed = d.get('_speed_str', 'N/A').strip()
>> "%RUNNER%" echo         eta = d.get('_eta_str', 'N/A').strip()
>> "%RUNNER%" echo         if total ^> 0:
>> "%RUNNER%" echo             pct = min(dl / total, 1.0)
>> "%RUNNER%" echo             filled = int(30 * pct)
>> "%RUNNER%" echo             bar = '█' * filled + '░' * (30 - filled)
>> "%RUNNER%" echo             sys.stdout.write(f'\r進度: [{bar}] {pct*100:5.1f}%% ^| 速度: {speed} ^| 剩餘: {eta}   ')
>> "%RUNNER%" echo         else:
>> "%RUNNER%" echo             sys.stdout.write(f'\r已下載: {dl/1048576:.1f} MB ^| 速度: {speed}   ')
>> "%RUNNER%" echo         sys.stdout.flush()
>> "%RUNNER%" echo     elif d['status'] == 'finished':
>> "%RUNNER%" echo         finished_count[0] += 1
>> "%RUNNER%" echo         sys.stdout.write('\r進度: [' + '█' * 30 + '] 100.0%% ^| 下載完成，正在合併/轉檔...      \n')
>> "%RUNNER%" echo         sys.stdout.flush()
>> "%RUNNER%" echo def pp_hook(d):
>> "%RUNNER%" echo     if d['status'] == 'finished' and fmt_type == '1':
>> "%RUNNER%" echo         fp = (d.get('info_dict') or {}).get('filepath')
>> "%RUNNER%" echo         if fp and fp.lower().endswith('.mp4') and os.path.exists(fp) and fp not in saved_files:
>> "%RUNNER%" echo             saved_files.append(fp)
>> "%RUNNER%" echo opts = {
>> "%RUNNER%" echo     'ffmpeg_location': ffmpeg_path,
>> "%RUNNER%" echo     'quiet': True,
>> "%RUNNER%" echo     'no_warnings': True,
>> "%RUNNER%" echo     'cachedir': False,
>> "%RUNNER%" echo     'retries': 10,
>> "%RUNNER%" echo     'fragment_retries': 10,
>> "%RUNNER%" echo     'progress_hooks': [hook],
>> "%RUNNER%" echo     'postprocessor_hooks': [pp_hook]
>> "%RUNNER%" echo }
>> "%RUNNER%" echo clip_tag = ''
>> "%RUNNER%" echo if t_start != 'NONE' and t_end != 'NONE':
>> "%RUNNER%" echo     s_sec, e_sec = parse_time(t_start), parse_time(t_end)
>> "%RUNNER%" echo     opts['download_ranges'] = download_range_func(None, [(s_sec, e_sec)])
>> "%RUNNER%" echo     opts['force_keyframes_at_cuts'] = True
>> "%RUNNER%" echo     clip_tag = '_片段'
>> "%RUNNER%" echo if is_pl == '1':
>> "%RUNNER%" echo     opts.update({'yesplaylist': True, 'ignoreerrors': True})
>> "%RUNNER%" echo     base = 'Downloads/%%(playlist_title)s/%%(playlist_index)02d - %%(title)s'
>> "%RUNNER%" echo else:
>> "%RUNNER%" echo     opts.update({'noplaylist': True})
>> "%RUNNER%" echo     base = 'Downloads/%%(title)s' + clip_tag
>> "%RUNNER%" echo if fmt_type == '2':
>> "%RUNNER%" echo     opts.update({'format': 'bestaudio/best', 'outtmpl': base + f'_{quality}kbps.%%(ext)s', 'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': quality}]})
>> "%RUNNER%" echo else:
>> "%RUNNER%" echo     h_f = '' if quality == 'best' else f'[height^<={quality}]'
>> "%RUNNER%" echo     f_f = '' if fps_mode == 'auto' else f'[fps^<={fps_mode}]'
>> "%RUNNER%" echo     if f_f:
>> "%RUNNER%" echo         fmt_str = f'bestvideo{h_f}{f_f}+bestaudio/bestvideo{h_f}+bestaudio/best{h_f}/best'
>> "%RUNNER%" echo     else:
>> "%RUNNER%" echo         fmt_str = f'bestvideo{h_f}+bestaudio/best{h_f}/best'
>> "%RUNNER%" echo     opts.update({'format': fmt_str, 'outtmpl': base + '_%%(height)sp%%(fps)sfps.%%(ext)s', 'merge_output_format': 'mp4'})
>> "%RUNNER%" echo try:
>> "%RUNNER%" echo     with yt_dlp.YoutubeDL(opts) as ydl:
>> "%RUNNER%" echo         ydl.download([url])
>> "%RUNNER%" echo except Exception as e:
>> "%RUNNER%" echo     print(f'\n[錯誤詳情] {e}')
>> "%RUNNER%" echo     sys.exit(1)
>> "%RUNNER%" echo if finished_count[0] == 0:
>> "%RUNNER%" echo     print('\n[提示] 無法取得影音串流，請確認連結是否為公開影片，或稍後再試。')
>> "%RUNNER%" echo     sys.exit(1)
>> "%RUNNER%" echo if saved_files:
>> "%RUNNER%" echo     with open(list_file, 'w', encoding='utf-8') as f:
>> "%RUNNER%" echo         for p in saved_files: f.write(os.path.abspath(p) + '\n')

:: ==================================================
:: 5. 建立智慧位元率控制壓縮模組（保證體積縮小）
:: ==================================================
set "COMPRESSOR=%TEMP%\yt_compress.py"
> "%COMPRESSOR%" echo # -*- coding: utf-8 -*-
>> "%COMPRESSOR%" echo import os, re, sys, subprocess
>> "%COMPRESSOR%" echo try: sys.stdout.reconfigure(encoding='utf-8')
>> "%COMPRESSOR%" echo except Exception: pass
>> "%COMPRESSOR%" echo ffmpeg_path, level, target = sys.argv[1], sys.argv[2], sys.argv[3]
>> "%COMPRESSOR%" echo files = []
>> "%COMPRESSOR%" echo if target.endswith('.txt') and os.path.exists(target):
>> "%COMPRESSOR%" echo     with open(target, 'r', encoding='utf-8') as f:
>> "%COMPRESSOR%" echo         files = [line.strip() for line in f if line.strip() and os.path.exists(line.strip())]
>> "%COMPRESSOR%" echo elif os.path.exists(target):
>> "%COMPRESSOR%" echo     files = [target]
>> "%COMPRESSOR%" echo if not files:
>> "%COMPRESSOR%" echo     print('[錯誤] 找不到可壓縮的影片檔案。')
>> "%COMPRESSOR%" echo     sys.exit(1)
>> "%COMPRESSOR%" echo ratio_cfg = {'1': (0.68, '26', 96), '2': (0.48, '29', 96), '3': (0.30, '32', 64)}
>> "%COMPRESSOR%" echo target_ratio, crf, ab_kbps = ratio_cfg.get(level, (0.48, '29', 96))
>> "%COMPRESSOR%" echo scale = ['-vf', 'scale=-2:min(720\\,ih)'] if level == '3' else []
>> "%COMPRESSOR%" echo def get_duration(inp):
>> "%COMPRESSOR%" echo     res = subprocess.run([ffmpeg_path, '-i', inp], stderr=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8', errors='ignore')
>> "%COMPRESSOR%" echo     m = re.search(r'Duration:\s*(\d+):(\d+):(\d+\.\d+)', res.stderr)
>> "%COMPRESSOR%" echo     return int(m.group(1))*3600 + int(m.group(2))*60 + float(m.group(3)) if m else 0
>> "%COMPRESSOR%" echo for idx, inp in enumerate(files, 1):
>> "%COMPRESSOR%" echo     base, _ = os.path.splitext(inp)
>> "%COMPRESSOR%" echo     outp = base + '_已壓縮.mp4'
>> "%COMPRESSOR%" echo     orig_bytes = os.path.getsize(inp)
>> "%COMPRESSOR%" echo     orig_mb = orig_bytes / 1048576
>> "%COMPRESSOR%" echo     dur = get_duration(inp)
>> "%COMPRESSOR%" echo     print(f'\n[{idx}/{len(files)}] 正在壓縮: {os.path.basename(inp)} (原始 {orig_mb:.1f} MB)')
>> "%COMPRESSOR%" echo     if dur ^> 0:
>> "%COMPRESSOR%" echo         orig_kbps = (orig_bytes * 8) / 1000.0 / dur
>> "%COMPRESSOR%" echo         v_kbps = max(int(orig_kbps * target_ratio - ab_kbps), 180)
>> "%COMPRESSOR%" echo         rate_args = ['-crf', crf, '-maxrate', f'{v_kbps}k', '-bufsize', f'{v_kbps*2}k']
>> "%COMPRESSOR%" echo     else:
>> "%COMPRESSOR%" echo         rate_args = ['-crf', '29']
>> "%COMPRESSOR%" echo     cmd = [ffmpeg_path, '-y', '-i', inp, '-c:v', 'libx264', '-preset', 'medium'] + rate_args + scale + ['-c:a', 'aac', '-b:a', f'{ab_kbps}k', '-movflags', '+faststart', '-progress', 'pipe:1', '-nostats', outp]
>> "%COMPRESSOR%" echo     proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8', errors='ignore')
>> "%COMPRESSOR%" echo     for line in proc.stdout:
>> "%COMPRESSOR%" echo         if line.startswith('out_time_us=') and dur ^> 0:
>> "%COMPRESSOR%" echo             try:
>> "%COMPRESSOR%" echo                 us = int(line.split('=')[1].strip())
>> "%COMPRESSOR%" echo                 pct = min((us / 1000000.0) / dur, 1.0)
>> "%COMPRESSOR%" echo                 filled = int(30 * pct)
>> "%COMPRESSOR%" echo                 bar = '█' * filled + '░' * (30 - filled)
>> "%COMPRESSOR%" echo                 sys.stdout.write(f'\r壓縮進度: [{bar}] {pct*100:5.1f}%%   ')
>> "%COMPRESSOR%" echo                 sys.stdout.flush()
>> "%COMPRESSOR%" echo             except Exception: pass
>> "%COMPRESSOR%" echo     proc.wait()
>> "%COMPRESSOR%" echo     if proc.returncode == 0 and os.path.exists(outp):
>> "%COMPRESSOR%" echo         new_mb = os.path.getsize(outp) / 1048576
>> "%COMPRESSOR%" echo         sys.stdout.write('\r壓縮進度: [' + '█' * 30 + '] 100.0%%   \n')
>> "%COMPRESSOR%" echo         if new_mb ^>= orig_mb:
>> "%COMPRESSOR%" echo             os.remove(outp)
>> "%COMPRESSOR%" echo             print(f'[提示] 原檔 ({orig_mb:.1f} MB) 已是極限高壓縮格式，無需再壓縮，已自動保留原檔。')
>> "%COMPRESSOR%" echo         else:
>> "%COMPRESSOR%" echo             ratio = (1 - new_mb / orig_mb) * 100
>> "%COMPRESSOR%" echo             print(f'完成！體積變化: {orig_mb:.1f} MB -> {new_mb:.1f} MB （成功減少 {ratio:.1f}%%）')
>> "%COMPRESSOR%" echo             print(f'儲存位置: {outp}')
>> "%COMPRESSOR%" echo     else:
>> "%COMPRESSOR%" echo         print('\n[錯誤] 此檔案壓縮失敗。')

:: ==================================================
:: 6. 主選單（格式 -> 畫質/音質 -> FPS -> 片段時間）
:: ==================================================
:MENU
cls
echo ==================================================
echo      YouTube 轉 MP4 / MP3 與片段截取壓縮工具
echo ==================================================
echo.
echo   [操作說明]
echo   * 直接貼上 YouTube 網址  -> 下載 MP4 影片或 MP3 音樂
echo   * 輸入 C (Compress 壓縮) -> 壓縮電腦裡的本地影片（或直接拖曳檔案進視窗）
echo   * 輸入 U (Update 更新)   -> 檢查並更新下載核心 (遇無法下載時使用)
echo.
set "USER_INPUT="
set /p "USER_INPUT=請貼上網址、拖入影片，或輸入指令 [C=壓縮 / U=更新]: "
if "%USER_INPUT%"=="" goto MENU

if /i "%USER_INPUT%"=="U" goto UPDATE_CORE
if /i "%USER_INPUT%"=="C" goto LOCAL_COMPRESS
set "CLEAN_PATH=%USER_INPUT:"=%"
if exist "%CLEAN_PATH%" goto LOCAL_COMPRESS_DIRECT

set "URL=%USER_INPUT%"
set "PL_MODE=0"
echo "%URL%" | findstr /i "playlist?" >nul
if not errorlevel 1 goto IS_PURE_PLAYLIST

echo "%URL%" | findstr /i "list=" >nul
if not errorlevel 1 goto ASK_PLAYLIST
goto STEP1_FORMAT

:IS_PURE_PLAYLIST
set "PL_MODE=1"
echo.
echo [偵測到播放清單] 將自動批量下載清單內所有項目！
goto STEP1_FORMAT

:ASK_PLAYLIST
echo.
echo 偵測到此影片屬於某個播放清單，請選擇下載範圍：
echo   [1] 僅下載目前這支單一影片 [預設]
echo   [2] 批量下載整份播放清單
echo.
set "PL_CHOICE=1"
set /p "PL_CHOICE=請輸入選項 (1-2，預設 1): "
if "%PL_CHOICE%"=="2" set "PL_MODE=1"

:: ---------- 步驟 1：選擇下載格式 ----------
:STEP1_FORMAT
echo.
echo [步驟 1] 請選擇下載格式：
echo   [1] MP4 (影片) [預設]
echo   [2] MP3 (純音訊)
echo.
set "FMT_TYPE=1"
set /p "FMT_TYPE=請輸入選項 (1-2，預設 1): "
if "%FMT_TYPE%"=="2" goto STEP2_AUDIO_QUALITY

:: ---------- 步驟 2A：MP4 選擇畫質 ----------
set "FMT_TYPE=1"
echo.
echo [步驟 2] 請選擇影片畫質：
echo   [1] 4K   (2160p)
echo   [2] 2K   (1440p)
echo   [3] FHD  (1080p) [預設]
echo   [4] HD   (720p)
echo   [5] SD   (480p)
echo   [6] 低畫質 (360p)
echo   [7] 自動最高畫質
echo.
set "V_CHOICE=3"
set /p "V_CHOICE=請輸入選項 (1-7，預設 3): "

set "QUALITY=1080"
if "%V_CHOICE%"=="1" set "QUALITY=2160"
if "%V_CHOICE%"=="2" set "QUALITY=1440"
if "%V_CHOICE%"=="3" set "QUALITY=1080"
if "%V_CHOICE%"=="4" set "QUALITY=720"
if "%V_CHOICE%"=="5" set "QUALITY=480"
if "%V_CHOICE%"=="6" set "QUALITY=360"
if "%V_CHOICE%"=="7" set "QUALITY=best"

:: ---------- 步驟 3：MP4 選擇 FPS ----------
echo.
echo [步驟 3] 請選擇目標幀率 (FPS)：
echo   [1] 自動最高 FPS (優先 60fps) [預設]
echo   [2] 60 FPS (高流暢度)
echo   [3] 30 FPS (標準幀率，檔案較小)
echo   [4] 24 FPS (電影幀率)
echo.
set "F_CHOICE=1"
set /p "F_CHOICE=請輸入選項 (1-4，預設 1): "

set "FPS_MODE=auto"
if "%F_CHOICE%"=="2" set "FPS_MODE=60"
if "%F_CHOICE%"=="3" set "FPS_MODE=30"
if "%F_CHOICE%"=="4" set "FPS_MODE=24"
goto STEP4_CLIP

:: ---------- 步驟 2B：MP3 選擇音質（完成後自動跳過 FPS） ----------
:STEP2_AUDIO_QUALITY
echo.
echo [步驟 2] 請選擇 MP3 音質：
echo   [1] 極高音質 (320 kbps) [預設]
echo   [2] 標準音質 (192 kbps)
echo   [3] 省空間音質 (128 kbps)
echo.
set "A_CHOICE=1"
set /p "A_CHOICE=請輸入選項 (1-3，預設 1): "

set "QUALITY=320"
if "%A_CHOICE%"=="2" set "QUALITY=192"
if "%A_CHOICE%"=="3" set "QUALITY=128"
set "FPS_MODE=none"

:: ---------- 步驟 4：選擇是否截取片段時間 ----------
:STEP4_CLIP
set "T_START=NONE"
set "T_END=NONE"
if "%PL_MODE%"=="1" goto START_DOWNLOAD

echo.
echo [步驟 4 / 片段下載] 請選擇下載範圍：
echo   [1] 下載完整內容 [預設]
echo   [2] 指定時間片段 (幾分幾秒 到 幾分幾秒)
echo.
set "CLIP_CHOICE=1"
set /p "CLIP_CHOICE=請輸入選項 (1-2，預設 1): "
if not "%CLIP_CHOICE%"=="2" goto START_DOWNLOAD

echo.
echo 請輸入起訖時間（格式範例：01:30 代表 1分30秒，或 1:05:20 代表 1小時5分20秒）
set /p "T_START=開始時間 (例如 00:30): "
set /p "T_END=結束時間 (例如 02:15): "
if "%T_START%"=="" set "T_START=NONE"
if "%T_END%"=="" set "T_END=NONE"

:: ---------- 開始下載 ----------
:START_DOWNLOAD
echo.
echo 正在解析資訊並開始下載...

set "LAST_DL_LIST=%TEMP%\yt_last_dl.txt"
"%PY_EXE%" %PY_ARGS% "%RUNNER%" "%URL%" "%FMT_TYPE%" "%QUALITY%" "%FPS_MODE%" "%FFMPEG_PATH%" "%PL_MODE%" "%LAST_DL_LIST%" "%T_START%" "%T_END%"
if errorlevel 1 goto DOWNLOAD_FAILED

echo.
echo ==================================================
echo 下載處理完成！
echo ==================================================

if "%FMT_TYPE%"=="2" goto OPEN_DL_FOLDER
if not exist "%LAST_DL_LIST%" goto OPEN_DL_FOLDER

echo.
set "ASK_COMP=N"
set /p "ASK_COMP=是否要立即壓縮剛下載的 MP4 影片以縮小體積？(Y/N，預設 N): "
if /i "%ASK_COMP%"=="Y" (
    set "COMPRESS_TARGET=%LAST_DL_LIST%"
    set "OPEN_FOLDER_PATH=%~dp0Downloads"
    goto CHOOSE_COMPRESS_LEVEL
)

:OPEN_DL_FOLDER
echo.
echo 正在自動開啟 Downloads 資料夾...
start "" "%~dp0Downloads"
echo.
pause
goto MENU

:: ==================================================
:: 7. 智慧檢查並更新下載核心（避免無意義重複下載）
:: ==================================================
:UPDATE_CORE
echo.
echo 正在檢查下載核心版本，請稍候...
for /f "delims=" %%v in ('"%PY_EXE%" %PY_ARGS% -c "import yt_dlp; print(yt_dlp.version.__version__)"') do set "OLD_VER=%%v"
"%PY_EXE%" %PY_ARGS% -m pip install --disable-pip-version-check --quiet --upgrade --pre yt-dlp
for /f "delims=" %%v in ('"%PY_EXE%" %PY_ARGS% -c "import yt_dlp; print(yt_dlp.version.__version__)"') do set "NEW_VER=%%v"

echo.
if "%OLD_VER%"=="%NEW_VER%" (
    echo [狀態] 目前核心已是最新版本 (%NEW_VER%)，無需重複更新！
) else (
    echo [狀態] 已成功從 %OLD_VER% 更新至最新版本 %NEW_VER%！
)
echo.
pause
goto MENU

:: ==================================================
:: 8. 本地影片壓縮流程
:: ==================================================
:LOCAL_COMPRESS
echo.
echo 請將要壓縮的影片檔直接「拖曳」進此視窗，或貼上完整檔案路徑：
set "LOCAL_INPUT="
set /p "LOCAL_INPUT=檔案路徑: "
if "%LOCAL_INPUT%"=="" goto MENU
set "CLEAN_PATH=%LOCAL_INPUT:"=%"

:LOCAL_COMPRESS_DIRECT
if not exist "%CLEAN_PATH%" (
    echo.
    echo [錯誤] 找不到指定的檔案，請確認路徑是否正確。
    pause
    goto MENU
)
set "COMPRESS_TARGET=%CLEAN_PATH%"
for %%F in ("%CLEAN_PATH%") do set "OPEN_FOLDER_PATH=%%~dpF"

:CHOOSE_COMPRESS_LEVEL
echo.
echo 請選擇影片壓縮強度（智慧鎖定原片碼率上限）：
echo   [1] 輕度壓縮（體積約減少 30%%，保留高畫質）
echo   [2] 中度壓縮（體積約減少 50%%，平衡畫質與容量） [預設]
echo   [3] 高度壓縮（體積約減少 70%%，解析度限制最高 720p）
echo.
set "COMP_LEVEL=2"
set /p "COMP_LEVEL=請輸入選項 (1-3，預設 2): "

echo.
"%PY_EXE%" %PY_ARGS% "%COMPRESSOR%" "%FFMPEG_PATH%" "%COMP_LEVEL%" "%COMPRESS_TARGET%"

echo.
echo ==================================================
echo 壓縮作業結束！正在開啟檔案所在資料夾...
echo ==================================================
start "" "%OPEN_FOLDER_PATH%"
echo.
pause
goto MENU

:DOWNLOAD_FAILED
echo.
echo ==================================================
echo [下載失敗] 請檢查上方的錯誤訊息，或確認影片是否為公開狀態。
echo ==================================================
echo.
pause
goto MENU

:TEST_PYTHON
set "CAND_EXE=%~1"
set "CAND_ARGS=%~2"
"%CAND_EXE%" %CAND_ARGS% -c "import linecache, pip" >nul 2>&1
if not errorlevel 1 (
    set "PY_EXE=%CAND_EXE%"
    set "PY_ARGS=%CAND_ARGS%"
)
exit /b