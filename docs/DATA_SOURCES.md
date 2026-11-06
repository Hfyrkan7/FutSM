# FutSM — Veri Kaynakları

**Son güncelleme:** 2026-11-06  
**Durum:** ENVANTER TAMAMLANDI. Kaynak kullanım izinlerinin kapsamı ve bazı veri semantiği konuları ayrıca doğrulanmalıdır.

## 1. Dosya özeti

FutSM kapsamında incelenen Football-Data tarihsel veri arşivi, 34 ZIP dosyasından ve toplam 711 CSV arşiv girdisinden oluşmaktadır. ZIP dosyalarının sezon etiketleri 1993/94–2026/27 aralığını kapsar; eski sezonların tümü kesintisiz değildir.

Hedeflenen 11 lig için 1993/94–2026/27 arasındaki 34 sezon üzerinden 374 olası lig-sezon kaydı vardır. Arşivde bunların 369'u bulunmuş, 5'i eksik tespit edilmiştir.

Mevcut Türkiye Süper Lig (`T1`) 2026/27 `TR.csv` dosyası 81 maç kaydı ve 38.772 bayt boyutundadır. Dosyada maç sonuçları, maç öncesi 1X2 oranları ve desteklenen maç istatistikleri bulunur.

ZIP arşivi `D:\futSM_data_archive\football_data\raw` konumunda, FutSM proje dizininin dışında tutulmaktadır. Envanter ve SHA-256 hesaplamaları arşiv dosyaları açılmadan yapılmıştır. ZIP dosyaları henüz çıkartılmamış ve üretim veritabanına aktarılmamıştır.

## 2. Kaynak ve mevcut TR.csv dosyası

| Alan | Değer |
|---|---|
| Sağlayıcı | Football-Data.co.uk |
| Ana veri sayfası | https://football-data.co.uk/downloadm.php |
| Türkiye lig sayfası | https://football-data.co.uk/turkeym.php |
| Mevcut sezon dosyasının doğrudan adresi | https://football-data.co.uk/mmz4281/2627/T1.csv |
| Yerel dosya | `data/historical_odds/TR.csv` (Git dışında tutulur) |
| Kapsam | Türkiye Süper Lig (`Div = T1`), 2026/27 |
| Maç tarih aralığı | 14.08.2026–26.10.2026 |
| Maç sayısı | 81 |
| Dosya boyutu | 38.772 bayt |
| İndirme tarihi ve saati | 05.11.2026 15:18 (proje envanter kaydı) |
| SHA-256 | `C307B0CC913901A1821D8F8E6FA0F628E50113561A5A3D0EC6BBDB6834A1CDAE` |
| Kullanım amacı | Yerel deneme ve araştırma (kullanıcı beyanı) |

İndirme zamanı proje envanterinde kayıtlıdır; sağlayıcının indirme sunucusundan alınmış bağımsız bir zaman damgası değildir. Ana veri sayfası ve Türkiye sayfası indirme dizinidir; doğrudan CSV adresi ayrıca yukarıda belirtilmiştir.

## 3. ZIP arşivi envanteri

| Alan | Değer |
|---|---|
| Arşiv dizini | `D:\futSM_data_archive\football_data\raw` |
| ZIP dosyası sayısı | 34 |
| Toplam arşiv girdisi | 711 |
| CSV girdisi | 711 |
| Diğer girdi türleri | 0 |
| Envanter yöntemi | ZIP içeriğini listeleme; dosyalar çıkartılmadı |
| SHA-256 yöntemi | PowerShell `Get-FileHash -Algorithm SHA256` |
| Envanter / hash hesaplama tarihi | 05.11.2026 |
| Proje dizini dışında mı? | Evet |
| Üretim DB'ye aktarıldı mı? | Hayır |
| ZIP'ler çıkartıldı mı? | Hayır |

### 3.1 ZIP dosyalarının SHA-256 değerleri

Aşağıdaki değerler kullanıcının 05.11.2026 tarihinde çalıştırdığı PowerShell `Get-FileHash` çıktısından alınmıştır.

