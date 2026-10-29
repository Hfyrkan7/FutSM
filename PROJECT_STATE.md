# FutSM — Project State

**Son güncelleme:** 2026-10-30

## 1. Proje ve güvenlik durumu

- Proje kökü: `D:\futSM`
- Python ortamı: `.venv`
- Python sürümü: 3.12
- Veritabanı: `D:\futSM\database\football_engine.db` (SQLite)
- SQLAlchemy sürümü: 2.1.6

### Git geçmişi

| Commit | Açıklama |
|---|---|
| `6c56625` | `chore: establish FutSM baseline` |
| `c2e29af` | `fix: reject non-finite 1X2 odds` |
| `81478d9` | `chore: ignore local backup files` |

- Yerel Git dalı: `master`
- Uzak depoya push yapılmadı.

### Yedek ve gizli bilgi güvenliği

- Yedek dizini: `D:\futSM_backup_20261030_002538`
- 33 dosya kopyalandı, 0 hata bildirildi.
- Veritabanı yedeğinin hash kontrolü eşleşti.
- Yedek içinde `.env` bulunabilir; paylaşılmamalıdır.
- İlk gizli bilgi taramasında gerçek token veya parola tespit edilmedi. Git geçmişinin tamamı henüz taranmamıştır.
- Uzak depoya push öncesinde tam Git geçmişi ayrıca gizli bilgi taramasından geçirilmelidir.

### `.gitignore` doğrulaması

Aşağıdaki kurallar eklendi:

```gitignore
*.bak_*
test_backup_*/
```

`git check-ignore -v` ile üç örnek doğrulandı:

```text
.gitignore:12:database/*.db     database/football_engine.db
.gitignore:24:*.bak_*           src/pattern_engine.py.bak_20261029
.gitignore:25:test_backup_*/    test_backup_20261029/test_integration.py
```

## 2. Veritabanı envanteri

| Tablo | Kayıt sayısı |
|---|---:|
| fixtures | 164 |
| odds_snapshots | 492 |
| signals | 0 |
| features | 0 |
| team_stats | 0 |
| api_cache | 0 |

### Lig dağılımı

| Lig etiketi | Maç sayısı |
|---|---:|
| T1 | 81 |
| Turkey | 81 |
| Test League | 2 |

T1 ve Turkey kayıtlarının aynı maçları temsil edip etmediği henüz doğrulanmadı. Mükerrer kayıt ihtimali vardır.

Test League kayıtlarının kaynağı ve ilişkili diğer tablo kayıtları ayrıca incelenmelidir. Bu kayıtların test yedeklerindeki testlerden gelmiş olması ihtimal dahilindedir; ancak bu bağlantı kesinleşmiş değildir.

### Sezon ve tarih bilgisi

| Alan | Değer |
|---|---|
| Sezon etiketi | `2025-2026` |
| Maç sayısı | 164 |
| İlk maç tarihi | 2025-08-01 |
| Son maç tarihi | 2026-10-26 |

**Önemli veri kalitesi şüphesi:** Maç tarihleri 2026-10-26'ya kadar uzanırken bütün kayıtlar `2025-2026` sezon etiketi taşıyor. Bu etiketin doğruluğu kesinleşmiş değildir. Özellikle 2026-08 sonrasındaki kayıtlar aylık dağılımla ve kaynak verilerle karşılaştırılmalıdır.

**Modelleme kısıtı:** Mevcut 164 maç, skor modeli geliştirmek ve güvenilir backtest yapmak için yetersizdir. Modül 2'nin önceliği veri kapsamını, doğruluğunu ve bütünlüğünü incelemek olmalıdır. Mevcut veriyle elde edilecek model sonuçları güvenilir performans kanıtı olarak değerlendirilmemelidir.

## 3. Oran verileri

| Alan | Değer |
|---|---:|
| Toplam odds_snapshots | 492 |
| `1` seçimi | 164 |
| `X` seçimi | 164 |
| `2` seçimi | 164 |
| Oran bulunan farklı maç | 83 |
| Bet365 kayıt sayısı | 249 |
| Betway kayıt sayısı | 243 |

Seçim değerleri veritabanında `1`, `X`, `2` olarak saklanmaktadır.

492 kayıt, 164 maçın tamamında oran bulunduğu anlamına gelmez. Bu sayı, üç seçim için oluşturulmuş kayıtların toplamıdır. Oran bulunan farklı maç sayısı 83'tür.

| Bahis şirketi | Oran bulunan farklı maç |
|---|---:|
| Bet365 | 83 |
| Betway | 81 |

### ODDS_COLUMNS kaynak eşlemesi

