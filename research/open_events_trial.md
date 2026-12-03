# Açık olay verisi ve Elo deneyleri

Olay verisi StatsBomb Open Data, 2022 FIFA Dünya Kupası (43/106). Veri sürümü ve dosya özetleri `t1_elo_and_open_events.json` içinde kayıtlıdır. Ham veri için [StatsBomb Open Data](https://github.com/statsbomb/open-data) ve hareket dönüşümü için [socceraction](https://github.com/ML-KULeuven/socceraction) kullanıldı.

## Tekrar çalıştırma

Aşağıdaki komutlarda DATA, kayıtlı commit'teki StatsBomb deposunun data klasörüdür. İlk iki olay deneyi proje ortamında, hareket değeri deneyi ayrı Python 3.12 ortamında çalışır. Deneylerin çıktısı JSON'dur.

```text
python -m scripts.statsbomb_tournament_trial DATA/matches/43/106.json DATA/events
python -m scripts.open_prematch_trial DATA/matches/43/106.json DATA/events
python -m pip install -r research/requirements-open-actions.txt
python -m scripts.open_action_values DATA/matches/43/106.json DATA
python -m scripts.t1_elo_trial evidence.csv --season-start 2022
```

Elo girdisi tarih, TFF kimliği veya arşiv satır kimliği, iki takım, skor ve sonuç için yayın üst sınırını içerir. Kolon adları `date,tff_id,home,away,hg,ag,result_public_by_utc`. Her sezon ayrı çalıştırılır. 2022/23 B4d14 v5 kuyruk verisini, 2026/27 arşiv ve tarihli yayın birleşimini, 2025/26 ise yerel maç günü sonunda erişim varsayımını kullanır. Kaynak dosya özetleri deneye giren dönüştürülmüş CSV'lerin SHA-256 değerleridir. 2025/26 için yayın saatleri belgeli değildir.

Elo sezon başında sıfırlanır. Başlangıç 1500, saha avantajı 60, güncelleme katsayısı 20, beraberlik ağırlığı 0,7 olarak sabit seçildi. Güç oranı 10 üzeri (puan farkı / 400). Ev, beraberlik ve deplasman ağırlıkları sırasıyla güç oranı, beraberlik ağırlığı çarpı güç oranının karekökü ve 1. Her hedef için yalnızca hedef gününün başlangıcından önce yayımlanmış skorlar kullanılır. Ortak örneklem için her iki takımın belgeli son beş maçı aranır.

## Olay ölçümleri

- Son üçte bire giriş, StatsBomb'un 120 birimlik ekseninde x<80 konumundan x>=80 konumuna ulaşan başarılı pas veya taşımadır.
- Açık oyun kazanımı, aynı periyotta topa sahip takımın değiştiği ve yeni dizinin Regular Play veya From Counter olduğu geçiştir. Geri kazanma süresi ardışık iki uygun değişim arasındaki olay zamanı farkıdır. Kesintili diziler dışarıda kalır.
- Korner veya serbest vuruş dizisindeki şut sayısı, o dizide topa sahip takımın şutlarını içerir. xG toplamının yanında xG değeri bulunan şut sayısı raporlanır. Seri penaltılar hareket profillerinden çıkarılır.
- Hareket değeri deneyi 48 grup maçıyla 12×8 xT tablosunu ve sonraki on harekette gol atma/yeme sınıflandırıcılarını öğrenir. VAEP için son üç hareketin türü, sonucu, konumu ve takımı ile standartlaştırılmış lojistik regresyon kullanılır. 16 eleme maçı bu aşamadan sonra değerlendirilir. Ölçüt, grup sıklığına göre eylem düzeyinde Brier farkıdır.
- Maç öncesi deneyde yalnızca daha önceki günlerin ilk iki periyodu kullanılır. Her taraf için kendi attığı ve rakibin yediği toplam gol (veya şut xG) birleştirilir. Paya ve paydaya bir eklenir. Saha avantajı uygulanmaz. Hedef 90 dakika sonucudur. Uzatma, seri penaltılar ve hedef maçın olayları girdilere dahil edilmez. Geçmiş gün sonuçlarının bilindiği varsayılır.

## Alan envanteri

`python -m scripts.league_field_inventory football_data_raw_bundle.zip` altı ligde desteklenen alanları CSV olarak üretir. Her satırda kaynak, sezon, lig, birim, sütunun varlığı, maç sayısı, dolu hücre sayısı ve kaynak CSV özeti bulunur. Sayım metin doluluğudur. Sıfır değeri doludur, boş hücre eksiktir.
