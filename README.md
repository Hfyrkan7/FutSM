# futSM — Futbol Sinyal ve Örüntü Analiz Motoru

Python 3.12 ile hazırlanmış başlangıç iskeleti.

## Klasörler
- `data/historical_odds/`: geçmiş oran dosyaları
- `data/raw_fixtures/`: ham fikstür dosyaları
- `database/`: SQLite veritabanı
- `src/`: Python modülleri

## Kurulum (Windows PowerShell)
```powershell
py -3.12 --version
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

İlk çalıştırmada `database/football_engine.db` oluşturulur ve şu tablolar hazırlanır:
`fixtures`, `team_stats`, `odds_snapshots`, `features`, `signals`, `api_cache`.

`data_loader.py`, `pattern_engine.py`, `signal_filter.py` ve `notifier.py` şimdilik yalnızca iskelet dosyalardır; gerçek iş mantığı sonraki aşamalarda eklenecektir.

`.env` yerel ayarlar içindir ve Git'e gönderilmemelidir. Gerçek API anahtarlarını güvenli biçimde yalnızca yerel `.env` dosyasında tutun.
