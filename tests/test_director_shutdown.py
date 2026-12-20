import queue
from unittest.mock import Mock

from bt.director_worker import Detector


def test_terminated_pipe_still_reaps_detector():
    detector = Detector.__new__(Detector)
    detector.closed = False
    detector.results = queue.Queue()
    detector.pending = queue.Queue()
    detector.pending.put((1, 0, "frame"))
    detector.proc = Mock()
    detector.proc.stdin.flush.side_effect = BrokenPipeError()
    detector.proc.stdin.close.side_effect = OSError(22, "Invalid argument")
    detector.run()
    assert detector.results.get_nowait() is None
    detector.proc.stdout.close.assert_called_once()
    detector.proc.wait.assert_called_once()
