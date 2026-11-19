# FutSM — F-06 1X2 sinyal aday motoru (fail-closed)

**Temel commit:** `3d08688`, geliştirme dalı `futsm-dev-20261119`.
**Durum:** Kod/test uygulama paketi; Claude bağımsız kabulü ve gerçek veri onayı bekler. `PROJECT_STATE.md` değiştirilmez.

## Amaç

F-05'in **geçmiş maçlardan ürettiği doğrulama raporu** ile ayrı bir **gelecek maç tahminini** karşılaştırmak; matematiksel beklenen değer (EV), piyasa farkı ve belirsizlik alt sınırına dayalı *yalnızca elle incelenebilecek adaylar* oluşturmak. Kaynak verisi, tarihsel sonuç ve bir bahis kararının birbiriyle karışması önlenir. F-06 hiçbir şekilde bahis gerçekleştirmez, dışarıya sinyal yayımlamaz, DB'ye kayıt yazmaz, ağ bağlantısı açmaz.

Sistem güvenli varsayılanlarla başlar: bağımsız kanıt bayrakları **False**, `performance_claim_allowed=False`, `execution_permitted=False`, `publication_permitted=False`. Henüz onaylanmamış model ve tarihsel kanıtlarla **`no_signal` beklenen çıktıdır**.

## Girdi sözleşmesi

`run_f06_signal_engine(f05_report, targets, ...)`

- `f05_report` — `run_f05_comparison` çıktısı (`f05-1.0`). Geçmişteki **aynı maçlar üzerinde** model/piyasa RPS karşılaştırması; örneklem yeterlilik kapısı; salt `strict`/`recorded`; bağımsız kaynak onayı.
- Her `targets` kaydı **henüz sonuçlanmamış ayrı** bir maçı temsil eder: `fixture_id`, `source`, `league`, `season`, `kickoff_tz_basis`, `kickoff_utc`, `as_of`, `model_generated_at`, `model_training_cutoff`, `model_version`, `model_probabilities`, `probability_lower_bounds`, `uncertainty_method`, `market_snapshots`.
- `outcome`, `result`, `home_goals` veya `away_goals` hedef girdisinde **yasaktır**. F-05'in tarihsel `comparison.rows` kayıtları yeni maç tahmini gibi beslenemez.
- UTC zamanları ISO-8601 offset bilgisi taşır. `model_training_cutoff < model_generated_at <= as_of < kickoff_utc` koşulu zorunludur. Modelin bu işaretleri doğru raporlaması ayrıca denetlenmelidir.
- `model_probabilities` dizisi `[P(1), P(X), P(2)]` olmak üzere 0–1 aralığındadır, toplamı 1'dir. `probability_lower_bounds` yine 0–1 aralığında olup her öğe ilgili tahmin olasılığından büyük olamaz. Alt sınırların **hangi istatistiksel yöntemle kalibre edildiği** ayrı bağımsız incelemeyi gerektirir.
- `market_snapshots` yalnızca F-05 sözleşmesindeki **tam** 1X2 gruplarından oluşur. `bookmaker`, `market_type=pre_match|closing`, `captured_at_basis=recorded`, `captured_at <= as_of` ve `captured_at < kickoff_utc` zorunludur. `kickoff_proxy` / `unknown` dışlanır. `1/X/2` aynı kaydın `odds_1x2` değerleridir. Yakalama zamanı üretilmez.

## Matematik

Her 1/X/2 seçiminde:

