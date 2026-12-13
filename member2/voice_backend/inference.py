"""Single-owner, lazy inference process. Only the queue worker uses the pipe."""

import logging
import multiprocessing
import os
from time import monotonic


log = logging.getLogger(__name__)


def _serve(conn, factory, profiles, model_dir):
    with conn:
        try:
            synth = factory(profiles, model_dir)
            while True:
                request = conn.recv()
                if request is None:
                    return
                segment, output_dir, speed = request
                result = synth.synthesize_segment(segment, output_dir, speed=speed)
                conn.send((True, result))
        except EOFError:
            return
        except Exception as exc:
            log.exception("Inference failed")
            conn.send((False, f"{type(exc).__name__}: {exc}"))


class InferenceProcess:
    def __init__(self, profiles, model_dir, factory):
        self.profiles = profiles
        self.model_dir = model_dir
        self.factory = factory
        self.idle_seconds = int(os.getenv("VOICE_BACKEND_IDLE_SECONDS", "300"))
        if self.idle_seconds <= 0:
            raise ValueError("VOICE_BACKEND_IDLE_SECONDS must be positive")
        self.process = self.conn = None
        self.finished = None
        self.pid = None

    def _start(self):
        ctx = multiprocessing.get_context("spawn")
        parent, child = ctx.Pipe()
        process = ctx.Process(target=_serve, name="CosyVoice",
                              args=(child, self.factory, self.profiles, self.model_dir))
        try:
            process.start()
        except BaseException:
            parent.close()
            raise
        finally:
            child.close()
        self.process, self.conn, self.pid = process, parent, process.pid
        log.info("Started inference process %s", self.pid)

    def reap(self):
        if self.process is not None and (
            not self.process.is_alive() or
            (self.finished is not None and monotonic() - self.finished >= self.idle_seconds)
        ):
            self.close()

    def close(self):
        if self.process is None:
            return
        try:
            self.conn.send(None)
        except (EOFError, OSError):
            pass
        self.conn.close()
        self.process.join(5)
        if self.process.is_alive():
            self.process.terminate()
            self.process.join()
        log.info("Stopped inference process %s", self.pid)
        self.process.close()
        self.process = self.conn = self.pid = self.finished = None

    def synthesize_segment(self, segment, output_dir, *, speed):
        self.reap()
        if self.process is None:
            self._start()
        self.finished = None
        try:
            self.conn.send((segment, output_dir, speed))
            ok, result = self.conn.recv()
        except (EOFError, OSError) as exc:
            pid = self.pid
            self.close()
            raise RuntimeError(f"Inference process {pid} exited unexpectedly. Resume the job.") from exc
        if not ok:
            self.close()
            raise RuntimeError(result)
        self.finished = monotonic()
        return result
