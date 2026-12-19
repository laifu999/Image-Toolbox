# Image Toolbox v1.2.0

Image Toolbox 是 Windows 11 與 Apple Silicon macOS 的繁體中文離線圖片工具。頁面包含圖片格式轉換、圖片壓縮、尺寸調整、批次重新命名、圖片資訊、動圖轉換、PDF 轉 Markdown、透明背景處理與設定。PDF 本機解析擴充功能目前提供 Windows x64 安裝，macOS ARM64 仍待驗證。

版本摘要請見 [CHANGELOG.md](CHANGELOG.md)。安裝與問題回報請見 [SECURITY.md](SECURITY.md)。

## 開源授權與使用方式

Image Toolbox 的自有原始碼、安裝腳本與原創文件採用 [MIT 授權](LICENSE)。個人與企業均可免費使用、修改、再散布及商業使用，也可以販售原版或修改版。提供軟體副本或使用其重要部分時，請一併保留著作權聲明與完整 MIT 授權文字。MIT 不要求公開修改後的原始碼。

主程式圖示及相關自製美術素材由 OpenAI GPT 生成，在維護者有權授權的範圍內同樣適用 MIT。第三方軟體、模型、圖示庫及另有權利聲明的素材各自適用原條款。若要發布含執行環境、編解碼器或模型的版本，請先核對[第三方聲明與發布條件](THIRD_PARTY_NOTICES.md)。

本專案提供原始碼和安裝腳本。請從原始儲存庫取得檔案，在新的私人資料夾使用一般使用者權限安裝。首次安裝需要網路，請勿執行來路不明的整合包。離線處理仍有解析惡意檔案的風險。

[第三方元件與發布範圍](THIRD_PARTY_NOTICES.md) 列出 Qt、影像編解碼器、FFmpeg、PDF 引擎與模型的授權。下載模型、商業使用或提供線上服務前，請先確認相應條款。此儲存庫不提供模型權重、FFmpeg 執行檔或含第三方環境的安裝包。

## 透明背景處理

1. 開啟「PDF 轉 Markdown」下方的「透明背景處理」。新增檔案、資料夾或拖曳匯入，也可從剪貼簿匯入。此工具在本機依顏色與透明度處理，不需要下載模型。
2. 選取檔案，依下表設定操作方式。預設開啟即時預覽，關閉後按「更新預覽」。動圖可播放、暫停、逐幀檢視或拖曳滑桿，原圖與結果同步顯示。棋盤格、白色與黑色只改變檢視背景。
3. 選擇輸出資料夾與格式，按「開始處理」。整份清單共用處理參數，混合清單可分別指定靜態與動圖格式。剪貼簿暫存圖片須選擇自訂輸出資料夾。輸出加上 `_transparent`，同名時自動編號。取消會保留已完成的檔案。

| 操作方式 | 使用方式 |
| --- | --- |
| 指定顏色去背 | 按色塊選色，或用滴管點選原圖。容差越大，移除的色彩範圍越廣。預設只移除與圖片邊界相連的背景。主體與背景同色且相連時可能誤刪。 |
| 裁切透明區域 | 依非全透明像素裁切，預設保留 12 px。動圖以所有影格的共同範圍裁切。整張圖或整部動畫全透明時保留原尺寸。 |
| 透明背景填色 | 選擇純色填入透明區域，半透明像素會與底色混合，輸出不透明。 |
| 去背邊緣修正 | 調整既有透明邊緣。柔化 0–10 px、收縮 0–5 px，均以原圖像素計算。兩項設為 0 可保留原透明度。 |

- 靜態圖片預設輸出 PNG，也可選無損 WebP、TIFF。JPEG 不支援透明度，僅限填色模式。請勿假設輸出會保留原始 EXIF 或 ICC 資訊。
- 動圖支援 GIF、APNG（含副檔名為 `.png` 的動畫）與動態 WebP，預設各自保留原格式。取色會套用至所有影格。動圖結果不提供剪貼簿複製。
- GIF 的 Alpha 小於 128 時轉為全透明，其餘為不透明。需要半透明邊緣請選 APNG 或無損動態 WebP。轉檔會依目標格式調整影格延遲精度，GIF 為 10 ms，WebP 為 1 ms。播放器可能調整極短延遲。

