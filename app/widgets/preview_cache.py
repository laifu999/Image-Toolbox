from collections import OrderedDict


class PreviewCache:
    """Shared GUI-thread cache of decoded previews, bounded by pixel bytes."""

    def __init__(self, limit=24 * 1024 * 1024):
        self.limit = limit
        self.total = 0
        self.items = OrderedDict()

    @staticmethod
    def key(path):
        try:
            info = path.stat()
        except OSError:
            return None
        return path, info.st_size, info.st_mtime_ns, info.st_ctime_ns

    def get(self, key):
        if key not in self.items:
            return None
        self.items.move_to_end(key)
        return self.items[key]

    def put(self, key, image, size):
        if key is None or image.isNull() or image.sizeInBytes() > self.limit:
            return
        if key in self.items:
            previous, _ = self.items.pop(key)
            self.total -= previous.sizeInBytes()
        self.items[key] = image, size
        self.total += image.sizeInBytes()
        while self.total > self.limit:
            _, (expired, _) = self.items.popitem(last=False)
            self.total -= expired.sizeInBytes()

    def clear(self):
        self.items.clear()
        self.total = 0
