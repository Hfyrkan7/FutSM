# FutSM — Project State

**Son güncelleme:** 2026-11-01
**Durum:** Modül 2 (veri temeli). Faz 4 tamamlandı ve commit edildi. Faz 5 (temiz DB yeniden yükleme) tasarım aşamasında.

> Bu belge tek canlı durum kaynağıdır. Her bulgu "doğrulandı" veya "doğrulanmadı" olarak işaretlenmiştir. Belge kendi commit hash'ini içermez.

## 1. Proje ve ortam

- Proje kökü: `D:\futSM`
- Python 3.12.10, `.venv`; pytest 9.2.0 (son test çıktısından)
- Üretim veritabanı: `D:\futSM\database\football_engine.db` (SQLite, eski kimlik şeması)
- Bağımlılık aralıkları `requirements.txt` içindedir; kesin sürümler için `pip freeze` alınmalı (doğrulanmadı).
- Yerel Git dalı: `master`. Uzak depoya push yapılmadı.
- GPT kod üretir, Claude mimari ve inceleme yapar; commit'leri kullanıcı atar.

## 2. Git geçmişi (doğrulandı)

| Commit | Açıklama |
|---|---|
| `6c56625` | `chore: establish FutSM baseline` |
| `c2e29af` | `fix: reject non-finite 1X2 odds` |
| `81478d9` | `chore: ignore local backup files` |
| `13d43dc` | `docs: add project state report` |
| `b3c9e52` | `test: isolate database tests from production` |
| `cf58298` | `feat: require explicit fixture timezone` |
| `7469a75` | `fix: enforce fixture identity and atomic CSV loading` |
| `028ac84` | `test: restrict pytest collection to tests directory` |

Son doğrulanan `git status --short` çıktısı boştu.

## 3. Güvenlik ve yedekler