| Bahis şirketi | Ev sahibi | Beraberlik | Deplasman |
|---|---|---|---|
| Bet365 | `B365H` | `B365D` | `B365A` |
| Betway | `BWH` | `BWD` | `BWA` |
| William Hill | `WHH` | `WHD` | `WHA` |
| Pinnacle Sports | `PSH` | `PSD` | `PSA` |
| VC Bet | `VCH` | `VCD` | `VCA` |

Bu eşleme kaynak sütunlarını ve 1X2 seçimlerini belirtir; oranların açılış veya kapanış oranı olduğunu kanıtlamaz.

### Oran zamanlaması

- İncelenen kayıtlarda `captured_at` değeri maç başlangıç zamanı ile eşleşmektedir.
- Veri yükleyicide gerçek zaman damgası bulunmadığında `captured_at` değerinin maç başlangıcından alınabildiği görülmüştür.
- Her bahis şirketi ve maç için şu an yalnızca tek zaman grubu bulunmaktadır.
- Bu nedenle açılış-kapanış karşılaştırması ve oran hareketi analizi şu an mümkün değildir.
- Oranların açılış mı, kapanış mı yoksa başka bir zamana mı ait olduğu doğrulanmamıştır.

Bu nedenle mevcut oranlar raporlarda **"oran türü doğrulanmadı"** etiketiyle kullanılmalıdır.

`odds_type` ve `source_column` alanlarının eklenmesi değerlendirilebilir. Ancak şema değişikliği için ayrıca plan ve onay gerekir.

## 4. Migration durumu

`migrations/001_update_fixtures.py` dosyası eski `fixtures` tablosunu `fixtures_new` üzerinden yeniden oluşturma yaklaşımı kullanmaktadır.

Migration kapsamında:

- `home_goals`, `away_goals` ve `source` yeni alanlar olarak ele alınmaktadır.
- `league`, `season` ve `kickoff_utc` eski tabloda zaten bulunan alanlardır ve yeni tabloya aktarılmaktadır.

Çalıştırılmadan önce şunlar incelenmelidir:

- Alan eşlemeleri
- Foreign key ilişkileri
- Kayıt bütünlüğü
- Tekrar çalıştırma güvenliği
- Yedek ve geri dönüş planı

**Açık onay olmadan migration çalıştırılmayacaktır.**

## 5. Zaman sızıntısı ve benzer maçlar

`src/pattern_engine.py` içindeki `find_similar_fixtures()` fonksiyonunda:

- `as_of_date` parametresi bulunmuyor.
- Aday maçların hedef maçtan önce oynanmış olmasını zorunlu kılan filtre bulunmuyor.
- Hedef maçın kendisini dışlama yaklaşımı yalnızca `fixture_id` üzerinden değerlendiriliyor.
- Fonksiyonun tanımı bulunmuş, ancak proje içinde çağrı noktası tespit edilmemiştir.

Bu durum zaman sızıntısı açısından önemli bir uyumluluk açığıdır.

### T1 / Turkey mükerrer maç riski

T1 ve Turkey kayıtları aynı maçları temsil ediyorsa, aynı karşılaşmanın farklı fixture kayıtları benzer maç aramasına girebilir.

Yalnızca hedef `fixture_id` değerini dışlamak yeterli değildir. Aynı maçın başka lig etiketi altında bulunan kopyası, uzaklığı sıfır olan bir eşleşme olarak dönebilir.

Bu nedenle T1/Turkey kayıtlarının mükerrer olup olmadığı ve fonksiyonun bu kayıtları nasıl ele aldığı doğrulanana kadar `find_similar_fixtures()` çıktıları güvenilir analiz sonucu olarak kullanılmamalıdır.

### Önerilen düzeltme

- İsteğe bağlı `as_of_date` parametresi eklenmesi.
- Parametre verildiğinde yalnızca hedef tarihten kesin olarak önceki (`<`) maçların aday olması.
- Hedef maçın ve doğrulanmış mükerrerlerinin dışlanması.
- Eski davranışın parametre verilmediğinde korunmasının değerlendirilmesi.
- Backtest sırasında tarih kesim noktasının açıkça gönderilmesi.

Bu değişiklikler uygulanmadan önce test kapsamı ve geriye dönük uyumluluk planı hazırlanmalıdır.

## 6. Test durumu

`tests/test_pattern_engine.py` oluşturulmuş ve `c2e29af` commit'i ile Git'e eklenmiştir.

Son test sonucu: **11 passed**

Test kapsamı:

- Oran normalizasyonu
- Marj hesaplaması
- Geçersiz oran kontrolleri
- Sıfır ve negatif oranlar
- Sonlu olmayan sayısal değerler

