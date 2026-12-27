"""Check process group handling when macOS reports zombies as EPERM."""

from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/run-when-ready/scripts'))
import ready_process


class GroupTests(unittest.TestCase):
    def test_permission_error_checks_process_states(self):
        output = subprocess.CompletedProcess([], 0, stdout=' 42 Z\n 73 S\n')
        with patch.object(ready_process.os, 'killpg', side_effect=PermissionError), \
             patch.object(ready_process.subprocess, 'run', return_value=output):
            self.assertFalse(ready_process.group_alive(42))
            self.assertTrue(ready_process.group_alive(73))
            self.assertFalse(ready_process.group_alive(99))

    def test_unreadable_process_list_does_not_claim_success(self):
        with patch.object(ready_process.os, 'killpg', side_effect=PermissionError), \
             patch.object(ready_process.subprocess, 'run', side_effect=OSError):
            with self.assertRaises(OSError):
                ready_process.group_alive(42)

    def test_live_and_missing_groups(self):
        with patch.object(ready_process.os, 'killpg'):
            self.assertTrue(ready_process.group_alive(42))
        with patch.object(ready_process.os, 'killpg', side_effect=ProcessLookupError):
            self.assertFalse(ready_process.group_alive(42))
