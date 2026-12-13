"""Half-open trimming, speed, reverse and cumulative delay quantization."""
from fractions import Fraction
from pathlib import Path
from .models import output_resolution
from .runtime import MediaError, Token, database, space_check


class Plan:
    def __init__(self, path, quantization_ms=0):
        self.quantization_ms = quantization_ms
        self.path = str(path)
        self._count = None

    def rows(self):
        last = -1
        while True:
            with database(self.path) as db:
                rows = db.execute("SELECT i,source,n,d,hash FROM plan WHERE i>? ORDER BY i LIMIT 256",(last,)).fetchall()
            if not rows:
                return
            yield from rows
            last = rows[-1][0]

    def count(self):
        if self._count is None:
            with database(self.path) as db:self._count=db.execute("SELECT count(*) FROM plan").fetchone()[0]
        return self._count

    def set_hash(self, i, value):
        with database(self.path) as db:
            db.execute("UPDATE plan SET hash=? WHERE i=?", (value, i))


def loop_total(settings):
    return 0 if settings.loop == "Infinite" else 1 if settings.loop == "Play Once" else settings.loop_count


def make_plan(source, config, directory, token=None):
    token = token or Token()
    s = config.settings
    if config.output_format not in ("GIF","APNG","WebP"):
        raise MediaError("Unsupported output format.")
    if config.simulated_source:
        raise MediaError("Simulated sources cannot be converted.")
    start = Fraction(config.start_ms, 1000)
    end = source.duration if config.end_ms is None or config.end_ms == source.info.duration_ms else Fraction(config.end_ms,1000)
    if not 0 <= start < end <= source.duration:
        raise MediaError("Invalid trim range. Start must precede End within the source duration.")
    speed = Fraction(str(s.playback_speed))
    if speed <= 0:
        raise MediaError("Output playback speed must be positive.")
    dims = output_resolution(s, source.info)
    if not dims or min(dims) < 1:
        raise MediaError("Invalid output resolution.")
    limit = {"GIF":65535,"APNG":2147483647,"WebP":16383}[config.output_format]
    if max(dims) > limit:
        raise MediaError(f"{config.output_format} dimensions exceed the encoder limit ({limit}).")
    plays = loop_total(s)
    loop_limit = {"GIF":65536,"WebP":65535,"APNG":4294967295}[config.output_format]
    if not 0 <= plays <= loop_limit:
        raise MediaError("The requested total play count exceeds this format's loop field.")
    path = Path(directory) / "plan.sqlite"
    with database(path) as db:
        db.execute("CREATE TABLE selected(i INTEGER PRIMARY KEY,source INTEGER,n INTEGER,d INTEGER)")
        i = 0
        previous = None
        def insert(row, finish):
            nonlocal i
            a = (row[1]-source.origin)*source.time_base
            overlap = min(end,finish)-max(start,a)
            if overlap > 0:
                delay = overlap/speed
                db.execute("INSERT INTO selected VALUES(?,?,?,?)", (i,row[0],delay.numerator,delay.denominator))
                i += 1
        for row in source.index.rows():
            token.check()
            if previous is not None:
                insert(previous, (row[1]-source.origin)*source.time_base)
            previous = row
        if previous:
            insert(previous, source.duration)
        if not i:
            raise MediaError("The selected interval has no valid frames.")
        db.execute("CREATE TABLE plan(i INTEGER PRIMARY KEY,source INTEGER,n INTEGER,d INTEGER,hash TEXT)")
        order = "DESC" if s.reverse else "ASC"
        rows = db.execute(f"SELECT source,n,d FROM selected ORDER BY i {order}")
        elapsed = Fraction(0)
        sample = 0
        out_index = 0
        fps = None if s.fps == "Original" else Fraction(str(s.custom_fps if s.fps == "Custom" else s.fps.split()[0]))
        if fps is not None and not 0 < fps <= 1000:
            raise MediaError("Target FPS must be positive and at most 1000.")
        duration = (end-start)/speed
        cumulative = Fraction(0)
        quantized = Fraction(0)
        for source_i,n,d in rows:
            token.check()
            span = Fraction(n,d)
            delays = (span,)
            if fps is None:
                pass
            else:
                # Samples are defined in output time, after speed and reversal.
                def samples():
                    nonlocal sample
                    while Fraction(sample,1)/fps < elapsed+span and Fraction(sample,1)/fps < duration:
                        sample_time = Fraction(sample,1)/fps
                        sample += 1
                        if sample_time >= elapsed:
                            yield min(1/fps,duration-sample_time)
                delays = samples()
            for delay in delays:
                cumulative += delay
                if config.output_format in ("GIF", "WebP"):
                    unit = Fraction(1,100 if config.output_format == "GIF" else 1000)
                    boundary = round(cumulative/unit)*unit
                    actual = boundary-quantized
                    # A clipped final sample can end on the preceding GIF tick.
                    # Its entire interval is already covered to GIF precision.
                    if (config.output_format == "GIF" and actual == 0 and out_index
                            and cumulative == duration and (fps is None or delay < 1 / fps)):
                        continue
                    maximum = 65535*unit if config.output_format == "GIF" else 16777215*unit
                    if not 0 < actual <= maximum:
                        raise MediaError(f"{config.output_format} cannot represent every requested frame delay. Choose another format, FPS or playback speed; no frames were dropped.")
                else:
                    desired = cumulative-quantized
                    actual = desired if desired.denominator <= 65535 else desired.limit_denominator(65535)
                    if actual <= 0 or actual.numerator > 65535:
                        raise MediaError("APNG delay exceeds its 16-bit fraction fields.")
                    boundary = quantized+actual
                db.execute("INSERT INTO plan VALUES(?,?,?,?,NULL)", (out_index,source_i,actual.numerator,actual.denominator))
                quantized = boundary
                out_index += 1
                if out_index % 1000 == 0:
                    token.check()
                    space_check(directory)
                if config.output_format == "APNG" and out_index > 4294967295:
                    raise MediaError("APNG exceeds its 32-bit frame-count limit.")
            elapsed += span
        db.execute("CREATE INDEX plan_source ON plan(source)")
    return Plan(path, float((quantized - duration) * 1000)), dims
