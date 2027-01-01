# -*- coding: utf-8 -*-
"""用临时文件检查：读取或备份失败时，不把示例机器人写回用户配置。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.config import BotConfig


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "bots_config.json"
        self.original = b'{"bots":[{"name":"my bot"}]}'
        self.path.write_bytes(self.original)

    def test_read_failure(self):
        with patch.object(Path, "read_text", side_effect=PermissionError("busy")):
            config = BotConfig.load(self.path)
        # 临时占用解除后，用户只改一个普通设置也会触发整份配置保存。
        config.log_max_lines = 500
        self.assertFalse(config.save()[0])
        self.assertFalse(config.copy().save()[0])
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertTrue(BotConfig.load(self.path).save()[0])

    def test_backup_failure(self):
        self.path.write_bytes(self.original[:-1])
        with patch.object(Path, "replace", side_effect=PermissionError("busy")):
            config = BotConfig.load(self.path)
        self.assertEqual(self.path.read_bytes(), self.original[:-1])
        self.assertFalse(config.save()[0])
        self.assertEqual(self.path.read_bytes(), self.original[:-1])

    def test_two_backups(self):
        with patch("app.config._timestamp", return_value="same-second"):
            for data in (b'{"bots":', b'{"version":'):
                self.path.write_bytes(data)
                BotConfig.load(self.path)
        backups = self.path.parent.glob("*.broken-*")
        self.assertEqual({p.read_bytes() for p in backups}, {b'{"bots":', b'{"version":'})
        self.assertFalse(BotConfig.load(self.path).load_warnings)

    def test_unreadable_content(self):
        for data in (b"\xff", b"  ", b"[]", b'{"bots":{"my bot":1}}'):
            with self.subTest(data=data):
                self.path.write_bytes(data)
                config = BotConfig.load(self.path)
                self.assertFalse(config.save()[0])
                self.assertEqual(self.path.read_bytes(), data)

    def test_missing_file(self):
        self.path.unlink()
        BotConfig.load(self.path, create_if_missing=False)
        self.assertFalse(self.path.exists())
        BotConfig.load(self.path)
        self.assertTrue(self.path.is_file())


if __name__ == "__main__":
    unittest.main()
