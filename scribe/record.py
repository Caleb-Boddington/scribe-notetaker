"""Record the call audio with ffmpeg from the PulseAudio monitor of the 'meet' sink."""
import subprocess
import time
from pathlib import Path

from .config import Stop, clean_env

SOURCE = "meet.monitor"


class Recorder:
    def __init__(self, path, source=SOURCE):
        self.path, self.source, self.proc = Path(path), source, None
        self.started = None

    def start(self):
        cmd = ["ffmpeg", "-loglevel", "error", "-y", "-f", "pulse", "-i", self.source,
               "-ac", "1", "-ar", "16000", str(self.path)]
        self.started = time.time()
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, env=clean_env())
        for _ in range(200):
            if self.proc.poll() is not None:
                raise Stop("ffmpeg could not open the audio sink, so nothing was recorded.", 5)
            if self.path.exists():
                self.started = time.time()   # the file opens as capture begins: this is second 0 of the audio
                return self.started
            time.sleep(0.1)
        self.stop()
        raise Stop("ffmpeg did not start recording, so nothing was recorded.", 5)

    def stop(self):
        p, self.proc = self.proc, None
        if p is None:
            return
        try:
            p.stdin.write(b"q\n")
            p.stdin.flush()
            p.wait(20)
        except (OSError, subprocess.TimeoutExpired):
            p.terminate()
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
