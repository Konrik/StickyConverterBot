import os
import unittest
from unittest.mock import AsyncMock, patch

from aiogram.methods import GetMe, GetUpdates

import main


class DeploymentTests(unittest.IsolatedAsyncioTestCase):
    async def test_requires_successful_poll_and_signals_once(self):
        request = AsyncMock(side_effect=[True, TimeoutError(), [], []])
        with patch.dict(os.environ, NOTIFY_SOCKET="/tmp/sticky-test"), patch(
            "main.socket.socket"
        ) as sock, patch("main.socket.AF_UNIX", 1, create=True):
            await main.notify_ready(request, None, GetMe())
            with self.assertRaises(TimeoutError):
                await main.notify_ready(request, None, GetUpdates())
            sock.assert_not_called()
            self.assertEqual(await main.notify_ready(request, None, GetUpdates()), [])
            await main.notify_ready(request, None, GetUpdates())
            sent = sock.return_value.__enter__.return_value
            sent.connect.assert_called_once_with("/tmp/sticky-test")
            sent.sendall.assert_called_once_with(b"READY=1")

    async def test_admin_build_label(self):
        from bot.panel import Panel
        from unittest.mock import MagicMock

        lib = MagicMock()
        lib.db.totals.return_value = (1, 1, 0, 0, 0, 0)
        lib.db.ai_cost.return_value = 0
        with patch.dict(os.environ, STICKY_REVISION="abcdef012345"):
            self.assertIn("abcdef01", Panel(lib).home()[0])