| Dosya | SHA-256 |
|---|---|
| `0001.zip` | `56D48575F4100B37467F945FE8E06C69D70040F36071909493634D2D703ED6EF` |
| `0102.zip` | `71C13582810352BEDB98170ACCE85D8574115DB2CA567231F0BD000124978781` |
| `0203.zip` | `71A32FE8D545A66EEB3741F72CED5AF95FAD083E6229F6B54DDE3F9A1B8E7331` |
| `0304.zip` | `65C090AF1E9DC6380A74D861B58E9B3AD96B44B46B6BD65D658BA54E394C7D7B` |
| `0405.zip` | `2EBAB6E1EC004E2D7A6B5E642F75C86EA0303C49A8197EA0A96D07E66C624F77` |
| `0506.zip` | `598B520CB85AE1B9BEB67F6C9CCF589BF83D773472A321E65522F072457B87E6` |
| `0607.zip` | `EC5E92FBAB5FB925E3FC89862A0931B885C5209AE5F35BC08AD84031C2DD3519` |
| `0708.zip` | `25E7948B004ABA3B6566D1EC1AA4F9E75FD3CDFD3F47F01A7DEF3736137686C0` |
| `0809.zip` | `00164F38EB7706B908AF0717D86A862F3F139A0FFFA5F7C174CAAB7AFD2F6067` |
| `0910.zip` | `BDDE8488309834C5960B92916CBFC0D3E909F52DAB925EF1532F2DECFB3FDA2A` |
| `1011.zip` | `7F874AC455D644DC8713C03B7F1FBCAC98587A1CA021658A7672BB0D9FD3CD4C` |
| `1112.zip` | `D750B4C6D21F522CDA10B5C7C038802DF4F9903AE5AA83D4AB3EABCE844B3223` |
| `1213.zip` | `FF119AA195BEDCFFE8DF3121457BE117509F51BD6229C058525FBCAA338C2888` |
| `1314.zip` | `4842F097D198919EDC4D4E66059FA54606E3E0FF70331B5FA075C32617C1D822` |
| `1415.zip` | `E69E7701B9023CFA80DA26A99E799717C1CA66899958B36663AD0584FBBEB3E9` |
| `1516.zip` | `8D97B6F0A987D1EE208E21C95E00A0B7D53DCAA23C5D72601638A5C35C7F5E6C` |
| `1617.zip` | `08B2243DA79490835935A927F0FC773A060AA276E7D4881E666232D1566BC98E` |
| `1718.zip` | `86000F657B8E7F8764D31189BD7F9FA73EDB2F128CA64A0D3EA93141894C259A` |
| `1819.zip` | `39F29ED74B7428B471F7A0E0AB28E5BC43611B7787D10E23BD38A4E512AC432B` |
| `1920.zip` | `97DAE86444F2683C4C95FEEEE1FD61E98BA212123A0BCB1CF94710506A195EDC` |
| `2021.zip` | `E7852023136AD15A3B821A6DC0175FC282874CA4DCCAF3D5E578A02F3478C868` |
| `2122.zip` | `8A633F9E6340F8E1DEFF46A0BC83341A5CE35250721B98A21A541083D20C8968` |
| `2223.zip` | `64797EEBA5A25286DA0E0DFCAF82F7B31A4F821263CEBB993573A120B7A9D558` |
| `2324.zip` | `F86AC89C3DF57BE812FC25D4D4AECA0EF98B910483E59560C0F7B406118E3C5A` |
| `2425.zip` | `4DC3ABFDC48A6B7E507873F356E9EF84C24E86E6DD654995A050E1AA5ED9F0DE` |
| `2526.zip` | `0CF572EDF7185AC08BB56B0940056ED693A6300D7CA348C91700BBD5F9BBFA66` |
| `2627.zip` | `E3FAACE2E1C505BCC3198476B37AD034E55CF781BAE0C5144A11653A7C3829AC` |
| `9394.zip` | `3783336656574F3F2ED05C8428A44F00FB43EC040ED2F91C996D0DA9072A6ACB` |
| `9495.zip` | `FBA4CCF231C8CE16CD45249FDC6A6142453344A3D425DFF44F4BD275F6ED80F1` |
| `9596.zip` | `064D8E0854D56B5477112FD334DE1C66DBEA3F8C6300A4071B545B5B2497148C` |
| `9697.zip` | `894519ED707B37345F12CD8BB2343A5CDED1E9FBAC1B9C4F7D0FFEE3A395E728` |
| `9798.zip` | `4C95333397E81CE3A37CBBF340DD80B9E2E38DB1CE16128E7B365CE7619B5CB4` |
| `9899.zip` | `A45829BF957092091E173AA85CACE87DDC3510411010A9DF184763FB00C65F7A` |
| `9900.zip` | `58E9B6B440ECF157AA0A843585F0C03C17907C731C429DC61EC3F31F59E4B158` |

## 4. Hedef liglerin sezon kapsama matrisi

Kapsama hesabı, 1993/94 (`9394`) ile 2026/27 (`2627`) arasındaki 34 sezon etiketi ve ZIP içindeki CSV dosya adları üzerinden yapılmıştır. Bu tablo arşivde dosyanın bulunup bulunmadığını gösterir; CSV içeriğinin satır kalitesi veya maçların eksiksizliği anlamına gelmez.