### Non-finite odds düzeltmesi

`src/pattern_engine.py` içinde `math.isfinite()` kontrolü eklendi. Böylece `NaN`, pozitif sonsuz ve negatif sonsuz değerleri reddedilir. Sıfır ve negatif oranlar da geçersiz kabul edilir.

`None` ve metin türündeki girdilerin hata davranışı ayrıca netleştirilmelidir. `1.0` veya daha düşük oranların kabul politikası da henüz karara bağlanmamıştır.

### Test yedeği güvenliği

`test_backup_20261029/` içindeki testler henüz doğrulanmamıştır.

Bu testlerin gerçek veritabanına yazma ihtimali bulunduğundan, incelenip güvenli oldukları kanıtlanana kadar çalıştırılmayacaktır.

Test League kayıtlarının bu testlerden kaynaklanmış olması mümkündür; ancak bu yalnızca araştırılması gereken bir olasılıktır, doğrulanmış bir bulgu değildir.

## 7. Modül 2 öncesi veri kontrolleri

Bir sonraki aşamada yalnızca salt okunur kontroller yapılacaktır:

1. T1 ve Turkey kayıtlarında tarih, ev sahibi, deplasman ve skor eşleşmelerinin incelenmesi.
2. Test League kayıtlarının kaynağının ve ilişkili odds/signals kayıtlarının incelenmesi.
3. Sezon ve tarihlerin aylık dağılımının çıkarılması; özellikle 2026-08 sonrası kayıtların kontrolü.
4. UNIQUE kısıtının lig, sezon, tarih, ev sahibi ve deplasman alanları açısından incelenmesi.
5. Oran bulunan 83 maç ile oran bulunmayan 81 maçın lig ve tarih dağılımlarının karşılaştırılması.

164 maçın skor modeli ve güvenilir backtest için yetersiz olması nedeniyle Modül 2, model geliştirmeden önce öncelikli aşamadır.

Bu kontrollerde üretim veritabanına yazma yapılmayacaktır.

Veri birleştirme, silme, sezon etiketi düzeltme veya şema değiştirme işlemleri için önce etki analizi, yedek ve açık onay gerekir.

## 8. Model değerlendirme ilkeleri

- Eğitim ve test ayrımı kronolojik yapılmalıdır.
- Rastgele `train_test_split` kullanılmamalıdır.
- Her model, marjı kaldırılmış piyasa olasılıklarına karşı değerlendirilmelidir.
- Açılış/kapanış türü bilinmeyen oranlar bu belirsizlikle raporlanmalıdır.
- `src/evaluation.py` içinde Brier Score, Log Loss ve olasılık kalibrasyonu ölçümleri bulunmalıdır.
- 1X2 olasılıklarının her biri [0,1] aralığında olmalı ve toplamları 1 olmalıdır.
- Skor matrisi, 1X2, Alt/Üst ve KG Var/Yok olasılıkları arasında tutarlılık sağlamalıdır.
- Rastgelelik içeren her süreç sabit seed kullanmalı; aynı veriyle aynı sonuç üretmelidir.
- Piyasaya göre şüpheli derecede iyi sonuçlar başarı olarak kutlanmamalı; öncelikle zaman/veri sızıntısı kontrolüne alınmalıdır.

## 9. Açık kararlar

| Konu | Durum |
|---|---|
| `odds_type` ve `source_column` şema tasarımı | Karar bekliyor |
| `find_similar_fixtures()` için `as_of_date` | Karar bekliyor |
| T1/Turkey mükerrer kayıt kontrolü | Yapılacak |
| Sezon etiketi doğrulaması | Yapılacak |
| Test League kayıtları incelemesi | Yapılacak |
| 1.0 ve altı oran politikası | Karar bekliyor |
| `None` ve metin girdilerinin hata davranışı | Karar bekliyor |

## 10. Sonraki adımlar

1. Git geçmişinin tamamını push öncesinde gizli bilgi taramasından geçirmek.
2. Modül 2 kapsamında ilk olarak T1/Turkey mükerrer kayıtlarını salt okunur incelemek.
3. Sezon/tarih tutarsızlığını ve Test League kayıtlarının kaynağını doğrulamak.
4. Benzer maç fonksiyonunun zaman sızıntısı ve mükerrer eşleşme risklerini gidermek için ayrı bir değişiklik planı hazırlamak.

**Temel kural:** Veritabanı şeması veya mevcut kayıtlar üzerinde değişiklik yapılmadan önce etki analizi ve açık kullanıcı onayı alınmalıdır.
