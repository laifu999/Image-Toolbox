import errno

from PIL import Image, UnidentifiedImageError


class ConversionSkipped(Exception):
    """The image would lose information that this conversion cannot preserve."""


class ConversionCancelled(Exception):
    """The job stopped before publishing an output file."""


class ProcessingFailure(Exception):
    """A user-visible requirement could not be met."""


def failure_reason(error, stage):
    if isinstance(error, (Image.DecompressionBombError, MemoryError)):
        return "圖片過大，無法在記憶體限制內處理。"
    if isinstance(error, FileNotFoundError):
        return "找不到來源檔案。" if stage == "read" else "輸出資料夾不存在。"
    if isinstance(error, PermissionError):
        return "無法讀取來源檔案，請確認存取權限。" if stage == "read" else "無法寫入輸出資料夾，請確認權限。"
    if isinstance(error, OSError) and error.errno == errno.ENOSPC:
        return "儲存空間不足，無法寫入完整的輸出檔案。"
    if isinstance(error, UnidentifiedImageError):
        return "無法辨識圖片格式，檔案可能已損毀或使用不支援的編碼。"
    if stage == "read":
        return "無法解碼圖片，檔案可能不完整、已損毀或使用不支援的編碼。"
    return "無法編碼或儲存圖片，請確認輸出格式與資料夾可用。"