- Yedek dizini: `D:\futSM_backup_20261030_002538`. Üretim DB'sinin SHA-256 değeri: `A53B8234C05CDAF0EEEA9B49CCB9FE7C02F29F39A3D803C31DE50AF0187595F0` (yedekle eşleşti; Faz 4 testlerinden sonra yeniden doğrulandı, değişmedi).
- `.env`, `.venv`, `database/*.db`, `data/` içeriği, `*.bak_*` ve `test_backup_*/` Git dışında tutuluyor.
- `.env` içeriği `.env.example` ile aynı (yer tutucu). Git geçmişinin tamamı gizli bilgi açısından **taranmadı**; uzak depoya push öncesi taranmalı.
- `database/archive/` henüz `.gitignore` içinde **değil** (`database/*.db` yalnızca doğrudan alt dosyaları kapsar). Faz 5'te eklenecek.
- `D:\futSM\test_backup_20261029\` (kökte): eski, doğrulanmamış testler. `test_integration.py` içe aktarılınca üretim DB'sine bağlanır. **Çalıştırılmaz.** `pytest.ini` bu klasörü toplamayı engeller.
- `database\scratch_loadtest.db`: boş bir DB'ye düzeltilmiş ayarlarla (Europe/London, sezon 2026-2027) yüklenmiş deneme DB'si; eski kimlik şemasıyla üretildi. Karşılaştırma referansıdır, üretime dönüştürülmez.

## 4. Üretim veritabanı envanteri (doğrulandı, salt-okunur sorgularla)

| Tablo | Kayıt |
|---|---:|
| fixtures | 164 |
| odds_snapshots | 492 |
| signals, features, team_stats, api_cache | 0 |

### Maçlar: 164 kayıt, 81 benzersiz gerçek maç

| Lig etiketi | source | Maç | Yükleme zamanı |
|---|---|---:|---|
| `T1` | `football_data` | 81 | 2026-10-28 20:59:30 |
| `Turkey` | `football_data` | 81 | 2026-10-28 20:57:36 |
| `Test League` | `football_data_test` | 2 | 2026-10-28 20:33:08 |

- T1 ve Turkey **aynı 81 maçın iki kopyasıdır**: 81/81 çiftte tarih, ev sahibi, deplasman ve skor aynı; aynı 18 takım.
- Gerçek maç aralığı: 2026-08-14 – 2026-10-26, tek lig, 9 hafta. `2025-08-01` başlangıcı Test League kayıtlarından gelir.
- Test League: `Test Istanbul`, `Test Ankara` gibi sahte takımlar; test CSV'sinden gerçek DB'ye yüklenmiş.
- **Sezon etiketi hatalı:** tüm kayıtlar `2025-2026`, oysa gerçek maçlar Ağustos–Ekim 2026'dadır (`2026-2027` olmalı).
- **Mükerrerlik nedeni:** eski `_make_external_id` kimliği `source | lig | sezon | kickoff_utc | takımlar` ile üretiyordu; lig etiketi veya saat farklı olunca aynı maç farklı kimlik aldı. Tek UNIQUE kısıtı `(source, external_id)`.
- `odds_snapshots.fixture_id` yabancı anahtarı `ON DELETE CASCADE`; `PRAGMA foreign_keys=ON` açık. Bir fixture silinirse oranları da silinir.

### Saat dilimi (doğrulandı)

- T1 kopyalarının `kickoff_utc` değeri Turkey'den 81/81 kayıtta tam **+3 saat** fazla.
- İki saat de yanlıştır: T1'de CSV saati UTC sanılmış (eski varsayılan `UTC`), Turkey'de İstanbul saati sanılmış.
- CSV'deki `Time` sütunu **İngiltere saatidir** (`Europe/London`). Haber kaynaklarıyla doğrulandı: Galatasaray–Çorum 21:30 TSİ (CSV 19:30 → 18:30 UTC); 15 Ağustos'ta Kasımpaşa–Trabzonspor ve Konyaspor–Rizespor 19:00 TSİ (CSV 17:00 → 16:00 UTC), Gençlerbirliği–Fenerbahçe ve Gaziantep–Alanyaspor 21:30 TSİ (CSV 19:30 → 18:30 UTC).
- 25 Ekim 2026'da İngiltere kış saatine geçer; `zoneinfo` bunu otomatik yönetir.

### Oranlar

- Oranlar yalnızca **T1 kopyalarına** bağlı: Bet365 81 maç (243 kayıt), Betway 81 maç (243 kayıt), Test League için Bet365 2 maç (6 kayıt). Turkey kopyalarında oran yok.
- Her (maç, şirket, seçim) için tek kayıt vardır; oran hareketi analizi mümkün değil.
- `captured_at` gerçek yakalama zamanı değil, maç başlangıcıdır (yükleyicinin tasarımı).
- Oran türü (açılış, kapanış, başka) **doğrulanmadı**. Yüklenen sütunlar `B365H/D/A`, `BWH/D/A` (kapanış `…C…` sütunları değil).

## 5. Kaynak veri: `data\historical_odds\TR.csv`

- 81 maç (82 satır), `Div = T1`, `Date` gg/aa/yyyy, `Time` İngiltere saati. Sağlayıcı maç kimliği sütunu yok.
- Hem maç öncesi (`B365H…`, `BWH…`, `PPH…`, `AvgH…`, `MaxH…`) hem **kapanış** (`B365CH…`, `PPCH…`, `AvgCH…`) oran sütunları var. Kapanış sütunları yüklenmiyor. C'siz sütunların kapanış olmadığı kaynağın `notes.txt` dosyasından **doğrulanmadı**.
- xG (`HxG`, `AxG`), şut, isabetli şut, korner, kart, Üst/Alt 2.5 ve Asya handikap sütunları var; yüklenmiyor (`team_stats` boş).
- Pinnacle bu dosyada `PP…` adıyla geçer; yükleyici `PS…` sütunlarını bekler, dolayısıyla Pinnacle yüklenmiyor. Yalnızca Bet365 ve Betway yüklenir.
- `data/` içeriği Git dışındadır; kaynak ve indirme tarihi ayrıca not edilmelidir (doğrulanmadı).

## 6. Kod durumu

### `src/data_loader.py` (Faz 3 + Faz 4, commit `cf58298` ve `7469a75`)

- `timezone_name` zorunlu keyword parametre; saat dilimi `get_session` açılmadan önce bir kez doğrulanır (geçersizse açık hata, satır atlama yok).
- Kimlik: `sha256(source | ev sahibi | deplasman | CSV yerel maç tarihi)`. Lig, sezon ve saat kimlikte yok. Takım adı normalizasyonu yalnızca kimlikte (`casefold`, boşluk); DB'ye özgün ad yazılır.
- `_resolve_fixture`: kimlikle bulunamazsa ±1 günlük pencerede aynı kaynak ve takımlarla farklı kimlikli kayıt arar; bulursa `FixtureIdentityError`. Lig/sezon uyuşmazlığı varsayılan olarak hata; yalnızca `allow_relabel=True` ile izin. Kickoff farkı güncellenir ve loglanır.
- `FixtureIdentityError` `Exception` türevidir; satır bazlı `except (ValueError, TypeError)` tarafından yakalanmaz, tüm işlem geri alınır.
- Oranlar `fixture_id + bookmaker + market + selection + source` ile eşleştirilir; `captured_at` güncellenir; birden fazla eşleşmede `MultipleResultsFound`. Geçersiz oran satırı, fikstüre dokunmadan önce reddedilir.
- Yükleyici dönüşü: `{"inserted", "updated", "skipped"}`.

### Testler (doğrulandı)

- Güvenli paket: `python -m pytest -q` → **27 passed**.
- `tests/conftest.py`: `DATABASE_DIR` ve `DB_NAME` geçici dizine yönlendirilir, `src` içe aktarılmadan önce; üretim DB'siyle aynıysa oturum durur; her test için tablolar sıfırlanır.
- Kapsam: 1X2 olasılık hesapları, DB izolasyonu, saat dilimi (Londra 24 Ekim 17:00 → 16:00 UTC, 25 Ekim 17:00 → 17:00 UTC, geçersiz ad), kimlik/etiket/rollback/oran bütünlüğü.
- `pytest.ini`: `testpaths = tests`, `norecursedirs` yedek klasörü hariç tutar.

### Bilinen eksikler (kodda doğrulandı)

- `_optional_float`: `nan` ve `inf` değerleri reddedilmiyor; oran `<= 1.0` sessizce atlanıyor (sayaçta görünmüyor).
- Aynı CSV'nin iki kez yüklenmesini doğrulayan regresyon testi yok (scratch DB'de elle doğrulandı: `inserted 0 / updated 486`).
- Doğal anahtar çakışması yalnızca ham fikstür yükleyicisi için test ediliyor.
- Gerçek `TR.csv` başlıklı küçük örnekle "yalnızca C'siz sütunlar yüklenir" testi yok.
- `src/pattern_engine.py::find_similar_fixtures` `as_of_date` almıyor (zaman sızıntısı riski) ve oran türü/saat bulguları nedeniyle çıktıları güvenilir sayılmamalı.
- `main.py` yalnızca `init_db()` çağırır; tekrarlanabilir yükleme betiği yok.

## 7. Scratch DB deneyi (doğrulandı)

`load_historical_odds(TR.csv, source="football_data", league=None, season="2026-2027", timezone_name="Europe/London")` boş bir DB'ye:

- 81 maç (`T1`, `2026-2027`), 486 oran (81 maç × Bet365/Betway × 1/X/2).
- Galatasaray–Çorum `2026-08-14 18:30:00` UTC, skor 2-2.
- İkinci yükleme: `inserted 0 / updated 486`, sayılar değişmedi.

## 8. Faz 5 planı (onaylanan sıra, uygulanmadı)

1. Yeni DB'yi **ayrı adla** kur (`DB_NAME=football_engine_rebuild.db`), üretime dokunma. `DB_NAME` betiğin en üstünde, hiçbir `src` içe aktarmasından önce ayarlanır.
2. Yükle: kaynak `football_data`, lig `None` (CSV `Div`), sezon `2026-2027`, saat dilimi `Europe/London`.
3. Doğrula: `skipped = 0`; salt-okunur sayım (beklenen değer CSV'den hesaplanır; mevcut CSV için 81 fixture ve 486 oran); `scratch_loadtest.db` ile (ev sahibi, deplasman, tarih) üzerinden, ayrıca `kickoff_utc`, skor, lig, sezon ve oran değerleri karşılaştırılır.
4. Hepsi geçerse: `engine.dispose()`, eski DB'yi `database\archive\` altına **taşı** (silme yok), `.sha256` dosyası yaz, özeti doğrula, aynı ad varsa dur.
5. Yeni DB'yi `football_engine.db` olarak yeniden adlandır.
6. `database/archive/` `.gitignore`'a eklenir (ayrı commit). Betik dosya olarak teslim edilir (`scripts/load_tr_csv.py`); hedef DB'de fixture varsa `--allow-existing` olmadan durur.

## 9. Açık kararlar

| Konu | Durum |
|---|---|
| Oran `<= 1.0` ve `nan`/`inf` politikası (öneri: katı hata, satır skipped sayılır) | Karar bekliyor |
| Kapanış oran sütunlarının yüklenmesi ve `odds_type` / `source_column` şema değişikliği | Karar bekliyor |
| Piyasa referansı: Pinnacle veya ortalama kapanış oranı (`PPC…`, `AvgC…`) | Karar bekliyor |
| xG ve şut sütunlarının `team_stats` içine yüklenmesi | Karar bekliyor |
| `find_similar_fixtures` için `as_of_date` | Karar bekliyor |
| `None` ve metin girdileri için açık hata davranışı | Karar bekliyor |
| Çok sezonlu ve çok ligli veri kapsamının artırılması | Karar bekliyor |

## 10. Değişmez ilkeler

- Her özellik yalnızca tahmin anında mevcut veriyi kullanır; kronolojik bölme, rastgele `train_test_split` yok.
- Modeller vig'den arındırılmış piyasa olasılıklarına karşı ölçülür (Brier skoru, log loss, kalibrasyon).
- Piyasadan şüpheli derecede iyi sonuç başarı sayılmaz; önce sızıntı, mükerrer kayıt ve etiket hataları araştırılır.
- Üretim DB'sine yazan, silen veya şemayı değiştiren her işlem: önce yedek ve etki analizi, açık onay.
- Mevcut 81 maç skor modeli veya anlamlı backtest için yetersizdir; model aşamasına veri genişlemeden geçilmez.
- Rastgelelik içeren süreçlerde sabit seed.

## 11. Sıradaki adımlar

1. Küçük "Faz 4b" commit'i: `nan`/`inf` ve `<= 1.0` oran politikası, çift yükleme testi, oran yükleyicisi için doğal anahtar testi, gerçek başlıklı örnek CSV testi.
2. Faz 5: yükleme betiği, `.gitignore` güncellemesi, temiz DB'ye yükleme ve arşivleme.
3. Bu belgeyi Faz 5 sonuçlarıyla güncelle.
4. Çok sezonlu veri, kapanış oranları ve xG ile veri kapsamını genişlet; sonra `evaluation.py` ve piyasa referansı.