- **Başabaş olasılığı:** `p_break_even = 1 / decimal_odds`.
- **Piyasa farkı:** `market_edge = p_model - p_market_no_vig` (F-05'te seçilmiş marj çıkarma yöntemi ile).
- **Nokta EV:** `EV = p_model * decimal_odds - 1` (1 birimlik nominal getiri beklentisi, işlem maliyeti varsayımı yok).
- **İhtiyatlı alt EV:** `EV_lower = p_model_lower_bound * decimal_odds - 1`.

Negatif EV, olumlu piyasa farkı veya pozitif EV, tek başına modelin istatistiksel olarak üstün olduğuna kanıt oluşturmaz. Sayılar maliyet, limit, komisyon, kayma (slippage), piyasa değişimi veya operasyonel riskleri ölçmez.

**Başlangıç eşikleri yalnızca mühendislik varsayımıdır, doğrulanmış kârlılık stratejisi değildir:** `EV >= 0.03`, `market_edge >= 0.02`, `EV_lower >= 0.01`, `model_probability >= 0.35`. Kayıtlı oran **en fazla 120 dakika**, model tahmini de **en fazla 120 dakika** eski olabilir (`max_quote_age_minutes`, `max_model_age_minutes`). Eşikler Python API'sinde açık parametrelerle değiştirilebilir; her raporda kullanılan eşikler kayıtlıdır. Eşit adaylarda ihtiyatlı EV, nokta EV ve sabit 1/X/2 sırasıyla deterministik seçim yapılır.

## Fail-closed inceleme kapıları

**F-05 / geçmiş kanıt:** `performance_claim_allowed=True`, yeterli örneklem, `odds_time_policy=strict`, `source_evidence_approved=True`, tamamı `recorded` ve türü bilinen piyasa, modelin piyasadan daha düşük RPS'si ve eşleşik bootstrap için **model−piyasa farkı %95 üst güven sınırı <0**.

**Model ile F-05 bağlantısı:** `approved_model_version`, `model_identity_verified=True`; yeni hedefin `model_version` eşleşmeli. F-05 v1 raporu **model sürüm karmasını/fingerprint'ini içermediğinden**, `model_identity_verified=True` yalnızca bağımsız incelemeye dayalı *beyan*dır, kriptografik kanıt değildir. Üretim veya dışa yayın yetkisi çıkarılamaz.

**Belirsizlik:** `uncertainty_evidence_verified=True`, hedefte alt olasılık sınırları ve adlandırılmış yöntem. Bu bayrağın gerçek bir *out-of-sample* kalibrasyon kanıtına dayandığı ayrıca denetlenmelidir.

**Yeni hedef:** fiyat ve tahmin yaş kapıları da geçilmeli; hedefin tarihi/UTC `verified` olmalı, model daha önce üretilmiş olmalı, F-05 doğrulamasının aynı `(source, league)` kapsamında kalmalı, doğrulama örneklemiyle aynı fixture_id olmamalı, yalnızca gerçek zamanlı kaydedilmiş ve tahmin anında bilinebilecek bir fiyat grubu seçilmeli.

Kapılardan biri eksikse hesaplanabilir seçimler `selection_diagnostics` içinde gösterilir ancak **`status=no_signal`, `selected=None`** olur. Tüm kapılar geçilirse bile `status=candidate_for_manual_review` yalnızca *manuel inceleme adayıdır*. Bu çıktı **eylem yetkisi değildir**.

## Çıktı

- `schema_version`, `analysis_run_id`, `status`, `counts`, `thresholds`, `evidence_gates`, `rows`, `warnings`.
- `rows[i].market` seçilen kayıtlı oran kaynağını, oran türünü ve UTC yakalama zamanını içerir.
- `rows[i].selection_diagnostics` bütün 1/X/2 matematik hesaplarını, `threshold_reasons` ve güven alt sınırlarını içerir.
- `rows[i].reasons` veri veya bağımsız kabul eksiklerini ayrıntılı gösterir.
- `selected` yalnızca bütün kapılar tamamlandıysa dolabilir.
- **Sonuç hiçbir zaman otomatik kayıt, yayın, satın alma veya bahis tetiklemez.** Mevcut `save_signal_candidates` fonksiyonuna otomatik bağlantı yapılmamıştır.

## Yerel doğrulama

```powershell
python -m pytest -q tests/test_f06_signal_engine.py tests/test_f06_f05_integration.py
python -m pytest -q
python scripts/run_f06_demo.py
python scripts/run_f06_demo.py | python -m json.tool > $null
```

Demo altı tamamen yapay tarihsel maç ve bir yapay gelecek maçla çalışır. F-05 geçmiş örneklem yetersiz olduğu için beklenen F-06 sonucu **`no_signal`** olur. Birim testlerinde onay yolunun davranışı **yapay kanıt raporlarıyla** sınanır; bu, gerçek bir modelin kabul edildiği anlamına gelmez.

## Açık kabul başlıkları

1. F-05 model kimliği/fingerprint ve gerçek sonuç öğrenilme zamanlarının izlenebilirliği.
2. Bağımsız saat dilimi / veri lisans kaynak kanıtı ve yeterli iki-sezon+ karşılaştırma veri seti.
3. Belirsizlik alt sınırlarının kalibrasyonu, leakage audit ve eşleşik piyasaya karşı *out-of-sample* üstünlük.
4. 120 dakikalık geçici fiyat/tahmin yaş eşiklerinin saha doğrulaması; piyasa değişimi, limit/maliyet, yayın/lisans izinleri ve kullanıcı onayı.
5. Claude'un F-06 mimari gözden geçirmesi, resmi faz kabulü ve sonraki kullanım kararları.

**F-06 v1 yazılımın hazırlanması, gerçek piyasa avantajının kanıtı veya Faz 11/12 tamamlanması değildir.**