| Lig | Kod | Mevcut sezon dosyası | Eksik sezon |
|---|---:|---:|---|
| Türkiye Süper Lig | `T1` | 33/34 | `9394` |
| İngiltere Premier League | `E0` | 34/34 | Yok |
| Almanya Bundesliga | `D1` | 34/34 | Yok |
| İspanya La Liga | `SP1` | 34/34 | Yok |
| İtalya Serie A | `I1` | 34/34 | Yok |
| Fransa Ligue 1 | `F1` | 34/34 | Yok |
| Hollanda Eredivisie | `N1` | 34/34 | Yok |
| Portekiz Primeira Liga | `P1` | 33/34 | `9394` |
| Belçika Pro League | `B1` | 32/34 | `9394`, `9495` |
| İskoçya Premiership | `SC0` | 33/34 | `9394` |
| Yunanistan Super League | `G1` | 33/34 | `9394` |
| **Toplam** |  | **369/374** | **5 lig-sezon dosyası** |

## 5. Sütun gruplarının mevcut TR.csv içindeki durumu

Aşağıdaki yükleme durumu, mevcut Türkiye 2026/27 `TR.csv` dosyasının FutSM veri yükleme hattı için kaydedilen durumudur; arşivdeki 711 CSV'nin tamamına genellenmemelidir.

