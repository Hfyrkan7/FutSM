# FutSM — Project State

**Son güncelleme:** 2026-11-04
**Durum:** Faz 8c tamamlandı (üretim DB yeni şemada, denetim temiz). Faz 9 başlamadı.

> Bu belge tek canlı durum kaynağıdır. Her bulgu "doğrulandı" veya "doğrulanmadı" olarak işaretlidir. Belge kendi commit hash'ini içermez.

## 1. Proje ve ortam

- Proje kökü: `D:\futSM`, Windows PowerShell, VS Code, Python 3.12.10, `.venv`, pytest 9.2.0.
- Üretim veritabanı: `D:\futSM\database\football_engine.db` (SQLite).
- Çalışma düzeni: Claude mimari, inceleme ve (ChatGPT'nin kod aracı çalışmadığında) kod üretir; ChatGPT kod ve rapor üretir; **commit'leri kullanıcı atar**. Uzun kod konsola yapıştırılmaz, dosya olarak teslim edilir (yapıştırmalarda satır kaybı görüldü).
- Konsol çıktısında Türkçe karakter bozuluyorsa: `$env:PYTHONUTF8 = "1"` ve `[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()`.

## 2. Git geçmişi (doğrulandı: son `git log` çıktısından; en yeni üstte)

| Commit | Açıklama |
|---|---|
| `50cecf5` | `feat: add read-only production data audit` |
| `c46df7e` | `feat: include statistics in rebuild flow and require explicit production hash` |
| `57056f7` | `feat: load historical fixture statistics` |
| `604989c` | `feat: enforce fixture stats uniqueness` |
| `54736fb` | `feat: add fixture-level match statistics` |
| `c70a03c` | `feat: add odds type to snapshots` |
| `a9fd1ea` | `feat: add leak-safe similar fixtures engine` |
| `3e15eae` | `feat: add guarded TR CSV rebuild and promotion script` |
| `1b13058` | `chore: ignore database archive files` |
| `f9ff9d7` | `fix: reject invalid odds and add loader regression tests` |
| `5e6ff1b` | `docs: update project state` |
| `028ac84` | `test: restrict pytest collection to tests directory` |
| `7469a75` | `fix: enforce fixture identity and atomic CSV loading` |
| `cf58298` | `feat: require explicit fixture timezone` |
| `b3c9e52` | `test: isolate database tests from production` |
| `13d43dc` | `docs: add project state report` |
| `81478d9` | `chore: ignore local backup files` |
| `c2e29af` | `fix: reject non-finite 1X2 odds` |
| `6c56625` | `chore: establish FutSM baseline` |

- Dal: `master`. Uzak depoya push yapılmadı.
- Son commit'ten sonraki `git status --short` ve üretim hash'i çıktıları kesilmişti: **doğrulanmadı** (beklenen: boş ve `894DB540…55BD4`).

## 3. Üretim veritabanı ve hash zinciri

Hash zinciri doğrulandı (arşiv `.sha256` dosyaları ve `_faz8a` arşivinin gerçek özeti eşleşti):

| Aşama | SHA-256 (kısa) | Arşiv dosyası |
|---|---|---|
| Faz 5 öncesi üretim | `A53B8234…0187595F0` | `database\archive\football_engine_pre_rebuild_20261101.db` |
| Faz 8a öncesi üretim | `DF836498…41768E3` | `database\archive\football_engine_pre_rebuild_20261103_faz8a.db` |
| Faz 8c öncesi üretim | `46BAED70…0F2F4AA` | `database\archive\football_engine_pre_rebuild_20261103.db` |
| **Güncel üretim** | `894DB540…0A55BD4` | (tam: `894DB5406757099B82C8F3A7DC712A8D500152C93BE8023DBD7C0582B0A55BD4`) |

- `DF83… → 46BA…` değişikliği, 3 Kasım ~00:08'de yapılan ara Faz 8a rebuild/terfisidir (dosya zaman damgalarından ve arşiv özetinden). Üretime karşı migration çalıştırılmadı (`003` yalnızca `scratch_loadtest.db`'ye çalıştırıldı); bu konudaki önceki "ALTER çalıştırıldı" varsayımı yanlıştı.
- Her terfi: ayrı rebuild DB → doğrulama → `--promote --prod-sha256 <güncel hash>` ile arşivleme (silme yok) → `.sha256` dosyası.
- `database/` altında ayrıca eski yedekler (`football_engine_backup_20261028_223740.db`, `…20261029_212034.db`) ve referans `scratch_loadtest.db` bulunur; hepsi Git dışında. `scratch_loadtest.db` migration 002/003 uygulanmış referanstır, üretime dönüştürülmez.