## PDF 轉 Markdown

1. Windows x64 使用者請將安裝包完整解壓縮到可寫入的資料夾。沿用下方「安裝與啟動」步驟。主程式安裝不會下載 MinerU 或模型。
2. 開啟「動圖轉換」下方的「PDF 轉 Markdown」→「管理引擎」。首次使用時，分別確認「安裝引擎」和「下載模型」。兩組模型約 2.10 GB，另需獨立 Python 環境和暫存空間。已顯示就緒時無須重裝。
3. 加入 PDF 或資料夾，選擇輸出資料夾及格式，按「開始處理」。程式會依序處理清單內全部檔案。每份產生獨立子資料夾，同名時加上序號。保留圖片時移動整個資料夾，或直接選 ZIP。
4. 「管理引擎」可分別更新、修復或移除引擎與模型。移除時會先顯示位置，確認後移至資源回收筒，保留來源和已輸出文件。

[PDF 參數、資料位置、授權與平台驗收](docs/pdf-release.md) · [固定版本與模型來源](docs/mineru-engine.md)

以下歷史測試數據屬於原有圖片與動圖工具，不涵蓋本次 PDF 擴充功能與透明背景處理。Mac 建置指令需在完整專案原始碼目錄執行。

## MacBook Air M1

環境為 **macOS 13 以上**、原生 **ARM64 Python 3.11**。在 Mac 終端機使用以下指令。Windows 與 macOS 共用程式及 `requirements.txt`，各自建立虛擬環境。首次取用套件時需要網路。

```sh
cd "/path/to/Image Toolbox"
uname -m
python3.11 -c 'import platform; print(platform.machine())'
sh scripts/install_macos.sh
sh scripts/start_macos.sh
```

