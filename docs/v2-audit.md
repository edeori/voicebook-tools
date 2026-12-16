# Automata vágó V2 – első fejlesztési kör

## Meglévő rendszer

A SwiftUI AutoCutSheet a helyi Python CLI-t indítja. Az alkalmazás normál útvonala
az arrangement modulon át a kiválasztott szünetmodellt és kézirat esetén a
Whisper-alapú újramondás-keresést használja. Az MLX Whisper időbélyeges szavai
újrahasználhatók. A manuscript modul egyedi háromszavas egyezésekből épít
sorrendtartó illesztést, majd a rövid közöket Levenshtein-illesztéssel tölti ki.
A navigation modul a PDF tipográfiájából és időbélyegekből címet, oldalt és
szünetet rendel a projekthez. A pickups modul egyszavas eltérésnél megtartja
az anyagot és szó–oldal markert ad. Az export és studio_one modul végzi
a mintapontokra igazítást, átúsztatást és az eredeti fájlokra hivatkozó exportot.

A training modul súlyozott logisztikus regresszióját különböző feladatok használják.
A corpus_model 12 akusztikai és 10 szöveges tulajdonságon osztályoz hangszakaszokat.
A külön TensorFlow útvonal 100 ms-os mintákon dolgozik. A hat időbeli konvolúciós
réteg törlési, kezdő- és végponti kimenetet készít. A szigorú beállítás a bizonytalan
vágásokat letiltja. Az eredeti felvételek, a korábbi tanítások és a Swift alkalmazás
alapértelmezése változatlanok.

## Közös adat és mérés

A benchmark modul a korábbi 30 oszlopos NPZ fájlokat használja. A verziózott
dataset.json fájlokhoz rendeli a forrást azonosító nevet, a gyorsítótár, átirat
és kézi projekt SHA-256 lenyomatait, az oszlopsorrendet, a felosztást és az
ellenőrzött minták számát. Az adapter ellenőrzi a forrás méretét és módosítási
idejét, újraszámolja a címkéket és elutasítja a többször szereplő fájlokat.
Az adapter nem tudja utólag bizonyítani a régi gyorsítótár készítésekor használt
PDF azonosságát. Új forrás vagy kézirat esetén új gyorsítótár szükséges.

Az összevetésben a logisztikus modellt is újraillesztjük ugyanarra a feladatra.
Az MLP és a kétirányú GRU azonos normalizált adatot kap, 256 időlépéshez
oldalanként 32 kontextuslépést. A veszteségből kimaradnak az ismeretlen és
kitöltő minták. Két külön fejlesztési fájl szolgál kalibrációra és küszöbválasztásra.
A tévesen kivágott aktív időlépés költsége 50, más megtartott részé 5, a bent
maradt hibáé 1. Az aktív jelzés itt adaptív akusztikai jellemző. A Studio One
eredményeket külön mérjük −45 dBFS RMS küszöbbel, 10 ms-os ablakokban.
Ezek nem beszédfelismerési pontosságok. A tesztfájlok korábbi fejlesztésekből
ismertek, ugyanattól a két narrátortól valók.

## Második ellenőrzés

Az opcionális V2 mód csak a szigorú TCN által visszatartott intervallumok közül
választ új vágást. A második osztályozó mellett a megmaradó szöveg sorrendjét,
a környező PDF-egyezéseket és a leghosszabb közös részsorozatot is ellenőrzi.
A döntések súlyozott intervallumütemezése a kiválasztott pótló felmondás
környezetét is lefoglalja. Az egyszavas, bizonytalan vagy másik vágáson
átnyúló jelöltek ellenőrzésre maradnak. Ez az optimalizáló első részfeladata.
A teljes fejezet összes lehetséges olvasatát még nem értékeli.

A következő fejlesztéshez új könyvön is értékelni kell a téves kivágásokat.
A log-mel alapú külön hangfeldolgozó ág, tanult felmondásrangsor, kézi
korrekciók automatikus importja és grafikus modellválasztás még hátravan.
A Studio One-vágás önmagában nem címkézi a köhögést, hangsúlyhibát vagy a
felolvasó téves szavát. A ténylegesen megtakarított munkaidőhöz szerkesztési
időnapló kell.

## Helyi futtatás

Az audiobook-editor mappából, a korábbi TensorFlow-környezettel, új célmappákkal

```sh
export PYTHONPATH="$PWD/src"
.venv-tf/bin/python scripts/benchmark_v2.py "$kor3" "$cache" "$meres"
.venv-tf/bin/python scripts/plan_trial.py "$kor3" "$szigoru" "$proba" "$meres/bigru" "$cache"
.venv-tf/bin/python scripts/neural_cut.py "$felvetel" --book "$pdf" \
  --transcript-dir "$kor3/atirat" --model-dir "$szigoru" \
  --v2-model "$meres/bigru" --out "$uj_projekt"
```

A cache a korábbi TensorFlow tanítás data mappája, a szigoru a védett háló
könyvtára. Az új értékelő csak a --v2-model kapcsolóval kapcsolódik be.
A korábbi viselkedéshez hagyd el ezt a kapcsolót. A CLI az EDL decision_log
mezőjében tárolja a javasolt és visszatartott jelölteket. A kész vágások
a cuts és keep_segments mezőkben ellenőrizhetők.

