# -*- coding: utf-8 -*-
"""重启后旧的停止命令不能误杀新进程；用真实子进程，手动推进延时回调。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QCoreApplication, QProcess, QTimer
from app.config import Program
from app.process_manager import ProcessManager


class StopRestartTest(unittest.TestCase):
    def setUp(self):
        self.app = QCoreApplication.instance() or QCoreApplication([])
        self.manager = ProcessManager()
        self.addCleanup(self.manager.cleanup)
        self.key = "test:main"
        self.program = Program(
            command=f'"{sys.executable}" -c "import time; time.sleep(60)"',
            stop_command=f'"{sys.executable}" -c "pass"',
        )
        self.manager.start(self.key, self.program, ROOT)
        self.old = self.manager.get(self.key).process
        self.assertTrue(self.old.waitForStarted(5000))
        self.addCleanup(self.close_probes)
        self.callbacks = {}
        # 精确进入重启空档，避免靠 sleep 猜机器速度。
        timer = patch.object(QTimer, "singleShot", self.callbacks.__setitem__)
        timer.start()
        self.addCleanup(timer.stop)

    def close_probes(self):
        for process in self.manager.findChildren(QProcess):
            if process.state() != QProcess.ProcessState.NotRunning:
                process.kill()
                process.waitForFinished(3000)

    def wait_for_stop_command(self):
        runner, = [p for p in self.manager.findChildren(QProcess) if p != self.old]
        if runner.state() != QProcess.ProcessState.NotRunning:
            self.assertTrue(runner.waitForFinished(5000))

    def restart_gap(self):
        self.assertTrue(self.manager.restart(self.key))
        self.wait_for_stop_command()
        self.old.kill()
        self.assertTrue(self.old.waitForFinished(5000))
        self.assertEqual(set(self.callbacks), {300, 2000, 20000})

    def test_old_stop_after_restart(self):
        self.restart_gap()
        self.callbacks[300]()
        new = self.manager.get(self.key).process
        self.assertIsNot(new, self.old)
        self.assertTrue(new.waitForStarted(5000))
        # 不在真机向已退出的 PID 发送 taskkill。
        with patch.object(self.manager, "_taskkill_async") as taskkill, \
             patch.object(new, "terminate") as terminate:
            self.callbacks[2000]()
            self.callbacks[20000]()
            taskkill.assert_not_called()
            terminate.assert_not_called()
            self.assertNotIn(self.key, self.manager._kill_timers)

    def test_late_restart_after_manual_start(self):
        self.restart_gap()
        self.manager.start(self.key, self.program, ROOT)
        self.callbacks[300]()
        self.assertEqual(self.manager.running_keys(), [self.key])

    def test_stop_command_timeout(self):
        # 停止脚本没能关掉主程序时，兜底不能跟着失效，也不能重复派发。
        self.assertTrue(self.manager.stop(self.key))
        self.wait_for_stop_command()
        with patch.object(self.manager, "_taskkill_async"), patch.object(self.old, "terminate"):
            self.callbacks[20000]()
            self.assertIn(self.key, self.manager._kill_timers)
            timer = self.manager._kill_timers[self.key]
            self.callbacks[2000]()
            self.assertIs(self.manager._kill_timers[self.key], timer)
            self.assertTrue(timer.isActive())

    def test_stop_in_gap(self):
        self.restart_gap()
        self.assertIn(self.key, self.manager.running_keys())
        self.assertTrue(self.manager.stop(self.key))
        self.callbacks[300]()
        self.assertFalse(self.manager.is_running(self.key))

    def test_stop_all_in_gap(self):
        self.restart_gap()
        self.manager.stop_all()
        self.callbacks[300]()
        self.assertFalse(self.manager.is_running(self.key))

    def test_force_skips_stop_command(self):
        with patch.object(self.manager, "_run_stop_command") as run, \
             patch.object(self.manager, "_taskkill_async"):
            self.manager.kill(self.key)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
