# Image Toolbox 的獨立 PDF 引擎

Windows x64 使用 Python 3.11.9。新安裝放在 `%LOCALAPPDATA%\Image Toolbox\MinerU\4.4.6`。若專案已有可寫入的 `.mineru/4.4.6`，沿用原位置。實際路徑見「管理引擎」。僅將 [Windows 依賴鎖定檔](mineru-win-py311.lock) 用於此獨立環境。主程式只以 QProcess 啟動獨立 Python。

[​MinerU 4.4.6](https://pypi.org/project/mineru/4.4.6/) 使用同步本機 Python API，支援 Flash、Basic、Standard（預設）及 Advanced，採用 ONNX 和 llama.cpp。工作進程透過 `app/workers/pdf_local.yaml` 限定模型來源為本機。沿用 ParseResult.save 的資源外置與驗證步驟，支援 Markdown、含 Markdown 的 ZIP 和 Middle JSON。PDFium 用於逐頁預覽及檢查頁碼。每份工作使用設定範本的暫存副本，透過 MINERU_MODEL_ONNX_DEVICE 選擇 auto、gpu 或 cpu。

| 模型 | Hugging Face 固定版本 |
| --- | --- |
| ONNX | [opendatalab/MinerU-4_models_onnx](https://huggingface.co/opendatalab/MinerU-4_models_onnx/tree/e4fc880d61ed921c967ce796f2f9ec0956f65dce) |
| GGUF 與視覺投影，Q8_0 | [jinzhenj/MinerU2.5-Pro-2605-1.2B-GGUF](https://huggingface.co/jinzhenj/MinerU2.5-Pro-2605-1.2B-GGUF/tree/9185688a0495e1577d521a757c7c0b62dd38ca48) |

各倉庫以短名稱作為子資料夾名稱。`revision.txt` 記錄完整版本雜湊，`.mineru_complete` 以該版 MinerU 的模型清單格式記錄必要檔案及大小。缺少資源時不自動下載、不切換遠端解析。

## 管理與版本範圍

管理視窗的更新／修復使用目前核准的固定版本，不會追蹤上游最新版。在 Windows x64 上由 Python 3.11 建立獨立環境，按鎖定檔從 PyPI 安裝並核對 SHA-256。模型直接從上表兩個固定版本下載，依 app/core/pdf_models.json 檢查檔案長度和 SHA-256。兩組模型分別為 858,205,259 和 1,240,476,096 位元組。

既有開發環境使用 venv 和 models。管理視窗新建的目錄帶有獨立識別碼，由 active-venv 和 active-models 分別記錄啟用位置。已安裝狀態檢查套件版本、必要檔案、模型清單和大小，不會每次啟動重新計算整組雜湊。離線解析不需額外帳號、雲端服務或 API Key。

## 授權與第三方公告

- MinerU 4.4.6 的原文來自 PyPI 發行套件 mineru-4.4.6.dist-info/licenses/LICENSE.md，副本見 MinerU-4.4.6-LICENSE.md。此版為 Apache 2.0 加 MinerU 附加條款。商業使用請留意關聯企業合併計算的使用者數與營收門檻，對外提供線上服務時須依原文標示。Apache 原文 https://www.apache.org/licenses/LICENSE-2.0
- 獨立環境的套件版本與授權見 mineru-dependencies.md。保留套件內原有的 LICENSE、NOTICE、COPYING、作者資訊及相依元件公告，包括 PDFium、ONNX Runtime、DirectML、llama.cpp 等原生元件。此索引不授予再散布權。
- ONNX 固定版說明要求沿用各原始模型的授權與署名，並非整包共用一份授權。模型來源和轉換資訊見 https://huggingface.co/opendatalab/MinerU-4_models_onnx/blob/e4fc880d61ed921c967ce796f2f9ec0956f65dce/manifest.json
- PaddlePaddle 上游對應模型卡標示 Apache-2.0。版面、公式、OCR、印章偵測及表格模型的參考來源如下。

  https://huggingface.co/PaddlePaddle/PP-DocLayoutV2
  https://huggingface.co/PaddlePaddle/PP-FormulaNet_plus-M
  https://huggingface.co/PaddlePaddle/PP-OCRv6_tiny_det
  https://huggingface.co/PaddlePaddle/PP-OCRv6_small_rec
  https://huggingface.co/PaddlePaddle/PP-OCRv4_mobile_seal_det
  https://huggingface.co/PaddlePaddle/PP-OCRv4_server_seal_det
  https://huggingface.co/PaddlePaddle/SLANet_plus
  https://huggingface.co/PaddlePaddle/PP-LCNet_x1_0_table_cls

- OpenDataLab 的原始視覺語言模型卡標示 Apache-2.0，見 https://huggingface.co/opendatalab/MinerU2.5-Pro-2605-1.2B 。實際採用 MinerU 4.4.6 登錄的 jinzhenj GGUF 量化版及投影檔。
- 再散布待確認項目包括 ONNX 組內 Table/unet.onnx 的完整授權鏈、各轉換權重與上游版本的對應，以及 GGUF 固定版本未附的授權與公告。未確認前不將這些資源併入發布包。這裡僅記錄本機安裝來源及所見聲明。