| Grup | Sütunlar | FutSM'ye yükleniyor mu? |
|---|---|---|
| Maç bilgisi | `Div`, `Date`, `Time`, `HomeTeam`, `AwayTeam`, `FTHG`, `FTAG`, `FTR` | Evet |
| Maç öncesi oranlar (C'siz) | `B365H/D/A`, `BWH/D/A` | Evet (`odds_type = unknown`) |
| Diğer maç öncesi oranlar | `PPH/D/A`, `AvgH/D/A`, `MaxH/D/A` vb. | Hayır |
| Kapanış oranları | `B365CH/CD/CA`, `PPCH/CD/CA`, `AvgCH/CD/CA` vb. | Hayır |
| Maç istatistikleri | `HxG/AxG`, `HS/AS`, `HST/AST`, `HC/AC`, `HF/AF`, `HY/AY`, `HR/AR` | Evet (`fixture_stats`, 14 alan) |
| Devre arası skoru | `HTHG`, `HTAG`, `HTR` | Hayır |
| Üst/Alt 2.5 ve Asya handikap | `B365>2.5` vb., `AHh` vb. | Hayır |

Mevcut TR.csv için maç başına istatistik alanları 81/81 (%100) doludur. Pinnacle kapanış oranı 80/81 (%99) maçta bulunmaktadır.

## 6. Doğrulanan ve doğrulanmayan veri özellikleri

### 6.1 Doğrulananlar

- `Time` sütununun `Europe/London` saat diliminde olduğu, birden fazla maçın gerçek başlama saatiyle haber kaynakları üzerinden karşılaştırılarak kontrol edilmiştir.
- FutSM veritabanında fikstür başlama zamanları UTC olarak saklanmaktadır.
- Mevcut TR.csv dosyasında 81 maç kaydı vardır.
- Mevcut TR.csv dosyasında 14 maç istatistiği alanı maç başına doludur.
- Arşiv ZIP envanterinde 34 ZIP, 711 CSV girdisi ve hedef ligler için 369/374 kapsama tespit edilmiştir.
- Her ZIP için SHA-256 değeri hesaplanıp bu belgeye kaydedilmiştir.

### 6.2 Doğrulanmayanlar / dikkat noktaları

- C'siz oran sütunlarının kesin olarak açılış oranı mı yoksa belirli bir ara zamanda toplanmış oran mı olduğu bu proje kapsamında doğrulanmamıştır. Sağlayıcının `notes.txt` açıklaması incelenmeden `odds_type = unknown` olarak tutulmalıdır.
- xG değerlerinin sağlayıcı tarafından hangi yöntemle üretildiği ve doğruluk seviyesi bağımsız olarak doğrulanmamıştır.
- 711 CSV dosyasının tamamı henüz çıkartılıp satır sayısı, sütun şeması, boş değerler ve veri kalitesi açısından incelenmemiştir.
- Kapsama matrisi yalnızca CSV dosyasının ZIP içinde bulunmasını gösterir; dosya içeriğinin eksiksiz veya hatasız olduğunu garanti etmez.
- İndirme zamanı proje envanter kaydıdır; sağlayıcı tarafından imzalanmış veya doğrulanmış indirme makbuzu değildir.

## 7. Kullanım koşulları, lisans ve atıf

Football-Data'nın resmi **Fair data usage policy** açıklamasına göre ücretsiz CSV/Excel verileri özel bireylerin kişisel bahis kullanımı ve/veya akademik ilgi-araştırma amacı için sunulmaktadır. Açıklama, manuel indirmeye veya haftada en fazla iki kez yapılan hafif otomatik indirmeye izin verilen kullanım çerçevesi olarak işaret eder. Ağır ve tekrarlayan otomatik indirmeye dayanan ticari veya veri eğitimi projelerinin ücretsiz veri kullanım amacı dışında olduğu belirtilir; bu tür ihtiyaçlar için TheStatsAPI aboneliği önerilir.

Bu açıklama aşağıdaki konuları açıkça ve ayrı ayrı lisanslamamaktadır:

- Ham CSV/ZIP dosyalarının yeniden dağıtımı veya üçüncü kişilere sunulması
- Bu verilerden üretilen tahminlerin, bahis sinyallerinin veya analizlerin herkese açık yayımlanması
- Ticari bir ürün veya hizmet içinde türetilmiş verilerin kullanılması
- Atfın zorunlu biçimi ve kapsamı

Bu nedenle bu belge, ham verinin yeniden dağıtımına veya herkese açık sinyal yayınlamaya izin verildiği sonucunu çıkarmaz. Bu kullanım türleri için sağlayıcıdan yazılı açıklama/izin alınana kadar ham dosyalar yerel tutulmalı; kamuya açık veya ticari kullanım onaylanmış kabul edilmemelidir. Kaynağın veri sayfasında verilerin lig maçı tahmini amacıyla sağlandığı ve kaynak katkılarının `Notes.txt` içinde açıklandığı da belirtilmektedir.

**Kullanım durumu (FutSM):**
- Yerel envanter, yazılım testi ve veri şeması incelemesi: proje içi kullanım olarak kayıtlıdır.
- Ağır/tekrarlayan otomatik indirme: yapılmamalıdır.
- Ham verinin yeniden dağıtımı: izin doğrulanmadı; yapılmamalıdır.
- Herkese açık sinyal/analiz yayını: izin doğrulanmadı; yayın hakkı varsayılmamalıdır.
- Ticari kullanım veya model eğitimi: ücretsiz veri politikasının kapsamı dışında belirtilmiştir; ayrıca izin/uygun lisans gerekir.
- Atıf: kaynak ve veri sağlayıcı bu belgede belirtilmiştir; sağlayıcının zorunlu atıf biçimi ayrıca doğrulanmamıştır.

### 7.1 Kaynak bağlantıları

- Ana tarihsel veri indirme sayfası: https://football-data.co.uk/downloadm.php
- Türkiye lig veri sayfası: https://football-data.co.uk/turkeym.php
- Mevcut T1 2026/27 CSV: https://football-data.co.uk/mmz4281/2627/T1.csv
- Sağlayıcı kullanım politikası ve iletişim: https://football-data.co.uk/contact.php
- Sağlayıcı veri açıklamaları / kaynak katkıları: https://football-data.co.uk/data

**Web sayfalarının kontrol tarihi:** 06.11.2026. Sağlayıcının kullanım koşulları değişebileceğinden, her yeni veri alımı ve özellikle dağıtım/yayın öncesinde güncel koşullar tekrar kontrol edilmelidir.

## 8. Veri kaynağı kabul ve işleme kuralı

Yeni bir dosya veya sağlayıcı veri hattına alınmadan önce bu belgeye en az şu bilgiler eklenir:

1. Kaynak sağlayıcı ve tam indirme adresi
2. İndirme tarihi ve saati
3. Dosya adı, boyutu ve SHA-256 özeti
4. Veri dönemi, lig ve sezon kapsamı
5. Kullanım koşulları, lisans ve atıf durumu
6. Sütun sözlüğü ve veri tipleri
7. Hangi alanların FutSM'ye yükleneceği
8. Satır sayısı, boş değerler, yinelenen kayıtlar ve bütünlük kontrolleri

Kullanım koşulları doğrulanmamış kaynaklar kamuya açık veya ticari çıktılarda kullanılmaz. Arşiv CSV'lerinin çıkartılması, işlenmesi veya üretim veritabanına aktarılması ayrı bir işlem kararıdır; bu envanter belgesi bu işlemlere izin verildiği anlamına gelmez. Üretim veritabanına aktarım ancak ayrıca doğrulama ve açık onay sonrasında yapılabilir.
