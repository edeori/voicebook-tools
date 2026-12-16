# Local AI Audiobook Editor — fejlesztési specifikáció Claude számára

> **Cél:** teljesen lokálisan futtatható, magyar nyelvű hangoskönyvekhez optimalizált, AI-asszisztált, **nem destruktív** vágóeszköz építése. A felolvasói rontások, félbehagyott mondatok és újramondott részek automatikus felismerése, a jó take-ek kiválasztása és egy ellenőrizhető vágási terv készítése a feladat. **Nem** beszédgenerálás és **nem** a narrátor hangjának módosítása.

## 1. Probléma és üzleti cél

A hangoskönyvvágásnál a legtöbb időt a felolvasói hibák keresése és javítása viszi el. Jó narrátornál 1 óra kész hanganyag körülbelül 1 óra manuális munka; sok rontásnál akár 2,5 óra. A cél, hogy a gép elővágja az anyagot, a szerkesztő pedig lehetőleg csak egyszer végighallgassa, és a kétes pontokat javítsa.

- Jelenlegi elszámolás: **6 000 HUF / leadott, kész hangóra**.
- Példa cél: **200 kész hangóra/hó = 1 200 000 HUF bevétel/hó**, adók és költségek *előtt*. Ez nem azonos garantált nettó jövedelemmel.
- A siker metrikája: manuális vágási/ellenőrzési ráfordítás csökkenése **a hibák számának növekedése nélkül**.

## 2. Elvárt felhasználói folyamat

1. Felhasználó betölti a nyers, vágatlan WAV/FLAC fájlt (opcionálisan a könyv eredeti TXT/DOCX szövegét).
2. A program offline beszédfelismerést futtat, lehetőleg **szószintű időbélyegekkel**.
3. Felismeri a részleges/egész mondatos újrakezdéseket, megakadást, duplikációt és a valós szöveghez képest hibás take-eket.
4. A felismerő megjelöli az alternatív take-eket, majd szabályok és opcionális lokális LLM alapján vágási javaslatokat készít.
5. **Nem destruktív EDL** (Edit Decision List) épül: eredeti hang érintetlen, minden döntés visszavonható.
6. Az ellenőrző UI-ban megjelenik a hullámforma, transzkript, javasolt CUT/KEEP régiók, bizonytalanság, valamint A/B lejátszás.
7. Csak jóváhagyott vagy nagy biztonságúnak minősített műveletek renderelődnek. Exportáláskor természetes beszédritmus, szünetek és légvételek megőrzése, kattogásmentes illesztések.
8. Export: WAV, opcionálisan cue sheet / JSON EDL / szerkesztési napló. Később DAW-ba továbbvihető interchange formátum.

## 3. Javasolt technológiai stack

| Réteg | Javaslat | Megjegyzés |
|---|---|---|
| Backend/orchesztráció | Python 3.11+ / FastAPI | ML/audio ökoszisztémához praktikus |
| Offline ASR | `faster-whisper`, kezdetben Whisper `large-v3` vagy `medium` | Magyar nyelvű mintán benchmarkolni; szószintű timestamp lehetőség |
| Időillesztés | WhisperX / kompatibilis forced aligner | Magyar nyelvi modell és kompatibilitás **telepítéskor ellenőrizendő**; az ASR timestamp nem sample-pontos vágási határ |
| Szövegminta-illesztés | Python + RapidFuzz, n-gram, token-level alignment / dinamikus programozás | Ismétlések és félbehagyott mondatok felismerése LLM nélkül is lehetséges |
| Opcionális lokális LLM | Ollama + Qwen 7B/14B kategória | *Csak* ambiguus take-választások, strukturált döntési JSON; minősége magyar adaton tesztelendő |
| Audio | NumPy, soundfile, FFmpeg (szükség szerint librosa) | Sample-pontos segmentálás, rövid, adaptív crossfade |
| UI | React + TypeScript + WaveSurfer.js | Waveform, transcript sync, EDL, review queue |
| Állapot | JSON + SQLite (később) | Projekt- és feldolgozási cache, minden edit visszavonható |
| Csomagolás | Lokális webapp; később Tauri/Electron | Nem szükséges felhős szolgáltatás |

