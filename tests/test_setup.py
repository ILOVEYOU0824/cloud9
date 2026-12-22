import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

import fearless.extract
from riot import setup


class SetupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = pathlib.Path(tmp.name)
        (data / "meta").mkdir()
        (data / "meta" / "games.csv").write_text("game_id\n", encoding="utf-8")
        patch = mock.patch.object(fearless.extract, "DATA_DIR", data)
        patch.start()
        self.addCleanup(patch.stop)

    def test_setting_comes_from_the_environment_then_the_env_file(self):
        import fearless
        with tempfile.TemporaryDirectory() as d:
            env = pathlib.Path(d) / ".env"
            env.write_text("OTHER=1\nFDP_X=C:/a=b\n", encoding="utf-8")
            with mock.patch.object(fearless, "ENV", env), mock.patch.dict("os.environ", {}):
                self.assertEqual(fearless.setting("FDP_X"), "C:/a=b")
                self.assertIsNone(fearless.setting("FDP_Y"))
                fearless.os.environ["FDP_X"] = "env"
                self.assertEqual(fearless.setting("FDP_X"), "env")

    def test_runs_every_step_in_order(self):
        calls = []
        setup.build(lambda cmd: calls.append(cmd[2:]) or subprocess.CompletedProcess(cmd, 0))
        self.assertEqual(calls, [cmd for _, cmd in setup.STEPS])

    def test_stops_at_the_failing_step_and_names_it(self):
        calls = []
        def run(cmd):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 1 if cmd[2] == "fearless.macro" else 0)
        with self.assertRaises(SystemExit) as err:
            setup.build(run)
        self.assertEqual(len(calls), 2)
        self.assertIn("Step 2/6 (GRID game events) failed", str(err.exception))

    def test_missing_data_says_where_it_looked(self):
        with mock.patch.object(fearless.extract, "DATA_DIR", pathlib.Path("no-such-dir")):
            with self.assertRaises(SystemExit) as err:
                setup.build(lambda cmd: self.fail("must not run steps"))
        self.assertIn("GRID data not found in no-such-dir", str(err.exception))