前兩行檢查應印出 `arm64`。Python 不在 PATH 時，可用 `PYTHON311="/path/to/python3.11" sh scripts/install_macos.sh`。安裝腳本只採用適用的 wheel；PySide6 Essentials／shiboken6 6.10.2 發行 macOS 13+ universal2，Pillow 13.0.0 和 pillow-heif 1.9.0 均發行 Python 3.11 的 macOS ARM64 wheel。HEVC 實際讀寫仍由程式試編解碼確認。 [Python for macOS](https://docs.python.org/3.11/using/mac.html) · [PySide6 Essentials](https://pypi.org/project/PySide6-Essentials/6.10.2/) · [shiboken6](https://pypi.org/project/shiboken6/6.10.2/) · [Pillow](https://pypi.org/project/Pillow/13.0.0/) · [pillow-heif](https://pypi.org/project/pillow-heif/1.9.0/)

Windows 的檔案總管右鍵整合與桌面捷徑設定在 macOS 隱藏。一般快捷鍵用 Command，清單也接受 Mac 鍵盤上的退格刪除鍵。介面優先使用 PingFang TC（若可用），由 Qt 負責 Retina 比例與字型替代。從終端機傳檔案時可用 `sh scripts/start_macos.sh --page info -- "/path/to/相片 甲 & 乙.heic"`，同一份安裝的第二個程序會透過本機 socket 把路徑交給既有視窗。

批次重新命名沿用 Windows 相容的檔名規則。macOS 依磁碟實際目錄項目比對已存在的大小寫變體，並處理 Unicode 正規等價。新目標名稱的競爭或同卷碰撞在發佈時仍由檔案系統拒絕。完整暫存檔以同檔案系統的 hard link 無覆蓋發佈；不支援 hard link 的外接卷（如 exFAT）會回報失敗，建議改選本機 APFS。這個安全限制也適用於該卷上的直接重新命名。

### 在 Mac 執行離屏測試

```sh
QT_QPA_PLATFORM="offscreen:configfile=tests/offscreen.json" \
  .venv-macos/bin/python -X faulthandler -m unittest discover -s tests -v
.venv-macos/bin/python -m pip check
```

Windows 右鍵登錄替身與 .lnk 測試會在 Mac 略過。兩個真實 iPhone 檔案可用原本的 `IMAGE_TOOLBOX_IPHONE_X`、`IMAGE_TOOLBOX_IPHONE_15_PRO` 環境變數加入。離屏測試的剪貼簿限 Qt 測試程序，與系統剪貼簿分開。

### 在 Mac 建立 Image Toolbox.app

先完成環境安裝與測試，再從專案根目錄執行。建置要在原生 ARM64 Mac，必要時先安裝 Xcode Command Line Tools（`xcode-select --install`）。

```sh
.venv-macos/bin/python -m pip install --only-binary=:all: -r packaging/requirements-macos-build.txt
.venv-macos/bin/python -m PyInstaller --clean "packaging/Image Toolbox macOS.spec"
file "dist/Image Toolbox.app/Contents/MacOS/Image Toolbox"
codesign --verify --deep --strict "dist/Image Toolbox.app"
```

若專案位於同步資料夾，且 `codesign` 回報 Finder 資訊或 resource fork 錯誤，請在 PyInstaller 指令加上 `--distpath "$HOME/Image Toolbox Builds"`，並以新輸出路徑驗證執行檔架構和簽章。 [Apple 簽章錯誤說明](https://developer.apple.com/library/archive/qa/qa1940/_index.html)

設定使用 ARM64 onedir bundle，預期在 `dist/Image Toolbox.app` 內包含 Python 執行環境、Qt plugins、Pillow、pillow-heif 與資源。Dock 圖示使用由已追蹤 PNG 生成的 `assets/icons/icon.icns`；需重建時執行 `.venv-macos/bin/python scripts/generate_macos_icon.py`。這是本機測試打包流程，對外發行的 Developer ID 簽署、公證及 Gatekeeper 驗收尚未進行。 [PyInstaller 打包設定](https://pyinstaller.org/en/stable/spec-files.html)

在 macOS 27.0.1、ARM64 Python 3.11.18 上，65 項離屏回歸中 63 項通過，略過 2 項 Windows 專屬測試。通過的測試包含兩份真實 iPhone HEIC 樣本、模擬拖入 Apple 增益圖 JPEG，以及異常退出後重新啟動。App 已通過 ARM64、ad hoc 簽章、離屏啟動與第二個程序轉送檔案路徑的驗證。

**待 Mac 人工驗收**包括 Finder 雙擊啟動及拖曳匯入、原生剪貼簿、實體 Command／Delete、Retina 與繁中顯示、APFS 大小寫兩種卷與外接卷、長路徑，以及在未安裝 Python 的 Apple Silicon Mac 上執行。

**Phase 5 Windows 回歸**：Python 3.11.9 與既有鎖定套件，Qt offscreen 共 61 項，60 項通過，1 項僅適用 POSIX 的 socket 目錄權限測試略過，耗時 80.184 秒。原有 57 項全數通過，含兩份真實 iPhone HEIC 樣本。Windows 啟動及退出離屏測試、`pip check`、ICNS 解析與 Retina 表示檢查、兩個 shell 腳本的語法及非 Mac 阻擋檢查均通過。

## 安裝與啟動

1. 確認已安裝 Python 3.11.9，並可使用 Windows 的 Python Launcher（`py`）。
2. 在檔案總管雙擊 `install.bat`。它會在專案內建立或更新 `.venv`，安裝 PySide6 Essentials 6.10.2、Pillow 13.0.0 及 pillow-heif 1.9.0。下載套件時需要連線。
3. 雙擊 `start.vbs`，或用 `start.bat` 啟動。無主控台的啟動方式會呼叫專案內的 `pythonw.exe`。
4. 到軟體的「設定」→「建立桌面捷徑」。成功建立後，雙擊桌面的 **Image Toolbox** 即可開啟。捷徑使用專案內的 ICO 與正確的工作目錄。

也可手動執行 `scripts\create_shortcut.ps1`。從專案根目錄使用以下指令時，執行原則只適用於該次 PowerShell 行程。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\create_shortcut.ps1
```

如果 Windows 的桌面資料夾無法寫入，可以建立同樣的捷徑於專案根目錄，或直接雙擊 `start.vbs`。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\create_shortcut.ps1 -DesktopDirectory (Get-Location).Path
```

## 圖片格式轉換

1. 在「圖片格式轉換」加入單張或多張圖片。
2. 選擇輸出格式及適用的畫質、EXIF、方向與背景設定。ICO 可指定單一尺寸、全部尺寸，或輸入以逗號分隔的自訂尺寸。
3. 以「瀏覽」選擇自訂資料夾，或以「用原資料夾」將各張輸出放在其來源旁。
4. 點選「開始處理」。清單顯示每張圖片的狀態。點選清單項目可查看原圖、實際輸出尺寸、檔案大小及失敗或略過原因。批次結束後可檢視輸出預覽。
5. 點選「取消處理」可停止排程。若編解碼器正在處理，會等待該次操作返回並清除尚未發佈的暫存檔。已完成的輸出會保留。

| 項目 | 支援格式 |
| --- | --- |
| 讀取 | HEIC／HEIF、PNG／APNG、JPG／JPEG、WebP、BMP、TIFF／TIF、ICO、GIF |
| 寫入 | PNG、JPG、WebP、BMP、TIFF、ICO、HEIC、HEIF |

格式清單依本機載入的解碼器與編碼實測結果顯示。HEIC 與 HEIF 選項使用同一個 HEVC 編碼器，分別輸出 `.heic` 與 `.heif`。PNG 使用無損壓縮。一般轉換維持像素尺寸，自動方向修正可能交換寬高。ICO 依所選尺寸等比例置中並填透明留白。JPG、BMP 的透明處預設填白色，可改成黑色。

批次逐張處理。原始檔案維持唯讀，同名輸出以 `_1`、`_2` 依序編號，包含轉換到原本的副檔名。完整寫入後才發佈輸出，失敗檔案不影響其他項目。

### 來源相容性

- HEIC／HEIF 預設輸出主影像，保留相容 ICC 並處理方向。有 SDR 主照片的增益圖 HEIC 直接使用該張 SDR 照片。
- 若 JPEG 內的第二張影像可確認為 Apple HDR 增益圖，「第一張」模式可轉換 SDR 主照片，並提示增益圖未保留。關閉「允許略過 HEIF／JPEG 輔助影像」可略過此類檔案。無法確認主影像的 MPO 與影像序列會略過。
- 多影格、多頁來源可選擇第一張、指定一張或全部分開輸出。全部輸出會使用流水編號，原有動畫時序與封裝不會隨輸出保留。多尺寸 ICO 可選最大尺寸或指定方形尺寸。進度以來源檔案計數，結果預覽顯示該來源的第一份輸出。
- 確認來源是 SDR 時，可開啟「SDR 16-bit 灰階轉 8-bit」，把無號 16-bit 灰階 PNG／TIFF 的完整色階縮放到 8-bit。PQ／HLG 等 HDR 主影像、其他無法可靠處理的高位元深度格式及超過 6,400 萬像素的來源會顯示原因。HDR 色調映射不在本階段範圍。
- PNG、JPG、WebP、TIFF、HEIC／HEIF 可保留適用的 ICC 及 EXIF。BMP 與 ICO 不寫入這兩種中繼資料。轉換會重新建立目標格式的中繼資料結構，來源縮圖、其他中繼資料及廠商專屬欄位的完整往返不在支援範圍。

## 圖片壓縮

- 「自訂畫質」可調整 JPG／WebP；PNG 使用無損最佳化。
- 「目標檔案大小」支援 KB 與 MB，分別以 1,024 與 1,048,576 位元組計算。會優先保留原解析度並嘗試較高的可行畫質。允許降低解析度時才會縮小。無法在限制內輸出時會回報失敗。
- 「優先保留畫質與解析度」使用無損 PNG／WebP，JPG 則以高畫質重新編碼。此模式會確認成品確實比原檔小。預覽區顯示前後大小、尺寸和位元組變化百分比。

## 尺寸調整

- 可設定寬高、百分比、最長邊或最短邊。鎖定長寬比例時，指定寬高是圖片必須符合的尺寸範圍，原比例會按各來源分別計算。預設僅縮小。
- 支援 Nearest Neighbor、Bilinear、Bicubic 和 Lanczos，預設使用 Lanczos。Nearest Neighbor 適合保留像素圖的硬邊。
- 「僅修改 DPI」保持像素尺寸，輸出無損 PNG 或 TIFF。「依列印尺寸及 DPI」則用毫米和 DPI 計算像素尺寸，仍受比例鎖定與僅縮小選項約束。增加 DPI 或重新取樣不會增加原始細節。
- 壓縮與尺寸調整使用與格式轉換相同的背景工作、取消機制及安全輸出，並預設使用多影格來源的第一張或 HEIF 主影像。結果會標明省略的內容。

## 批次重新命名

1. 加入檔案，拖曳清單列排序，或依檔名、EXIF 拍攝時間、檔案修改時間及大小排序。缺少拍攝時間的檔案會排在最後。
2. 設定搜尋取代、移除文字、前後綴、編號和副檔名大小寫。完整檔名欄可用 `{name}`、`{date}` 和 `{number}`，例如 `{date}_{name}_{number}`。先搜尋取代和移除原檔名中的文字，再套用完整檔名與其餘規則。拍攝日期使用 `YYYYMMDD_HHMMSS`。缺少所需日期時該計畫會標示錯誤。副檔名僅允許調整大小寫。
3. 確認原檔名與即時預覽。預設複製後命名，可選擇輸出資料夾。直接重新命名會顯示確認提示，並在原資料夾以暫存名稱處理交換、循環與僅大小寫的變更。
4. 所有目的檔名在執行前都會檢查，且發佈時不覆蓋現存檔案。遇到取消或失敗會嘗試回復，無法回復時會顯示保留的檔案位置。命名會保留圖片位元組，無需重新編碼。
5. 「復原本次」只保留目前工作階段中最後一次成功操作。復原複製前會確認副本仍是本程式建立且內容未改動的版本。原始位置被占用或檔案已被替換時，操作會停止並留下現有檔案。

## 圖片資訊與中繼資料

- 圖片資訊會識別檔案的實際格式，提供尺寸、像素、比例、DPI、色彩、透明資料、ICC、影格／頁數及可讀的 EXIF 拍攝資訊。無法讀取的欄位顯示「無資料」。可按欄位旁的「複製」，或使用「複製全部資訊」。
- 中繼資料移除目前支援 JPG、PNG、WebP，並輸出新檔。可選標準 GPS、相機／拍攝資料、全部 EXIF、XMP／IPTC 等附加資料，並決定是否保留 ICC。預設保留 ICC。HEIC／HEIF、TIFF 與其他格式保留資訊讀取能力。
- 一般移除會保留原始壓縮影像。若移除方向標記會改變顯示方向，預設略過。明確允許重編後，可重排支援的單影格 SDR 像素。PNG 與 WebP 使用無損重新編碼，JPG 使用有損重新編碼。輸出發佈前會重新讀取，確認所選資料已移除、方向與尺寸正確，並驗證選擇保留的 ICC。
- 標準欄位的移除範圍包含可辨識的 EXIF、一般 XMP 與 PNG 文字欄位。廠商私有資料、未支援的延伸 XMP、舊式文字 EXIF 與部分非標準容器結構不提供完整清除保證，遇到無法驗證的資料會提示略過。GPS 模式本身不是完整匿名化。

## 其他介面操作

- 每個工具有各自的檔案清單。可拖曳檔案或資料夾、加入資料夾內支援的檔案、移除選取項目或清空清單。
- 點選清單項目查看原始圖片，雙擊可開啟較大的預覽。清單右鍵可開啟原檔或輸出所在資料夾，以及複製完整路徑或實際輸出圖片。
- 可拖曳區域之間的分隔線。窄視窗會自動收合導覽列，參數欄可垂直捲動。
- 在「設定」→「介面縮放」選擇 85%、100%、110%、125% 或 150%。調整立即套用到字體、圖示、控制項及間距，並在下次啟動時保留。
- 參數欄會依目前格式或模式顯示適用的設定。切回原格式或模式時，先前輸入的適用值仍可使用。
- 格式轉換、壓縮、尺寸調整、重新命名及圖片資訊共用一個背景工作池，使用 Pillow 與 pillow-heif 讀取支援的圖片。
- 設定存放在 Windows 帳戶的本機應用程式資料目錄。主視窗與分隔線配置會保留，開啟「記憶上次使用設定」也會保存工具參數。預設集可直接套用至工具。工作階段的檔案清單、個別工作的輸出路徑與圖片內容不會儲存。可在設定中明確指定全域預設輸出資料夾。

## Windows 整合與快捷鍵

- 「設定」中的「Windows 右鍵選單整合」預設關閉。啟用後，選取一張支援的圖片，在檔案總管的「顯示其他選項」尋找「Image Toolbox（單張）」。可快速轉成 PNG、JPG、WebP，或開啟壓縮、尺寸調整、圖片資訊或格式轉換頁面。登錄項目僅使用目前使用者的 HKCU，關閉設定可移除。
- 快速轉換確認後才開始，採用預設畫質，維持像素尺寸，並輸出至原圖所在資料夾。同名自動加編號。確認視窗會說明可能損失的資訊並顯示處理進度。右鍵入口限單一檔案，批次使用應用程式匯入、剪貼簿或啟動參數。
- 「從剪貼簿匯入」可讀取複製的本機檔案與點陣圖片。點陣圖片使用暫存 PNG，並須選擇獨立輸出資料夾。刪除清單項目或關閉程式後會清理暫存圖片。「複製結果圖片」使用完整輸出，並保留可用的透明度。剪貼簿僅在主動操作時讀取。
- 設定頁列有快捷鍵。Ctrl+O 加檔案、Ctrl+Shift+O 加資料夾、Ctrl+V 匯入剪貼簿、Ctrl+C 複製結果或資訊、Ctrl+A 全選清單、Delete 移除清單項目、Ctrl+Z 復原本次命名、Esc 取消工作或關閉對話框。文字欄位保留原有編輯快捷鍵，從清單移除不會刪除原檔。

可從 PowerShell 傳入頁面及多個檔案路徑。已開啟的視窗會收到新檔案。

```powershell
& "$env:WINDIR\System32\wscript.exe" .\start.vbs --page resize -- 'C:\相片\甲 & 乙.png' 'C:\相片\丙.jpg'
& "$env:WINDIR\System32\wscript.exe" .\start.vbs --quick WebP -- 'C:\相片\甲 & 乙.png'
```

### 人工驗收

1. 用兩張測試圖片（包含中文、空格或 `&` 檔名）。到設定啟用右鍵整合，在檔案總管單選圖片，確認「顯示其他選項」列出 Image Toolbox。開啟「查看圖片資訊」，確認選定圖片出現在正確頁面。
2. 單選圖片測試快速轉換。確認開始前有資訊損失提示，輸出放在原資料夾且原檔保留。多選兩張圖片，確認單張入口未出現。最後回設定關閉整合並確認入口移除。
3. 在設定建立桌面捷徑。從 Windows 實際桌面雙擊捷徑，確認使用專案 ICO、可開啟 Image Toolbox，並且沒有主控台視窗。Windows 重新導向桌面時，請在重新導向的位置查看捷徑。
4. 若要驗收系統剪貼簿，可分別貼上 Windows 截圖與從檔案總管複製的多張圖片，再把透明輸出複製至支援透明度的應用程式確認。

## 專案結構

```text
Image Toolbox/
├── main.py
├── app/
│   ├── application.py
│   ├── ui/
│   │   ├── main_window.py
│   │   └── pages/
│   ├── widgets/
│   ├── config/
│   ├── utils/
│   ├── integration/
│   ├── core/
│   └── workers/
├── assets/
│   ├── icons/
│   └── styles/
├── scripts/
│   ├── create_shortcut.ps1
│   └── generate_icon.py
├── tests/
│   ├── test_conversion.py
│   ├── test_processing.py
│   ├── test_management.py
│   ├── test_integration.py
│   ├── offscreen.json
│   └── test_ui.py
├── install.bat
├── start.bat
├── start.vbs
├── requirements.txt
├── .gitignore
└── README.md
```

`app/ui/pages/` 集中各工具的參數與操作，`app/widgets/` 提供清單、預覽、分隔元件及輸出控制項。`app/core/` 提供獨立於 Qt 的格式能力、圖片讀取、編碼、錯誤分類與安全輸出。`app/workers/` 以 Qt Signal 傳回批次進度、轉換結果和預覽。

### 共用介面規範

- `app/config/theme.py` 集中管理淺色、深色和跟隨系統的配色。`app/config/metrics.py` 提供字體、間距、圓角和控制項尺寸，版面尺寸透過 `metric()` 隨介面縮放。`assets/styles/application.qss` 根據這些設定繪製共用控制項。
- 工具頁沿用 `ToolPage` 的可調整三欄工作區與底部輸出列。動圖轉換頁使用雙預覽與時間軸，參數使用 `Parameters`，底部沿用共用的輸出資料夾與進度控制風格。批次的主要動作放在右下方。
- 功能圖示使用 `app/widgets/icons.py` 的單色線條 SVG。純圖示按鈕提供工具提示及無障礙名稱。工具列與側邊欄以分隔線區分，藍色用於選取、焦點與主要動作。[Apple HIG 側邊欄](https://developer.apple.com/design/human-interface-guidelines/sidebars) · [工具列](https://developer.apple.com/design/human-interface-guidelines/toolbars) · [深色模式](https://developer.apple.com/design/human-interface-guidelines/dark-mode)

動圖功能的選用依賴、操作及驗證方式見 [動圖轉換說明](docs/animation-ui.md)。

## 開發與測試

```powershell
$env:QT_QPA_PLATFORM = 'offscreen:configfile=tests/offscreen.json'
.\.venv\Scripts\python.exe -X faulthandler -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m pip check
```

核心測試涵蓋實際 HEVC、16-bit 灰階、HDR 保護、多頁 TIFF、ICO 尺寸、JPG／WebP 畫質、PNG 像素一致性、大小目標、尺寸／DPI、ICC／EXIF 及安全輸出。Qt 測試驗證七個頁面、不同縮放、批次、取消、實際輸出預覽和處理時的介面回應。

Phase 2C 回歸保留既有 31 項測試，另涵蓋組合命名、循環與失敗回復、復原防護、剪貼簿、實際格式辨識、GPS 與 EXIF 處理、ICC 和方向驗證。公開相機樣本測試可以選擇啟用，本機工具執行期間全程離線。

本版在 Windows 啟用兩份 iPhone 樣本後執行完整套件，43 項測試全部通過。已透過 `start.vbs` 實際開啟 GUI 並切換兩個 Phase 2C 頁面。命名、復原、剪貼簿和批次移除另在實際 Qt 視窗測試。`pip check` 通過，Phase 2C 沿用既有套件。

Phase 3 在 Windows 執行 51 項回歸測試，包含兩份真實 iPhone HEIC 樣本，全部通過且程序正常退出。21 項 Qt 介面及 Windows 整合測試也各自在獨立子程序中通過。右鍵整合以記憶體登錄替身測試安裝、重複安裝、狀態修復、移除與指令參數。捷徑在暫存目錄驗證目標、參數、圖示和工作目錄。單一執行個體測試涵蓋同時啟動、轉送與異常退出後重啟。測試退出前會清空 offscreen 剪貼簿，讓 Qt 在 QApplication 關閉前釋放測試的 MIME 資料。檔案總管選單、實際桌面捷徑及跨應用程式的原生剪貼簿仍待人工驗收。

### Phase 4 效能量測

Windows offscreen 完整回歸共 55 項，包含兩份真實 iPhone HEIC 樣本，全部通過且程序退出碼為 0。另以獨立程序重複執行正式入口與關閉流程五次，及三種剪貼簿測試各三次，全部正常退出。開發環境執行 `pip check` 通過，套件版本沿用既有鎖定值。

在同一台 Windows 主機以 PySide6 6.10.2、Qt offscreen 和同一組生成素材各量測一次。匯入資料夾含 300 張 JPEG，其中 24 張為 4,000 × 3,000。切換預覽測試依序選取三張高解析度圖片四輪，每次等待背景工作完成。轉換、畫質壓縮與 50% 縮圖各以相同 1,600 × 1,200 PNG 執行八次核心處理。

| 項目 | 修改前 | 修改後 |
| --- | ---: | ---: |
| Python 匯入到主視窗首次處理事件 | 617 ms | 719 ms |
| 閒置 1.2 秒的 CPU 時間增量 | 0 ms | 0 ms |
| 閒置工作集／私用記憶體 | 89.1／57.4 MiB | 88.5／56.8 MiB |
| 300 張清單匯入 | 86 ms | 79 ms |
| 匯入至首批可見預覽與縮圖完成 | 630 ms | 650 ms |
| 12 次選取／實際解碼次數 | 1,948 ms／12 | 507 ms／3 |
| 三輪匯入、清除及背景工作完成 | 1,999 ms | 1,486 ms |
| 三輪後工作集／私用記憶體 | 108.4／76.8 MiB | 112.5／80.9 MiB |
| 預覽測試進程峰值工作集 | 168.0 MiB | 180.2 MiB |
| 八次轉換／畫質壓縮／尺寸調整 | 273／408／371 ms | 270／400／367 ms |

單次啟動與批次數值會受 Windows 快取及背景負載波動。主要改善是減少重複預覽解碼，背景編解碼演算法沿用原有實作。預覽快取全視窗共用，最多 24 MiB 像素資料。每頁最多保留 192 個縮圖、排入 32 個縮圖工作。連續切換選取項目時，原圖和結果預覽各最多保留一項等待更新。像素快取上限與編解碼器、視窗目前顯示的影像及 Python／Qt 本身的記憶體分開計算。

另做八輪反覆匯入與清除，清單清空且工作結束後的工作集介於 111.7 至 113.0 MiB，私用記憶體介於 80.2 至 81.5 MiB。此工作量下，記憶體未逐輪增加。

### 維護注意事項

- 格式轉換、壓縮、尺寸調整與中繼資料移除遇到同名輸出時會自動編號。舊版儲存的同名處理偏好會在載入時略過，再儲存設定時移除。批次重新命名在執行前檢查目的檔名衝突，複製和直接重新命名都會保護已存在的其他檔案。
- 從專案根目錄執行上方測試指令，讓 Qt 以相對路徑找到虛擬螢幕設定。剪貼簿回歸使用 offscreen 剪貼簿，退出前清理測試 MIME 資料。判讀結果時同時檢查測試程序的退出碼。
- 預覽、轉換與其他批次工作共用單一工作執行緒。取消或關閉時會等待正在編解碼的工作回到取消檢查點。安全輸出先寫入同目錄的暫存檔，再以不覆蓋的方式發佈。如果程序遭系統強制終止，目標資料夾可能留下 `.image-toolbox-*.partial` 暫存檔。
- 移動專案後，請重建桌面捷徑。若已啟用右鍵整合，請在設定關閉後重新啟用，讓指令引用新位置。

PhotoPrism 的 iPhone X `IMG_3982.heic` 與 iPhone 15 Pro `iphone_15_pro.heic` 已實測轉成 PNG／JPG 並保留 ICC。15 Pro 樣本曾因 Apple HDR 增益圖被略過，本版會輸出其 SDR 主照片。要重跑真實樣本測試，可將兩個本機檔案路徑分別指定給 `IMAGE_TOOLBOX_IPHONE_X` 與 `IMAGE_TOOLBOX_IPHONE_15_PRO`，再執行測試。其他相機與 iOS 版本的所有變體尚未逐一驗證。[PhotoPrism Apple 樣本](https://dl.photoprism.app/samples/Brands/Apple/)

更換 `assets/icons/icon.png` 後，可用 `.\.venv\Scripts\python.exe scripts\generate_icon.py` 重新產生含 16、24、32、48、64、128 及 256 像素的 ICO。