**Offline követelmény:** a modellek egyszeri letöltése után a feldolgozás internet nélkül működjön. Ne kerüljön ki a könyv szövege, a hang vagy a transzkript külső API-ra. A rendszer lehet CPU-s, de a nagy Whisper modellekhez GPU/Apple Silicon gyorsítás jelentősen segíthet; az ASR backend kiválasztásánál vizsgálni kell a platformot (CUDA/CPU/Apple Silicon, pl. MLX-alapú alternatíva).

## 4. Feldolgozási pipeline

```text
RAW WAV/FLAC ───────┐
                    ├─> audio preprocessing (csatorna, mintavétel, VAD)
OPTIONAL BOOK TEXT ─┘             │
                                  ▼
                        offline ASR + timestamps
                                  │
                                  ▼
                    tokenization + text normalization
                                  │
                                  ▼
                    repetition / retake clustering
                                  │
                        ┌─────────┴──────────┐
                        ▼                    ▼
                 deterministic rules    optional local LLM
                        └─────────┬──────────┘
                                  ▼
                      proposed KEEP/CUT + confidence
                                  │
                                  ▼
                         non-destructive EDL
                                  │
                                  ▼
                    waveform/transcript review UI
                                  │
                                  ▼
                    boundary refinement + WAV export
```

### 4.1. ASR és timestamp

- Nagyobb állományokat chunkolva, megfelelő átfedéssel dolgozzunk fel; a szegmenshatárokon ne vesszen el beszéd.
- Rögzítsük a szószintű `start`, `end`, `text`, `confidence` (ha elérhető) adatokat, és az eredeti forrás timestampjeire képezzük vissza.
- Magyar szövegnormalizálás: kis-/nagybetű, írásjelek, számok, kötőjelek kezelése, de **az eredeti alak mindig maradjon elérhető**.
- Az ASR tévedhet, hallucinálhat csendben, és ismétléseket is kihagyhat; VAD, audio cue és manuális review szükséges.
- A forced alignment a szöveget hanghoz illeszti, **nem bizonyítja önmagában, hogy az átírt szó valóban elhangzott**.

### 4.2. Rontások / retake-ek keresése

Keresendő minták:

- Azonos vagy közel azonos mondat többszöri egymást követő felolvasása.
- Félbehagyott mondat, amelyet a felolvasó az elejéről újrakezd.
- Csak mondatvég vagy rövidebb frázis újramondása.
- Hibás szó után helyes újramondás.
- Tévesen ismétlésnek látszó, **de a könyvben is szereplő** szó- vagy mondatismétlés: ezt meg kell őrizni.

Determinista MVP:

1. Tokenizálás; időben közeli, átfedő token-szekvenciák keresése (n-gram + fuzzy matching).
2. Közeli szövegrészletek csoportosítása egy `RetakeGroup` entitásba.
3. Átfedő szavak és frázisok optimális illesztése token edit distance / sequence alignment módszerrel.
4. Ha eredeti könyvszöveg rendelkezésre áll, **monoton, globális szövegillesztés** a referencia alapján; így az irodalmi ismétlés és a felolvasói újrakezdés könnyebben szétválasztható.
5. Első verzióban a legerősebb heurisztika: több egymást követő nekifutásnál a **legutolsó teljes take lehet az alapértelmezett jelölt**, de ez csak javaslat, nem biztos szabály.
6. Minden csoporthoz `confidence` és indoklás; veszélyes/ambivalens helyzetben `REVIEW_REQUIRED`.

### 4.3. LLM szerepe – nem kötelező

Az LLM **ne** audio-időbélyegeket és vágási pontokat találjon ki. A determinisztikus logika által előállított, azonosítóval ellátott take-ek közül választhat; összevetheti a referencia könyvszöveget a leiratokkal. **Csak JSON-t** adjon vissza, schema-validációval; nem determinisztikus vagy érvénytelen válasz esetén review szükséges.

LLM bemenet például:

```json
{
  "reference_text": "Amikor belépett a szobába, meglátta a férfit az ablaknál.",
  "takes": [
    {"id": "take_1", "text": "Amikor belépett a szobába, meglátta a"},
    {"id": "take_2", "text": "Amikor belépett a szobába, meglátta a fér"},
    {"id": "take_3", "text": "Amikor belépett a szobába, meglátta a férfit az ablaknál"}
  ]
}
```

Elvárt kimenet például:

```json
{
  "preferred_take_id": "take_3",
  "rejected_take_ids": ["take_1", "take_2"],
  "reason": "A harmadik változat teljes, és egyezik a referencia szöveggel.",
  "review_required": false
}
```

