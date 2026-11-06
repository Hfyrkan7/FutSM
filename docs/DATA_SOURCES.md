# FutSM — Veri Kaynakları

**Son güncelleme:** 2026-11-04
**Durum:** TASLAK. `[DOLDURULACAK]` ile işaretli alanlar kullanıcı tarafından tamamlanmalıdır; boş bırakılan alanlar doğrulanmış sayılmaz.

## 1. `data/historical_odds/TR.csv`

| Alan | Değer |
|---|---|
| Kaynak | football-data.co.uk (kullanıcı beyanı) |
| Kapsam | Türkiye Süper Lig (`Div = T1`), 2026/27 sezonu; 14.08.2026 – 26.10.2026, 81 maç |
| Yerel dosya | `data/historical_odds/TR.csv` (Git dışında) |
| Tam indirme adresi | `[DOLDURULACAK]` |
| İndirme tarihi ve saati | `[DOLDURULACAK]` |
| Dosya SHA-256 | `[DOLDURULACAK]` (aşağıdaki komutla) |
| Kullanım amacı | Deneme ve araştırma (kullanıcı beyanı) |
| Kullanım koşulları | `[KONTROL EDİLECEK]` — otomatik/toplu indirme, yeniden dağıtım ve yayın (ör. sinyallerin herkese açık paylaşımı), ticari kullanım, atıf gerekliliği |

Dosya özetini almak için:

```
(Get-FileHash D:\futSM\data\historical_odds\TR.csv -Algorithm SHA256).Hash
```

## 2. Sütun gruplarının durumu

| Grup | Sütunlar | Yükleniyor mu |
|---|---|---|
| Maç bilgisi | `Div`, `Date`, `Time`, `HomeTeam`, `AwayTeam`, `FTHG`, `FTAG`, `FTR` | Evet |
| Maç öncesi oranlar (C'siz) | `B365H/D/A`, `BWH/D/A` | Evet (`odds_type = unknown`) |
| Diğer maç öncesi oranlar | `PPH/D/A`, `AvgH/D/A`, `MaxH/D/A` vb. | Hayır |
| Kapanış oranları | `B365CH/CD/CA`, `PPCH/CD/CA`, `AvgCH/CD/CA` vb. | Hayır |
| İstatistikler | `HxG/AxG`, `HS/AS`, `HST/AST`, `HC/AC`, `HF/AF`, `HY/AY`, `HR/AR` | Evet (`fixture_stats`, 14 alan) |
| Devre arası skoru | `HTHG`, `HTAG`, `HTR` | Hayır |
| Üst/Alt 2.5, Asya handikap | `B365>2.5` vb., `AHh` vb. | Hayır |

Maç başına istatistik alanları 81/81 (%100) dolu; Pinnacle kapanış 80/81 (%99).

## 3. Doğrulanan ve doğrulanmayan bilgiler

- **Doğrulandı:** `Time` sütunu İngiltere saatidir (`Europe/London`); birden fazla maçın gerçek başlama saatiyle haber kaynaklarından karşılaştırıldı. Veritabanında saatler UTC'dedir.
- **Doğrulanmadı:** C'siz oran sütunlarının açılış mı, kapanış mı olduğu. Kaynağın `notes.txt` dosyasına bakılmalı; o zamana kadar `odds_type = unknown`.
- **Doğrulanmadı:** `xG` değerlerinin üretim yöntemi ve doğruluğu.

## 4. Kaynak ekleme kuralı

Yeni bir dosya veya sağlayıcı veri hattına alınmadan önce bu belgeye şunlar yazılır: adres, indirme tarihi, dosya özeti, kullanım koşulları, sütun sözlüğü ve hangi alanların yükleneceği. Koşulları doğrulanmamış kaynak, yalnızca yerel deneme verisi olarak kalır ve herkese açık çıktıda kullanılmaz.
