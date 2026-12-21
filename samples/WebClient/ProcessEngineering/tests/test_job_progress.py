import json
import shutil
import subprocess
from pathlib import Path

import pytest

PUBLIC = Path(__file__).resolve().parents[1] / "public"


def test_job_events_drive_the_progress_bar():
    app = (PUBLIC / "app.js").read_text(encoding="utf-8")
    assert 'event.status === "job_started"' in app
    assert 'event.status === "job_finished"' in app
    # Every way a turn can end must stop the timer and remove the bar.
    for method in ("finalize(text) {", "showError(message) {", "showStopped(text) {"):
        assert "jobProgress.remove();" in app.split(method, 1)[1][:200], method
    assert ".job-progress-track" in (PUBLIC / "style.css").read_text(encoding="utf-8")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_progress_state_counts_down_then_admits_an_overrun():
    app = (PUBLIC / "app.js").read_text(encoding="utf-8")
    source = "function formatDuration" + app.split("function formatDuration", 1)[1].split("// The long-job notice", 1)[0]
    script = source + """
      console.log(JSON.stringify([
        jobProgressState(60, 240, false), jobProgressState(60, 240, true), jobProgressState(300, 240, false),
        jobProgressState(25, null, false), jobProgressState(235, 240, false)]));"""
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out[0] == {"fraction": 0.25, "detail": "1:00 elapsed · about 3 minutes left"}
    assert out[1]["detail"].endswith("(rough guess)")
    assert out[2]["fraction"] is None and "longer than usual" in out[2]["detail"]
    assert out[3] == {"fraction": None, "detail": "0:25 elapsed"}
    assert out[4]["detail"].endswith("almost done")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_when_one_of_two_jobs_ends_the_other_is_shown():
    app = (PUBLIC / "app.js").read_text(encoding="utf-8")
    source = "function formatDuration" + app.split("function formatDuration", 1)[1].split("// A message row that starts", 1)[0]
    script = """
      const made = [];
      const document = { createElement: () => {
        const e = { style: {}, classList: { toggle() {} }, setAttribute() {}, removeAttribute() {}, appendChild() {}, append() {}, remove() {} };
        made.push(e); return e; } };
      const isNearChatBottom = () => false, finishScrollUpdate = () => {};
      """ + source + """
      const bar = createJobProgress({ isConnected: true });
      const seen = [];
      const step = (action) => { action(); seen.push(made[1].textContent); };
      step(() => bar.start({ job: "a", text: "A" }));
      step(() => bar.start({ job: "b", text: "B" }));
      step(() => bar.finish("b"));
      step(() => bar.finish("a"));
      bar.remove();
      console.log(JSON.stringify(seen));"""
    result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == ["A", "B", "A", "Finishing up and writing the reply."]
