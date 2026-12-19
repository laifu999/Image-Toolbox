# Image Toolbox 第三方元件與發布範圍

這份索引說明原始碼所使用的外部元件。各元件的著作權與授權條款由原權利人保留。README 中的下載及安裝指令不授予額外的再散布權。

## 圖片工具與桌面介面

| 元件 | 授權與注意事項 |
| --- | --- |
| [Python](https://docs.python.org/3/license.html) | Python 3.11 採 PSF 授權及所附第三方條款。若附執行環境，保留對應版本的授權文件。 |
| [PySide6 Essentials、Shiboken6](https://doc.qt.io/qtforpython-6/licenses.html) | 6.10.2 套件標示 LGPL-3.0-only、GPL-2.0-only 或 GPL-3.0-only。逐一核對所附 Qt 模組及外掛。採 LGPL 時須附公告及授權文字、依條款提供對應函式庫原始碼與替換或重新連結的能力。詳見 [Qt 說明](https://www.qt.io/licensing/open-source-lgpl-obligations)。 |
| [Pillow](https://github.com/python-pillow/Pillow/blob/main/LICENSE) | 13.0.0，MIT-CMU。保留著作權、授權及所附編解碼器公告。 |
| [pillow-heif](https://github.com/bigcat88/pillow_heif/blob/master/LICENSES_bundled.txt) | 1.9.0 的 Python 原始碼採 BSD-3-Clause。本次檢查的 Windows wheel 在 LICENSES_bundled.txt 標示 GPLv2，含 x265（GPLv2）、libheif 和 libde265（LGPLv3）。不能僅按 BSD 條款散布整個 wheel。須另查目標平台實際檔案、組合授權相容性與 HEVC 專利適用情形。 |

## 動圖與 PDF 擴充功能

- [PyAV](https://github.com/PyAV-Org/PyAV) 18.1.1 採 BSD-3-Clause。檢查的 Windows wheel 內 avcodec 回報 LGPLv3 或後續版本。其餘共享函式庫及不同平台須各自核對。[NumPy](https://numpy.org/doc/stable/license.html) 2.4.6 包含 BSD、MIT 等多項授權，詳見 wheel 內的 licenses 目錄。
- [FFmpeg 與 FFprobe](https://ffmpeg.org/legal.html) 的授權依建置選項而定。Windows 使用的 Gyan 8.1.2 essentials 工具組附 GPLv3，來源及校驗方式見[動圖說明](docs/animation-core.md)。若再散布，須核對完整組態、第三方函式庫、授權副本與對應原始碼供應方式。
- [MinerU 4.4.6 授權原文](docs/MinerU-4.4.6-LICENSE.md) 採 [Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0) 加附加條款。本人與關聯企業合計月活躍使用者超過一億或每月總營收超過兩千萬美元，繼續商用前須取得商業授權。提供相關線上服務須顯著註明使用 MinerU。
- [PDF 引擎依賴索引](docs/mineru-dependencies.md) 涵蓋 PDFium、ONNX Runtime、DirectML、llama.cpp 等元件。套件授權欄位未必涵蓋所有內嵌原生程式庫。請保留各套件及依賴的 LICENSE、NOTICE、COPYING 與署名。
- [模型來源與固定版本](docs/mineru-engine.md) 記錄 ONNX、GGUF 與投影檔。Table/unet.onnx、部分轉換權重及 GGUF 量化版本的再散布權仍待確認。使用者下載前須自行確認適用條款。專案不附模型權重。

## 發布前檢查

目前以原始碼及安裝指令為發布範圍。請勿將本機 Python 環境、模型、引擎、FFmpeg 或其他預先編譯的依賴直接加入發布附件。macOS 打包腳本供本機驗證，未完成對外散布審查。

若需提供整合安裝包，請按作業系統、架構和實際建置產物建立完整元件清單，核對各版本原文、相容性、署名、原始碼及安裝資訊義務。另須確認程式圖示與素材的權利來源。本索引不能替代應隨二進位檔交付的授權文件。