## Akusztikai ág és szövegellenőrzés

Az audiobook-editor könyvtárból, a TensorFlow környezetben, új kimeneti
könyvtárakkal futtatható. A cache a 30 jellemzős tanítóadatok könyvtára.

```sh
export PYTHONPATH="$PWD/src"
python scripts/prepare_mel.py "$kor3" "$cache" "$hang/mel"
python scripts/benchmark_v2.py "$kor3" "$cache" "$hang/benchmark" "$hang/mel"
python scripts/plan_trial.py "$kor3" "$szigoru" "$hang/vedett" "$hang/benchmark/fusion" "$cache" "$hang/mel"
python scripts/neural_cut.py "$felvetel" --book "$pdf" --transcript-dir "$kor3/atirat" \
  --model-dir "$szigoru" --v2-model "$hang/benchmark/fusion" --coverage-guard --out "$uj_projekt"
```

A modell 16 kHz-es monó hangon, 25 ms-os ablakokban 20 ms-onként számol
32 log-mel értéket. A kliens az eredeti WAV-ból újraszámolja ezeket.
Az első háló szigorú marad, az új ág a bizonytalan javaslatokat ellenőrzi.
A kapcsoló két szomszédos vágást visszavon, ha közöttük legfeljebb 350 ms
marad, és mindkét határ legalább 40 ms mélyen ugyanabba a szóba esik.
Ezután a teljes felvétel megmaradó szavait újrailleszti a PDF-hez.
A coverage mező a visszavonásokat és a gyanús szöveghézagokat tartalmazza.
A szabály a fájlhatárokon átívelő egyezést nem vizsgálja.

A 2026. december 14-i összehasonlítást a
`python scripts/report_fusion.py "$kor3" "$hang"` készíti a bigru, fusion
és vedett próbákból, valamint a szülőkönyvtár korábbi benchmarkjából.
A fusion próba még a szótöredékek külön védelme előtt készült.

## Helyi magyar CTC-illesztés

A neural_cut.py kísérleti kapcsolója a --forced-model, amely a --group-model
mellett használható. Automatikusan bekapcsolja a mondathatár és a szóidőzítés
ellenőrzését. Az ONNX Runtime függőség a forced csoportban van.
A modell forrása a [magyar ONNX-export](https://huggingface.co/XDcobra/wav2vec2-large-xlsr-53-hungarian-ONNX/tree/438eb6c38338c388245bdcd5df1da4a4519c721d).
A helyi hu-ctc mappába a vocab.json és az onnx/model_int8.onnx kerül
model_int8.onnx néven, a LICENSE fájllal együtt. A kód a modell SHA-256
azonosítóját betöltés előtt ellenőrzi.

Az összevetés a korábbi jelöltekből a scripts/measure_forced.py segítségével
futtatható a kor-3, szohatar és kenyszeritett könyvtárral. A két teljes
exporthoz a scripts/join_trial.py run függvényének forced paramétere a
hu-ctc könyvtár. A scripts/report_forced.py bemenete a szohatar,
tobbszoros-hosszu és kenyszeritett könyvtár. A feldolgozás helyi, a
javaslatokat az EDL tárolja. A CTC időpontok karakterekre vonatkoznak,
és nem helyettesítik a hanghatárok ellenőrzését.

## Újratanítás teljes felvételes CTC-illesztéssel

A ctc_stream.py 14 másodperces darabokban menti a 20 ms-os kimeneteket.
A prepare_ctc.py ugyanazt a forrást, átiratot és PDF-et ellenőrzi, és
legfeljebb öt szavas részletekben időzíti a szöveget. A times mátrix
oszlopai a szó sorszáma nullától, az első és utolsó karakter 20 ms-os
képkockája, a felismeréssel egyező betűk aránya és a PDF-egyezés jelzője.
Az időpontok a karakterekhez tartoznak, nem akusztikai szóhatárok.

A következő sorrendben futtatható az audiobook-editor mappából. A kor3
a kor-3 mappa, a groups a tobbszoros-hosszu, a forced a kenyszeritett,
a fusion az akusztika/benchmark/fusion és a run egy új kimeneti mappa.
A modellek és a gyorsítótárak helyben maradnak.

```sh
export PYTHONPATH="$PWD/src"
.venv/bin/python scripts/ctc_stream.py "$kor3" "$groups" "$forced/hu-ctc" "$run"
.venv/bin/python scripts/prepare_ctc.py "$kor3" "$groups" "$forced/hu-ctc" "$run"
.venv-tf/bin/python scripts/ctc_finish.py "$kor3" "$groups" "$forced" "$fusion" "$run"
```

A ctc_finish.py három futást hasonlít össze a fejlesztési mintán,
majd a legjobb modellt betölti a két kontrollprojekthez. A neural_cut.py
új modelljéhez a --group-model mellett a --ctc-cache kapcsolóval a
features mappát kell átadni. A korábbi hálók bemenete nem változott.
A ctc_hybrid.py külön kísérlet, a kontrolladatok megtekintése után készült.
