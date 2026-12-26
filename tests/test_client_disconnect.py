import io
import unittest

import kakeibo.web as web


class ClosedSocket:
    """リクエストは読めるが、応答の送信時には切断されている接続。"""

    def __init__(self, error):
        self.error = error

    def makefile(self, *args, **kwargs):
        return io.BytesIO(b"GET /missing HTTP/1.1\r\nHost: test\r\n\r\n")

    def sendall(self, data):
        raise self.error()


class ClientDisconnectTest(unittest.TestCase):
    def test_disconnect_while_sending_is_ignored(self):
        for error in (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            with self.subTest(error=error.__name__):
                web.H(ClosedSocket(error), ("127.0.0.1", 0), None)


if __name__ == "__main__":
    unittest.main()
