# FutSM — F-05 ortak maç ve 1X2 model/piyasa karşılaştırması

**Durum:** Geliştirme paketi; Claude'un bağımsız kabul raporu beklenir. `PROJECT_STATE.md` yerine geçmez.

## Amaç ve kapsam

Aynı maçlar üzerinde **FutSM model** (model_factory), **eşit olasılık**, **yalnızca eğitim verisinden öğrenen lig önseli** ve **piyasa marjı arındırılmış olasılığı** karşılaştırılır. Önceki Faz 10 modülleri (`src/backtest.py`, `src/baselines.py`, `src/evaluation.py`) yeniden kullanılır; onların testleri veya kamuya açık API'leri değiştirilmez. Bir sonuç sadece tüm dört yöntem için mevcutsa ortak karşılaştırma kümesine girer. Eksik piyasa verisi tahminle veya başka zamandan oranla doldurulmaz.

Bu paket **F-06 sinyal üretmez**, bahis tavsiyesi, tahmin gücü veya kârlılık iddiasında bulunmaz. Ham veri, üretim DB, migration ve Git geçmişini değiştirmez. `src/f05_adapter.py` yalnızca önceden verilmiş ORM nesnelerini yorumlayan salt-okunur fonksiyondur.

## Ortak maç sözleşmesi

`run_f05_comparison(matches, model_factory, ...)` her `matches` kaydında şu alanları ister:

| Alan | Anlamı |
|---|---|
| `fixture_id`, `source` | Benzersiz maç kimliği ve veri sağlayıcı |
| `league`, `season` | Lig/sezon |
| `kickoff_date` | Kaynağın **yerel** maç tarihi (UTC'den türetilmez) |
| `kickoff_utc`, `kickoff_tz_basis` | Saat dilimli UTC; doğrulanmışsa `verified`; tarih-only maçlar UTC backtest'e alınmaz |
| `outcome` | Kesinleşmiş `1`, `X`, `2`; henüz bitmemişse `None` |
| `result_available_at` | Sonucun tahmin anında bilinebileceği **haricen doğrulanmış** UTC zaman; **otomatik 3 saat eklenmez** |
| `features`, `feature_available_at` | Özellikler ve her özelliğin öğrenilme zamanı. Model yalnızca backtest'in kısıtladığı tahmin görünümünü görür |
| `market_snapshots` | Her kayıtta `bookmaker`, `market_type`, `captured_at_basis`, `captured_at`, `kickoff_utc`, `odds_1x2` bulunur |

`market_type`: `closing`, `pre_match`, `unknown`. `captured_at_basis`: `recorded`, `kickoff_proxy`, `unknown`. `odds_1x2` sırası daima `[1, X, 2]` veya aynı anahtarlarla sözlüktür. Maç sonucu etiketinin sırası daima `1, X, 2`.

### Zaman güvenliği

- `strict` (varsayılan): Gerçek **recorded** oran toplama anı hedef maçın başlangıcından **kesinlikle önce** olmalı (`captured_at < kickoff_utc`). `unknown` ve `kickoff_proxy` kabul edilmez.
- `kickoff_convention`: `kickoff_proxy` yalnızca aynı hedef maçın başlangıcına referans veriyorsa diagnostik karşılaştırmada kullanılabilir; **gerçek kayıt zamanı olarak sunulmaz ve performans iddiası kapalıdır**. Zamanı hiç bilinmeyen `unknown` yine dışlanır.
- Date-only / doğrulanmamış UTC, UTC walk-forward model değerlendirmesine alınmaz. Aynı günlük sıralama veya tahmini kickoff üretilmez. İstenen tarih-only karşılaştırmalar ayrıca R2'nin `as_of_mode="date"` analiziyle ele alınmalıdır; F-05 UTC performans kıyasına sokulmaz.
- Sonuç yalnızca `result_available_at < target kickoff` olduğunda önceki maçın eğitimine girer. Eşit zaman kabul edilmez. Hedefin sonucu ve gelecek özellikleri modele verilmez. Warmup sezonu backtest'in eğitim sezonudur.
- `source_evidence_approved=False` varsayılanı açık kalır; kanıt ve lisans kontrolü bitmeden model üstünlük veya performans iddiası açılamaz.
- `captured_at` UTC olarak saklanmış SQLite tarih-zaman alanlarından okunuyorsa adapter SQLite'nın saat dilimi bilgisini düşürdüğü durumlarda **yalnızca açıkça verified/recorded/proxy metadatası varsa** naive timestamp'i UTC olarak işaretler. Bu davranış başka kaynaklardaki belirsiz saatlere uygulanmaz.

## Karşılaştırma ve rapor

Çağrı:

```python
report = run_f05_comparison(
    matches,
    model_factory,
    odds_time_policy="strict",
    min_training_matches=500,
    source_evidence_approved=False,
)
```

- `counts`: toplam/uygun/model tahmini/ortak maç/piyasa mevcut/önsel mevcut; ön filtre dışlamaları ve ortak küme dışlamaları.
- `availability`: her model tahmini için eşit/önsel/piyasa durumu ve tam zaman dayanağı. Eksik seçimler `unavailable` olarak kalır.
- `comparison.fixture_ids`: dört yöntemin karşılaştırıldığı **aynı maçlar**; Brier (üç sınıf kare hata toplamı), log loss ve RPS bu eşleşik kümeden hesaplanır.
- `comparison.paired_rps`: yalnızca kabul alt limitleri, strict/recorded, doğrulanmış oran türü ve bağımsız kaynak kanıtı koşullarının tamamı sağlanırsa eşleşik bootstrap karşılaştırması. Yetersiz örneklemde `None`.
- `performance_claim_allowed`: canlı yayın izni değil, salt istatistiksel iddia kapısıdır. Ayrı lisans/usage onayı hâlâ gereklidir.

### Doğrulama komutları

```powershell
python -m pytest -q tests/test_f05_comparison.py tests/test_f05_adapter.py
python -m pytest -q
python scripts/run_f05_demo.py
```

Demo tamamen yapay maçlar kullanır; çıkışları gerçek maç tahmini değildir. **Testler başarıyla çalışmadan F-05 kabul edilmiş sayılmaz.**

## Bilinen açık kararlar

1. Gerçek sonuçların `result_available_at` kayıtları mevcut `Fixture` şemasında yoktur. F-05 bunu kickoff + sabit saat olarak *uydurmaz*; doğrulanmış haricî kaynağın sağlamasını ister. DB adaptörü eksik bıraktığında kayıtlar dışlanır.
2. T1 mevcut tarihsel odds kayıtlarında `captured_at_basis=kickoff_proxy` ve `odds_type=unknown` olabilir. `strict` modda bunlarla piyasa değerlendirmesi boş kalması **doğru ve güvenli davranıştır**.
3. Yalnızca iki sezon, 500 eğitim maçı, 200 test maçı, iki test sezonu ve sınıf başına 20 maç alt limitlerinin sağlanması (Faz 10 kabulü), tarihsel veri kalite/lisans ve gerçek karşılaştırma değerlendirmeleri sonraki kontrol noktasıdır.
4. İlk F-05 sürümü kullanıcı tarafından verilen veri kümesi üzerinden çalışır. Üretim DB'sinden otomatik okuyan/yazan günlük pipeline bu paketin parçası değildir.
5. Claude raporu ile ortak sözleşme ve model eğitimi semantiği ayrıca karşılaştırılacaktır.
