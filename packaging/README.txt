PoniaMDM — 遊戲 metadata 轉換與街機 ROM 驗證
==========================================
Ponia Metadata Manager · Windows 10／11 綠色版

啟動
----
雙擊 PoniaMDM.exe。整個資料夾要一起帶走（_internal 是執行必需的）。
設定、實測結果與截圖都存在 _internal 裡；刪掉 _internal\PoniaMDM.settings.json 就回到初始狀態。
介面語言：預設跟隨作業系統，可在選單「語言」切換（九種語言）。

主要功能
--------
1) 轉換（Pegasus／EmuELEC／自定資料夾）
   在每個機種資料夾裡新增 metadata.ponia.txt。原本的 metadata、圖片、影片與 ROM 都不動。
2) 驗證 → 街機
   檢查每個街機壓縮檔的內容是否完整（缺哪些 ROM、需要哪個母版或 BIOS），
   並在這台電腦上實際跑一次核心，看哪顆能用。
   點任一列可看三張實測截圖，按「有跑起來／卡在開機畫面／沒跑起來」確認；人工確認只決定清單怎麼顯示和 x-core，不算實測。
   「寫回 metadata」會把核心實際跑過的結果（成功和失敗）寫進 metadata.ponia.txt 的 x-core-tested，你按過「有跑起來」的核心寫成 x-core，PoniaEmu 會依此排核心。
3) 匯出實測結果（CSV）
   在「驗證 → 街機」按「匯出實測結果（CSV）」，會產生 runs.csv 與 scan.json，
   格式就是 PoniaIdent 的 tools/l3_add_runs.py 讀的那種，方便把這台電腦的實測結果加進 PoniaIdent。
   程式不會上傳任何東西。
   核心旁的 ✓／✗ 是 PoniaIdent 公開的實測結果（附測試平台），在其他平台測的結果僅供參考。

內附元件
--------
- poniaident（L1／L2 判定）：_internal\poniaident\
- 資料包（MAME 0.289、MAME 2003-Plus、MAME 2010、FBNeo 清單）與 PoniaIdent 公開實測結果：_internal\poniaident\dat\
- libretro 核心：不內附。第一次點「驗證 → 街機」時才下載（fbneo、mame2003_plus、mame2010、mamearcade，放進 _internal\cores\，下載後會做 SHA-256 檢查）。連不上網時，可到 PoniaMDM 的 GitHub Release「arcade-pack」手動下載，再把核心檔放進該資料夾。
- 實測執行器 ponia-l3run：_internal\runner\
各元件的授權見 _internal\poniaident\licenses、_internal\poniaident\dat\licenses 與 _internal\cores\CORES.txt。
FBNeo、MAME 2003-Plus 的授權只允許非商業使用，本程式免費散布。

注意
----
- 驗證不會修改、搬動或重新命名任何 ROM。
- 實測只判斷「核心能不能載入並出現會動的畫面」，不評估速度與音效。

專案網址：https://github.com/ponia2026/PoniaMDM/
