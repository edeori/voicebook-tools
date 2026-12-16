# audiobook-editor

Offline retake/flub detector for Hungarian audiobook recordings. The offline Swift app bundles this engine. It also runs as a standalone CLI. Spec: [../docs/local_audiobook_ai_editor_spec.md](../docs/local_audiobook_ai_editor_spec.md).

**Review and export:** analysis proposes cuts. Export selected groups to a native, editable Studio One song.

## Setup

Requires Apple Silicon and [uv](https://docs.astral.sh/uv/). uv provides a project-local
Python 3.12 (the system Python 3.14 is too new for the ML stack).

```sh
cd audiobook-editor
uv sync
uv run pytest
```

## Usage

```sh
# Full analysis: ASR + retake detection -> JSON + HTML review report
uv run audiobook-editor analyze ../.samples/bad_reader/raw/ch01.wav \
    --out out/ch01.json --transcript out/ch01.transcript.json

# --segmented: transcribe each pause-separated chunk on its own (recommended; measured recall
# 63% -> 77% on a real pair, at ~2x ASR time). Whisper otherwise merges re-read passages.
# ASR is the slow step: with --transcript the cached transcript is reused on later runs.

# Ground truth from a raw/corrected pair, then score the detector against it:
uv run audiobook-editor ground-truth raw.wav corrected_part1.wav corrected_part2.wav --out out/gt.json
uv run audiobook-editor evaluate out/analysis.json out/gt.json --out out/eval.json
# Book text from PDF:
uv run audiobook-editor reference-text ../.samples/bad_reader/source_text/book.pdf --out out/book.txt
```

### Export reviewed cuts

To review all proposed cuts directly in Studio One:

```sh
uv run audiobook-editor export out/ch01.json --draft --out out/ch01-review.song
```

The draft marks each proposed join and places the complete recording on a muted track.
For a project with an explicit selection, tick the groups you approve in the HTML report and copy its selection into the command, for example:

```sh
uv run audiobook-editor export out/ch01.json --approve rg2 rg5 --out out/ch01-edited.song
```

Open the .song in Studio One 7. “Vágott narráció” contains the trimmed source events and their
overlaps. The marker track identifies each edit by group ID. Extend an event edge to retrieve discarded audio. “Teljes forrás” is a muted full-length reference.
Both tracks use the original file at its absolute path. Keep the drive mounted or relink the file in
the Studio One pool after moving it. Use a .wav output path for a rendered listening copy.

Omit `--approve` to export the entire recording. The adjacent `.edl.json` records the selected groups,
original proposals, refined cut boundaries, kept source spans (end exclusive), and overlap at each join
in sample frames. To undo a cut, export again under a fresh filename with that ID omitted. Both output
paths must be unused. Export keeps the source sample rate, channel count and PCM subtype. It looks
up to 30 ms before each proposed boundary for a quiet 4 ms window, then blends up to 5 ms at each join.
Listen to the result to check consonants, breaths and timing. Existing analysis JSON also works.

Open the HTML report in a browser. Each group plays from 2 s before the proposed cut through the
kept take. Red text marks the proposed cut, green marks the kept take, and a yellow row needs review.

## Models and offline use

- The ASR is `mlx-whisper` on the Apple Silicon GPU. The default model is `large-v3`. The `--model`
  option also accepts `large-v3-turbo`, `medium` and `small`.
- Models are downloaded once from Hugging Face into `~/.cache/huggingface/hub`
  (large-v3 is about 3 GB).
- After the download, set `HF_HUB_OFFLINE=1` to guarantee that nothing touches the network.
  Audio, transcripts and book text never leave the machine.
- `samples/` and `out/` are git-ignored.

## Known limits

- Whisper tends to drop disfluencies such as repeated phrases and false starts. Decoding uses
  `condition_on_previous_text=False` and a verbatim-style prompt to reduce this. Recall must still
  be measured on raw/corrected pairs.
- Word timestamps are approximate (tens of milliseconds). They are not cut points. The export step refines them locally, but cannot repair a misplaced word timestamp.
- The score is heuristic, not a calibrated probability.

## Next steps

1. `scripts/evaluate.py`: derive the ground-truth cuts by aligning each raw recording to its
   corrected version, then measure precision and recall.
2. Monotonic alignment of the transcript to the book text, to separate literary repetition from
   narrator retakes.
3. Detect retakes the ASR swallowed by comparing the audio of adjacent segments.

## Local training pilot

From this directory, prepare four training recordings and two separate validation recordings.
The first 240 seconds of each RX file are transcribed with the cached local Whisper, except
for the optional existing full-length transcript of I_01_tortenet. Logistic regression starts
at zero, with L2 regularization and a maximum of 100 Newton updates. Whole recordings outside
the pilot are available for a later untouched test.

```sh
uv run python scripts/prepare_studio_pilot.py --notion "/Volumes/Moth Worm/Notion" --out out/pilot-new --cached-first out/bad_reader/analysis_seg.json
uv run python -m audiobook_editor.training out/pilot-new/manifest.json --out out/pilot-new/fit
uv run audiobook-editor model-review out/pilot-new/I_03_kiralydrama.json --model out/pilot-new/fit/model.json --out out/pilot-new/kiralydrama-review.json
uv run audiobook-editor export out/pilot-new/kiralydrama-review.json --draft --out out/pilot-new/kiralydrama.song
```

The two-book label adapter checks the Studio One source identity, converts the observed session
time formats and compares two amplitude-envelope anchors within each edit event against the
matching finished chapter. Only supported intervals are used. Training labels represent strong
keep/remove overlap with the editor's decision, not a human annotation of why they edited.
The pilot scores removing the first take of a candidate and retaining the restart. Alternate
takes and composite edits need separate labels. Reports distinguish training from validation.

## Autonomous two-book measurements

The training run folder on Moth Worm contains `EREDMENY.md` (current report), round directories
with the repeat classifier and a pause/boundary model per book, and `KESZ.json` after completion.
Each round freezes its model before testing new recordings. A weak first round expands the
development set and tests on two other source files. A strong result activates whole-corpus
processing with new held-out files. The ASR reads source windows into memory and caches JSON.
No RX audio copy is needed. The classifier estimates deletions of earlier takes. The pause model
learns the editor's treatment of quiet gaps and the margins at both ends of a proposed trim.

```sh
uv run audiobook-editor model-review analysis.json --model kor-2/ismetles-model.json --pause-model kor-2/Hideg-szunet-model.json --out review.json
uv run audiobook-editor export review.json --draft --out review.song
```

## Auto Cut – egy szerkeszthető Studio One-projekt

A Voicebook Tools **Auto Cut…** ablakában állítsd sorba a felvételeket a nyilakkal.
Válaszd ki a tanított szünetmodellt (pl. `Hideg-szunet-model.json`). Ha kéziratot
is választasz (PDF vagy TXT), a program az újramondásokat is ellenőrzi a
szöveg alapján. Az azonos forráshoz készült átiratot a modell melletti
`atirat` mappából használja, ennek hiányában helyi Whisper-átiratot készít.
A helyi alkalmazás az ebben a könyvtárban lévő `.venv/bin/audiobook-editor`
programot indítja. A projekt és a forráshangok maradjanak elérhetők.

- `0` új fejezetet kezd a fájl elején. Ez az alapbeállítás.
- Üres mező esetén az előző fejezet folytatódik, külön szünet nélkül.
- `0 315.5` két fejezetet kezd ugyanazon a sávon. Az időpontok az eredeti
  forrás másodpercei. A belső határt a két rész közötti csendben add meg.
- Az első mező első értéke mindig 0. A könyvcím maradhat az első fejezetben.

A Voiz-beállítás fejezetenként 0,5 s bevezető és 4,5 s záró csendet hagy.
A program 10 ms-os ablakokban −48 dBFS RMS alapján becsüli a hanghatárt.
Legfeljebb 30 ms halk anyagot megtart a széleken a szünet részeként.
Zajos felvételnél vagy halk szókezdetnél ellenőrizd a vágást. Kereshető PDF esetén a program a kiemelt címeket összeveti a bemondással.
A felismert fejezetek kezdőpontja a címet és az oldalszámot kapja markernek.
A bemondott teljes cím és a törzsszöveg között 3 s csendet állít be.
Ha a címet nem tudja igazolni egy megadott fejezetnél, figyelmeztet.
Biztonságos vágási pont hiányában az export leáll. PDF nélkül a címek és a
3 s szünet automatikus felismerése nem érhető el.

Az 50., 100., 150. stb. oldalak első megtartott, egyeztetett szavához
külön marker kerül, ha a fejezetjelölő még nem tartalmazza ezt az oldalszámot.
A számozás a PDF számos oldalcímkéjét, ennek hiányában a PDF lapsorszámát
követi. A lapjelölők nem változtatják a hangot. A Studio One marker alapú
exportjánál csak a fejezetek határait használd, mert a lapjelölők is látszanak.
Az EDL chapter_starts_seconds mezőjében csak a fejezetek szerepelnek.

Az eredeti hang minden sávon
visszahúzható, a döntések és időpontok a kísérő .edl.json fájlban vannak.

Az alábbi példában a második fájl folytatás, majd 315,5 másodpercnél új fejezet indul.

```sh
.venv/bin/audiobook-editor auto-cut elso.wav masodik.wav \
  --pause-model szunet-model.json --book konyv.pdf \
  --chapter 1:0 --chapter 2:315.5 --out Konyv.song
```

A parancssor előkészített elemzés-JSON-okat is elfogad. Azokból az összes
vágási javaslatot átveszi, ezért csak teljes felvételhez készült, átnézett
elemzést adj meg. A kimenet felülírásához válassz új nevet.

## Kísérleti TensorFlow-vágás

A külön Python 3.12 környezet a `requirements-neural.lock` fájlból építhető újra.
A következő parancsok az audiobook-editor mappában futnak. A modellmappához
az editor.keras és a decode.json együtt szükséges. A bemenethez a corpus_asr.py
által készített, a hanggal azonos alapnevű JSON kell (source, duration, words).
A parancs fájlonként új fejezetet feltételez, a fájlon belüli további címeket
a PDF-ben keresi. Kimenete ellenőrzésre szánt Studio One-projekt.

```sh
uv venv --python 3.12 .venv-tf
uv pip install --python .venv-tf/bin/python -r requirements-neural.lock
export PYTHONPATH="$PWD/src"
.venv-tf/bin/python scripts/neural_cut.py elso.wav masodik.wav \
  --model-dir "$modell" --book konyv.pdf --transcript-dir "$atirat" --out uj.song
```

Újratanításhoz a kor-3 mappát add meg a gyökérként, és külön üres kimeneti
mappát használj. A gyorsítótár fájlnevek alapján működik, így megváltozott
bemenettel vagy jellemzőkkel új mappát válassz.

```sh
for step in prepare train trial report; do
  .venv-tf/bin/python "scripts/neural_${step}.py" "$gyoker" "$kimenet" || break
done
```

A split.json dokumentálja az elkülönített felvételeket. Az epochs.json
a fejlesztési eredményeket, a metrics.json a kész projektek mérését tartalmazza.
Az eredeti modellcsalád és a grafikus alkalmazás továbbra is külön használható.

### Téves vágások visszatanítása

Az alábbi futtatáshoz a korábbi TensorFlow-kísérlet teljes könyvtára szükséges,
változatlan forrásokkal és az eredeti kézi projektekkel. A korábbi data mappa
jellemzőit használja újra. A három próba ezután tanítóadat, a két kontroll
elkülönítve marad. A szigorú exporthoz a védett könyvtár editor.keras és
decode.json fájlját együtt használd a neural_cut.py --model-dir kapcsolójával.

```sh
export PYTHONPATH="$PWD/src"
.venv-tf/bin/python scripts/neural_train.py "$gyoker" "$vedett" "$korabbi"
.venv-tf/bin/python scripts/neural_trial.py "$gyoker" "$vedett" "$korabbi"
mkdir "$vedett/Kontextus"
cp "$vedett/editor.keras" "$vedett/split.json" "$vedett/Kontextus/"
.venv-tf/bin/python scripts/neural_trial.py "$gyoker" "$vedett/Kontextus" "$korabbi" context
.venv-tf/bin/python scripts/neural_protection_report.py "$gyoker" "$vedett" "$korabbi"
```

A replay.json 100 ms-os minták alapján összesít, a Riport.md a kész vágat
forrásidőit hasonlítja össze. A bizonytalan automata javaslat önmagában nem
kézi jóváhagyás, így nem válik megtartási címkévé.

### Baki jelölés

PDF-es Auto Cut exportkor a lehetséges félreolvasás helyén a marker csak a
könyv szerinti szót és az oldalszámot mutatja, például „hihetetlen · 64. oldal”.
A szó megmarad. A jelölés nem fejezethatár, meghallgatást igényel.