**Fontos:** a fenti döntési objektum önmagában nem elég szerkesztéshez; minden take a pipeline belső struktúrájában valódi audio-tartományra mutat. A végső audio EDL-t csak validált idő- és mintapozíciókból lehet előállítani.

### 4.4. Audio-edit és EDL

- Eredeti WAV/FLAC változatlan; EDL-ben **megtartandó szegmenseket** érdemes tárolni, nem csak törlendő szakaszokat.
- Vágási határokat audio alapján pontosítani: VAD/csend, hullámforma, fonémakezdet-vég, légvételek és prozódia.
- Rövid, adaptív crossfade, clickmentes illesztés; ne nyeljünk el szóelejet, szóvéget vagy természetes levegővételt.
- Szomszédos szegmenseknél kontrollálni a szünetek időtartamát; ne legyen robotszerű ritmus.
- EDL-validáció: pozitív hossz, mintapontos tartomány, forrásfájlon belüli határok, determinisztikus sorrend; nem szándékos átfedés és hiányzó szakasz észlelése.
- Eredeti és vágott változat A/B ellenőrzése; egy kattintásos restore, undo/redo.

## 5. Javasolt adatmodell

```json
{
  "project_id": "book_001",
  "source_audio": "raw.wav",
  "sample_rate": 48000,
  "transcript_words": [
    {"id": "w1", "start_ms": 12000, "end_ms": 12450, "text": "Amikor"}
  ],
  "retake_groups": [
    {
      "id": "rg1",
      "take_ids": ["t1", "t2", "t3"],
      "suggested_keep_take_id": "t3",
      "confidence": 0.95,
      "status": "REVIEW_REQUIRED"
    }
  ],
  "takes": [
    {"id": "t1", "start_sample": 576000, "end_sample": 768000}
  ],
  "edl": {
    "keep_segments": [
      {"source_start_sample": 1065600, "source_end_sample": 1296000}
    ]
  }
}
```

*Ez szemléltető séma, nem teljes, konzisztens projektpéldány. A confidence legyen kalibrált mérés eredménye; pusztán egy modell által kitalált 0,95 nem megbízhatósági garancia.*

## 6. UX és fő funkciók

- Projekt létrehozása: audio + opcionális referencia szöveg.
- Feldolgozási státusz és részfeladatok eredményei.
- Waveform + szószintű szinkronizált transzkript.
- Javasolt **CUT** / **KEEP** régiók, bizonytalan események külön színnel.
- Review queue: következő bizonytalan vágás, eredeti take-ek lejátszása, elfogad/elutasít/módosít.
- Billentyűparancsok és gyors A/B, automatikus visszatekerési előhallgatás.
- Később: felhasználói döntésekből szabályhangolás, aggregált időmegtakarítási kimutatás.

## 7. Fejlesztési ütemterv

### Fázis A – PoC (becslés: 1–3 fejlesztői nap)

- Egy 20–30 perces magyar WAV beolvasása.
- Offline ASR, szószintű timestamp export JSON-ba.
- Ismétlődő közeli mondatok/frázisok determinisztikus klaszterezése.
- Konzolos / HTML report timestampelt retake-csoportokkal, **még automatikus vágás nélkül**.

**Gate:** a valódi rontások többsége megjelenik review-javaslatként, kevés irreleváns találattal; mérjük a recall/precision értékeket, de ne állítsunk garanciát minta nélkül.

### Fázis B – MVP (becslés: 1–2 hét)

- Non-destructive EDL és WAV-export.
- Minimal React review UI, waveform, javaslatok elfogadása/elutasítása.
- Audio-boundary refinement, crossfade-ek, renderelő és visszaállítás.
- Egyszerű unit/integration tesztek.

**Gate:** nincs eltűnt szövegrész; auditálható minden automatikus döntés; export összehasonlítható a forrással.

### Fázis C – Minőségjavítás (becslés: hetek–hónapok, adatmennyiségfüggő)

- Eredeti könyvszöveg alignment, hosszú felvételek skálázása.
- Lokális LLM döntési réteg a nehéz esetekre.
- Konfidencia-kalibrálás, automatikus vs. manuális review küszöbök.
- Magyar beszédmintákon regressziós tesztkészlet; függőségek és modellek könnyű telepítése.
- Projektmentés/folytatás, gyorsabb feldolgozás, esetleg DAW export.

