# Süper Lig haftalık hedefleri

Saha-rakip deneyinin sabit tahmin CSV’sini, bu dosyanın SHA-256 değerini taşıyan manifesti ve maç istatistiklerini kullanır.

```sh
python -m scripts.t1_weekly_targets hafta14.csv results_2627.csv manifest.json
```

Ek girdiler isteğe bağlıdır. CSV dosyaları UTF-8 olmalıdır. Maç anahtarı her dosyada date,home,away alanlarından oluşur. Takım adları ve tarih tahmin kaydıyla eşleşmelidir.

* `--quotes` dosyasında ayrıca market,observed_at,kickoff,source,over_odds,under_odds bulunur. FT_OU_2.5 normal süreyi belirtir. Ondalık oranlar aynı kaynaktan ve aynı gözlemden gelmelidir. Saatler zaman dilimi içermelidir. Motor tahmin zamanına kadar gözlenen çifti iki ters oranın toplamıyla normalize eder. Kaynak güncelleme zamanı gözlem zamanından farklı olabilir.
* `--results` dosyasında ayrıca status,ft_home,ft_away bulunur. Yalnızca kesinleşmiş normal süre sonucu için final değeri girilir. Eksik sonuç puanlamayı bekler.
* Maç sonucu (1, X, 2 sırasıyla), karşılıklı gol ve olası skor son beş maçın gol modelinden gelir. 2,5 alt/üst sezonun iç/dış saha şut modelinden gelir. Bu yüzden dört hedef tek bir ortak skor dağılımının çıktısı olarak yorumlanamaz.
* Maç yorumu, takımın son beş maçta ürettiği şut, isabetli şut ve korner ortalamasını rakibin aynı dönemde verdiği ortalamayla yan yana gösterir. Farkın birimi maç başına olaydır. Pozitif fark ilk ortalamanın daha yüksek olduğunu gösterir. İki tarafta da beş gözlem gereklidir. Geçmiş tarihlere ait istatistiklerde ayrıca yayın zamanı doğrulaması yapılmalıdır.
* Piyasa farkının birimi yüzde puandır. Bu fark tek başına bir başarı göstergesi oluşturmaz. Kesin sonuçla birlikte bağımsız model ve kayıtlı piyasa çifti için ayrı Brier hataları hesaplanır.
