# FutSM — Faz 9b/R2 kanıt ve kabul kaydı

Bu dosya `PROJECT_STATE.md` yerine geçmez; Claude yönetimindeki durum belgesini değiştirmez.

## Yazılım düzeltmesi

- Üç kickoff durumu mevcut şemada korunur: date-only, yerel saat var/zone bilinmiyor, UTC+timezone verified.
- Kaynak `kickoff_date` her durumda yerel takvim tarihidir; UTC tarihinden türetilmez.
- `pattern_engine.find_similar_fixtures`: `as_of_mode=utc|date` ve `odds_time_policy=kickoff_convention|strict`.
- `date` hassasiyetinde aynı günün geçmiş maçını hazır sonuç saymayız; saati uydurmayız.
- `strict` yalnızca gerçek `recorded` zaman damgası <= cutoff; date hassasiyetinde önceki gün gereklidir.
- `kickoff_convention` varsayılanı `kickoff_proxy`/`unknown` oranları varsayım olarak kullanabilir; açıklama ve uyarı döner; gerçek capture olarak sunmaz.
- R2 denetimi: üç durum, verified UTC ↔ yerel tarih/saat uyumu, odds timestamp basis, quality flag kimlik/JSON/öksüz/unknown/stale kontrolleri. Stale flag yalnızca bilgilendiricidir.
- Stats merge ve immutable quality flags üretim kodunda korunur; orijinal kaynak rakamlarına dokunulmaz.
- DST çakışması veya olmayan yerel saat, `verified` UTC'ye zorla çevrilmez.

## Haricî kanıt kapısı — henüz kapanmadı

**Önemli:** Var olan veri yükleyici API'si geçmişe uyumluluk nedeniyle açıkça verilen geçerli IANA saat dilimini otomatik `verified` saymaya devam eder. Bu tek başına bağımsız kanıt değildir. Bu paket, bu semantik borcu gizlemez ve yeni tarihsel veri içeri alımını onaylamaz.

`docs/phase9b_timezone_evidence.json` içinde T1, E0, D1, SP1, I1 ve F1 doğrulanmamış olarak kayıtlıdır. Gerçek doğrulama için lig başına en az üç bağımsız maç, birden çok sezon, en az iki bağımsız kaynak ve DST uygulayan zonlarda kış/yaz kanıtları gereklidir. Kaynak bağlantıları bağımsız incelenmelidir. Kanıt bulunmadan yeni veriler için `timezone_name="unknown"` kullanılmalı veya ingest başlatılmamalıdır.

`python scripts/validate_phase9b_timezone_evidence.py --require-verified` komutu tüm ligler doğrulanana kadar **2** dönüş koduyla durur. Bu bir yayın/üretim kapısıdır; şimdiki kod testlerini engellemez.

## Geliştirme dalı güvenliği

- Baz: `futsm-dev-20261119` / `a266772`.
- Üretim DB, ZIP/CSV, `PROJECT_STATE.md`, migration, commit, staging veya push işlemi uygulayıcı tarafından yapılmaz.
- Önce `--check`; sonra kullanıcı onayından sonra `--apply`.
- `python -m pytest -q` tam yerel doğrulama; `git diff --check` kontrolü.
- Üretim hash'i uygulamadan önce ve sonra salt-okunur biçimde karşılaştırılmalıdır. Geçmiş referans SHA tek başına güncel hash değildir.
- `scripts/audit_production_data.py` güncel **üretim** DB'sine karşı yalnızca salt-okunur kontrol amaçlıdır; eski şema bulunursa R2 hatası raporlar, otomatik migration yapmaz.

## Kapanışta hâlâ bağımsız doğrulanacaklar

1. Kanıtlar toplanıp gerçek kaynaklar incelenmeli; IANA adı yeterli değildir.
2. Şema paritesi gerçek rebuild/test DB üzerinde doğrulanmalı; production terfi yapılmamalı.
3. Gözlemlenen tarih-only/UTC davranışının uçtan uca modele uygunluğu değerlendirilmeli.
4. Faz 9a arşiv metrik tutarsızlıkları ve lisans/usage soruları ayrı tutulmalı.
5. Faz kapanışı Claude'un raporu ve kullanıcı onayından sonra yapılmalı.
