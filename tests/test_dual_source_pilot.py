import json
import subprocess
import sys
from pathlib import Path


def test_dual_source_pilot_cli(tmp_path):
    season = tmp_path / "T1.csv"
    season.write_text("Div,Date,FTR,FTHG,FTAG,HS\nT1,01/11/2026,H,2,1,8\n",
                      encoding="utf-8")
    events = tmp_path / "events.json"
    event = {"id": "1", "team": {"name": "A"}, "type": {"name": "Shot"}}
    events.write_text(json.dumps([event]), encoding="utf-8")
    script = Path(__file__).resolve().parents[1] / "scripts" / "FutSM_Cift_Kaynak_Pilot.py"
    command = [sys.executable, str(script), "--sezon", str(season), "--olay", str(events)]
    report = json.loads(subprocess.check_output(command))
    coverage = report["football_data_kapsam"]
    assert coverage["mac"] == 1
    assert coverage["dolu_satir"]["HS"] == 1
    assert coverage["dolu_satir"]["AS"] == 0
    assert report["statsbomb_olay_ozeti"]["takim_olaylari"] == {"A": {"Shot": 1}}

    events.write_text(json.dumps([event, event]), encoding="utf-8")
    rejected = subprocess.run(command, capture_output=True)
    assert rejected.returncode != 0
    assert b"yinelenen olay" in rejected.stderr