## 8. Minőségi és biztonsági elvek

1. **Zero silent deletion:** a rendszer bizonytalan esetben ne vágjon automatikusan; inkább kérjen jóváhagyást.
2. **Non-destructive by default:** forrásfájl megőrzése, EDL, undo, review log.
3. **Transcript ≠ audio truth:** az ASR félrehallhat és kihagyhat szavakat; szövegillesztés önmagában nem elég a hangtisztasághoz.
4. **Reference manuscript, ha van:** különösen fontos a valódi stiláris ismétlések és felolvasói retake-ek szétválasztásához.
5. **Privacy / offline:** ne legyen felhős audiofeltöltés; offline modellek, helyi cache.
6. **Benchmark valódi magyar hangon:** nem elég angol demó vagy szintetikus teszt.
7. **Felhasználói ellenőrzés:** kezdetben minden vágás manuálisan jóváhagyandó, automata mód csak későbbi mérés alapján.

## 9. Tesztelési terv és mérőszámok

Válasszunk legalább 3 mintát: (a) jól olvasó narrátor, (b) átlagos, (c) sokat rontó. Mindegyikben kézzel jelöljük az újramondásokat, a valódi szöveget és a megtartandó részeket.

- **Retake detection precision / recall**: megtalálta-e az újrakezdéseket, hány hamis riasztás van.
- **False deletion count**: hány helyes szó/mondat veszne el. Elsődleges cél: **0 észrevétlen hibás törlés** a validációs teszteken.
- **Reference coverage**: minden eredeti mondat megvan-e a vágott anyagban, a könyv szövegével összevetve.
- **Audio QC**: click, levágott fonéma, hibás lélegzet/szünet, hirtelen ambience-váltás.
- **Edit time**: manuális perc / kész hangóra (baseline: ~60–150 perc a felolvasótól függően).
- **Processing time / RTF**: offline feldolgozási idő és hardverigény.

## 10. Ismeretlen, de az architektúrát befolyásoló részletek

Ezekre az implementálás előtt vagy a PoC során érdemes választ kapni:

- Van-e eredeti könyvszöveg TXT/DOCX/PDF formátumban, és mennyire egyezik a felolvasott verzióval?
- Milyen a bemenő audio (mono/stereo, 44,1/48 kHz, többórás fájlok, fejezetenként szétbontva)?
- Milyen gépen fusson: MacBook M1 Pro 32 GB, külön GPU-s NAS/szerver vagy egyéb?
- Mi legyen az elsődleges kimenet: kész WAV, vagy DAW-ba importálható editlista/projekt?
- Van-e saját jelölés felolvasói hibáknál (csattanás, taps, sípolás stb.)?
- Milyen szerkesztői határokat kell tartani: szünetek, légvételek, mondatok közti ritmus?

## 11. Konkrét feladat Claude számára

**Kérlek, tervezd és implementáld a Fázis A PoC-ot lokális futtatásra.**

Követelmények:

1. Először ellenőrizd a választott ASR / alignment technológiák aktuális magyar nyelvi támogatását és a célplatformot; ne feltételezd, hogy az összes Python-csomag az adott gépen gond nélkül fut.
2. Készíts moduláris Python projektet (`audio_io`, `asr`, `normalization`, `retake_detection`, `reporting`, `tests`).
3. CLI: `audiobook-editor analyze input.wav --language hu --out analysis.json`.
4. Kimenetben: minden felismeréshez timestamp, nyers szöveg, kapcsolódó take-ek, javaslat és indoklás; alacsony bizonyosságnál `REVIEW_REQUIRED`.
5. Az első iterációban **ne törölj hangot, ne exportálj automatikusan vágott WAV-ot**. Kizárólag auditálható javaslatokat állíts elő.
6. Adj 1–2 kisméretű szintetikus transcript-alapú unit tesztet a retake-detektorhoz, és egy valós hangmintán futtatható értékelő scriptet.
7. Dokumentáld a telepítést, modellek tárolását, offline futtatást, CPU/GPU/Apple Silicon korlátokat és a következő lépéseket az MVP felé.

**Elvárt első deliverable:** futtatható CLI + JSON/HTML review report, amely egy magyar nyers felvételben azonosítja az egymásra ismételt és félbehagyott felolvasásokat, és megadja a hozzájuk tartozó időtartományokat — anélkül, hogy bármilyen hanganyagot megváltoztatna.
