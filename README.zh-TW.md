# PoniaMDM（Ponia Metadata Manager）

[English](README.md) | [简体中文](README.zh-CN.md) | 繁體中文

Windows 桌面程式：把遊戲 metadata 轉成 Ponia metadata（`metadata.ponia.txt`），並在你自己的電腦上檢查街機 romset。

技術：Python（FastAPI + pywebview）／Vue 3（Vite）。

## 轉換
- Pegasus Frontend（`metadata.pegasus.txt`）
- EmuELEC／EmulationStation（`gamelist.xml`）
- 你自己整理的 ROM 資料夾：依副檔名、壓縮檔內容、光碟檔頭與資料夾名稱判斷每個檔案的機種。請一個資料夾只放同一種機種；判斷不出的檔案會跟著同資料夾其他檔案的機種走。

每個來源都會在原本的 metadata 旁邊新增 `metadata.ponia.txt`；原檔、圖片與 ROM 一律不動。重新轉換只會覆蓋本工具自己寫的檔，「刪除資料」也只刪那些。自定資料夾另有一個選項，可以取代別人寫的 `metadata.ponia.txt`（舊檔另存為 `.bak`，裡面的遊戲名稱與說明會保留）。

文字可以維持原樣、轉成繁體，或轉成簡體（來源已經是哪一種，那個選項就會灰掉）。

## 街機檢查
用內附的 [PoniaIdent](https://github.com/ponia2026/PoniaIdent) 讀每個街機壓縮檔：哪些組是完整的、缺哪些檔、缺哪個母版或 BIOS。接著在這台電腦上用 libretro 核心實際跑一次，列出哪些能玩。PoniaIdent 已經有公開實測紀錄的檔案，會直接列為能玩，不再重跑。

- 「播放」按鈕會開一個有畫面和聲音的視窗，讓你用肉眼確認。
- 你指定的 BIOS 資料夾優先於掃描資料夾裡找到的檔；BIOS 對某個核心不夠用時會提醒你。
- 你跑出來的結果可以匯出成一批（`runs.csv` 加 `scan.json`），提供給 PoniaIdent。程式不會上傳任何東西。
- 核心要另外下載（GitHub Release 的 `arcade-pack`），第一次開啟街機檢查時才會取得。

不含任何 ROM 或 BIOS。

## 目錄
- `backend/ponia_mdm/`：API、偵測、轉換、寫檔、街機檢查
- `runner/`：`ponia-l3run`，載入核心並跑一個遊戲的小程式（播放視窗也是它）
- `frontend/`：Vue 3 介面（`src/locales/` 是九種語言的介面文字，zh-TW 是來源語言）
- `docs/`：Ponia metadata 定義與 PoniaGDB 計畫

## 從原始碼執行
```
cd frontend && npm install && npm run build
cd ../backend && python3 -m ponia_mdm.app            # 原生視窗（pywebview），不行就用瀏覽器
python3 -m ponia_mdm.app --headless --lan            # 只開伺服器，用瀏覽器開 http://<主機>:8765/
python3 -m ponia_mdm convert pegasus <roms 資料夾>   # 命令列：pegasus | emuelec | folder
```

## Windows 綠色版
把 `PoniaMDM-portable.zip` 解壓縮到任何地方，執行 `PoniaMDM.exe`：免安裝，設定存在 exe 旁邊的 `_internal` 資料夾
（Windows 10／11；使用系統內建的 WebView2，沒有的話改用預設瀏覽器）。

發佈包還包含 `poniaident` 與它的資料包，以及 `ponia-l3run.exe`；`packaging/` 放打包腳本（`build_pack.py` 建資料包，`runner/Makefile` 用 mingw-w64 編 runner）。
`.github/workflows/build-windows.yml` 只能手動觸發，只編 exe，不會做出發佈包。

## 授權
GPL-3.0-or-later。因為 FBNeo 與 MAME 2003-Plus 的條款，整個套件不可販售，也不可放進付費產品；詳見 `NOTICE.md`。
