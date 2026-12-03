import json
import runpy
import zipfile
from pathlib import Path

import pytest


pilot = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts' / 'FutSM_Cift_Kaynak_Pilot.py'))


def test_csv_and_both_zip_formats_agree(tmp_path):
    raw = ('Div,Date,FTR,HS,AS\nT1,01/11/2026,H,0, \n'
           'E0,02/11/2026,D,1,1\nT1,03/11/2026,,2,2\n').encode('utf-8-sig')
    csv_path = tmp_path / 'T1.csv'
    csv_path.write_bytes(raw)
    single = tmp_path / '2627.zip'
    with zipfile.ZipFile(single, 'w') as z:
        z.writestr('T1.csv', raw)
    bundle = tmp_path / 'bundle.zip'
    with zipfile.ZipFile(bundle, 'w') as z:
        z.write(single, '2627.zip')
    expected = pilot['season'](csv_path)
    assert expected == pilot['season'](single) == pilot['season'](bundle)
    assert expected['mac'] == 1
    assert expected['dolu_satir']['HS'] == 1
    assert expected['dolu_satir']['AS'] == 0
    assert expected['son_tarih'] == '2026-11-01'


@pytest.mark.parametrize('id_,team,kind', [(' ', 'A', 'Pass'), ('1', ' ', 'Pass'), ('2', 'A', '')])
def test_blank_event_field_rejected(tmp_path, id_, team, kind):
    p = tmp_path / 'events.json'
    p.write_text(json.dumps([{'id': id_, 'team': {'name': team}, 'type': {'name': kind}}]))
    with pytest.raises(ValueError):
        pilot['events'](p)