### Şema (doğrulandı: denetim ve `create_all` karşılaştırması)

Tablolar: `fixtures`, `odds_snapshots` (`odds_type` sütunlu), `fixture_stats` (kısmi benzersiz indeksli), `signals`, `features`, `team_stats`, `api_cache`. `PRAGMA foreign_keys=ON`; `odds_snapshots` ve `fixture_stats` yabancı anahtarları `ON DELETE CASCADE`.

### Üretim içeriği (doğrulandı: `audit_production_data.py`, çıkış kodu 0)

| Kalem | Değer |
|---|---:|
| `fixtures` (T1, 2026-2027) | 81 |
| `odds_snapshots` (Bet365 ve Betway, 1X2, her biri 243) | 486 |
| `fixture_stats` (home 567, away 567) | 1.134 |
| `signals`, `features`, `team_stats`, `api_cache` | 0 |
| `integrity_check` / FK sorunu / yetim istatistik | ok / 0 / 0 |

- `odds_type`: 486 kaydın tamamı `unknown` (TR.csv'nin kapanış olmayan sütunlarının açılış/kapanış niteliği doğrulanmadı). `captured_at` gerçek yakalama zamanı değil, maç başlangıcıdır.
- `fixture_stats`: 7 istatistik × 2 taraf × 81 maç; `corners`, `fouls`, `red_cards`, `shots`, `shots_on_target`, `xg`, `yellow_cards`; sağlayıcı `football_data`, periyot `full_time`; 182 gerçek `0.0` değeri, 0 `NULL`.
- Maç saatleri doğru UTC'dedir: CSV'deki `Time` İngiltere saatidir (`Europe/London`); haber kaynaklarıyla birden fazla maçta doğrulandı.

## 4. Kaynak veri: `data\historical_odds\TR.csv`

- Kaynak (kullanıcı beyanı): football-data.co.uk, 2026/27 sezonu, deneme amaçlı indirildi. **Tam indirme adresi, indirme tarihi ve kullanım koşulları belgelenmedi** (`docs/DATA_SOURCES.md` taslağı hazır, doldurulacak).
- 81 maç, 14.08.2026 – 26.10.2026, `Div = T1`, sağlayıcı maç kimliği sütunu yok.
- Yüklenenler: Bet365 ve Betway maç öncesi (C'siz) 1X2 oranları; 14 istatistik alanı.
- Yüklenmeyenler: kapanış oranları (`B365CH…`, `PPCH…`, `AvgCH…`), Pinnacle (`PP…`), ortalama/maksimum, Üst/Alt, Asya handikap, devre arası skoru.
- `data/` içeriği Git dışındadır.

## 5. Kod durumu (doğrulandı: 101 test geçti)

- **Yükleyici** (`src/data_loader.py`): `timezone_name` zorunlu; kimlik `source | ev sahibi | deplasman | CSV maç tarihi`; ±1 gün doğal anahtar çakışma kontrolü; lig/sezon uyuşmazlığında `FixtureIdentityError` (yalnızca `allow_relabel=True` ile izin); tüm CSV tek işlemde (hata = tam geri alma); geçersiz oran (`nan`, `inf`, `<= 1.0`) satırı atlanır ve sayılır; `load_historical_odds` ve `load_historical_stats`.
- **`scripts/load_tr_csv.py`:** ayrı adla rebuild DB kurar, odds ve istatistikleri yükler, `skipped = 0` ve CSV'den bağımsız beklenen sayıları doğrular, scratch referansıyla karşılaştırır; `--promote` için `--prod-sha256` (64 hex) zorunludur, doğrulama `src` içe aktarmasından önce yapılır; otomatik geri alma yoktur.
- **`scripts/audit_production_data.py`:** yalnızca `mode=ro`; çıkış kodları 0 başarı, 1 veri bütünlüğü, 2 şema, 3 kullanım hatası; `fixture_stats` için tekrar, yetim kayıt ve `team_side` kontrolleri; farklı `collected_at` değerleri bilgi satırıdır.
- **`src/pattern_engine.py::find_similar_fixtures`** (`similar-fixtures-2.0`): 4 boyutlu vektör (yüzde puan), `NearestNeighbors`, `as_of` sızıntı koruması (`kickoff + 3 saat < as_of`), test verisi ve kopya maç filtresi, denetim izi alanları, DB'ye yazmaz. Üretimde `--fixture-id 81` ile doğrulandı (havuz 78, hash değişmedi).
- **Testler:** `tests/conftest.py` geçici DB'ye yönlendirir ve üretime bağlanmayı durdurur; `pytest.ini` yalnızca `tests/` toplar; `test_backup_20261029/` çalıştırılmaz.

## 6. Açık kararlar ve bilinen sınırlamalar

| Konu | Durum |
|---|---|
| Aynı CSV içindeki yinelenen istatistik satırı: "son satır esas" ve boş hücrenin bilinen değeri ezmesi | Karar bekliyor (Faz 9 öncesi). Öneri: çelişkili yineleme hata, boş hücre bilinen değeri ezmez |
| `odds_type`'ın `opening`/`closing` yapılması ve kapanış oranlarının yüklenmesi | Kaynağın `notes.txt` doğrulaması bekliyor |
| `TR.csv` kaynağı ve kullanım koşulları (otomatik indirme, yayın, ticari kullanım) | Kullanıcı dolduracak (`docs/DATA_SOURCES.md`) |
| Benzer maç çıktılarının yorumlanması | 81 maç yetersiz; çıktılar şimdilik tesisat doğrulaması |
| `None`/metin girdileri için açık hata davranışı | Karar bekliyor |
| Git geçmişinin gizli bilgi taraması | Yapılmadı; uzak depoya push öncesi şart |
| Takım adı eşleme tablosu (çok kaynaklı veri) | Faz 9'da gerekecek |
| `scripts/audit_production_data.py` 459. satırda boşluk (kozmetik) | Düşük öncelik |

## 7. Yol haritası

1. **Faz 9:** çok sezonlu T1 sonuç + oran verisi, kapsam/kalite raporu, kaynak ve koşulların belgelenmesi.
2. **Faz 10:** `evaluation.py` (Brier, log loss, kalibrasyon), piyasa baseline, walk-forward backtest iskeleti.
3. **Faz 11:** istatistiklerin piyasaya ek bilgi kattığını ölçen kapı; sonra skor modeli (Poisson/Dixon-Coles) ve append-only sinyal katmanı.
4. **Faz 12:** otomasyon, Telegram/Discord bildirimi, LLM taktik yorumu, Streamlit.

Değişmez ilkeler: tahmin anında mevcut veri (sızıntı yok), kronolojik bölme, piyasaya karşı ölçüm, şüpheli derecede iyi sonuç = önce sızıntı araştırması, üretim DB'sine yazma yalnızca bu belgedeki onaylı rebuild/terfi akışıyla, rastgelelikte sabit seed.

## 8. Sıradaki adımlar

1. Son commit sonrası `git status --short` ve üretim hash'ini doğrula.
2. `docs/DATA_SOURCES.md` taslağını doldur (adres, tarih, koşullar, dosya özeti).
3. Bu belgeyi ve `DATA_SOURCES.md`'yi `docs:` commit'iyle kaydet.
4. Faz 9 planını çıkar.
