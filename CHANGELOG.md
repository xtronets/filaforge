# Changelog

## 1.2.1

### Polski

- **Naprawiony błąd „Plugin attempted audited operation "open" without permission”** przy szukaniu danych, gdy inna wtyczka zainstalowała w Orce pakiet `fontTools`. Czytnik PDF (od 1.1.1) próbował z niego skorzystać, a Orka tego zabrania. FilaForge nie sięga już po pakiety innych wtyczek.
- Gdy karty technicznej w PDF nie da się odczytać, szukanie idzie dalej z pozostałymi źródłami.

### English

- **Fixed the error "Plugin attempted audited operation "open" without permission"** when looking up data while another plugin had installed the `fontTools` package in OrcaSlicer. The PDF reader (since 1.1.1) tried to use it, which OrcaSlicer forbids. FilaForge no longer touches other plugins' packages.
- When a PDF data sheet can't be read, the search goes on with the other sources.

## 1.2.0

### Polski

- **Zmierzone PA działa także przy adaptacyjnym pressure advance.** Gdy preset bazowy ma włączony model adaptacyjny, Orka używała go zamiast Twojego pomiaru. FilaForge wyłącza go teraz w nowym presecie, a kontrola przed wydrukiem ostrzega **„Twoje zmierzone PA nie działa”** i naprawia to jednym kliknięciem w presetach zrobionych wcześniej.
- **Adaptacyjne pressure advance jako pomiar** (w **Twoje pomiary**, opcjonalne): tabela PA dla przepływu i przyspieszenia. Punkty do zmierzenia FilaForge dobiera z ostatnio pociętego wydruku i podaje prędkości i przyspieszenia do testu w Orce. FilaForge pamięta model osobno dla każdej dyszy i zapisuje go w presecie, a na życzenie także w Spoolmanie. Wymaga Klippera z lipca 2024 lub nowszego.
- **Kolejność testów** nad pomiarami, według przewodnika Orki: temperatura, maks. przepływ, PA, flow, retrakcja. Widać, co już zmierzone i co dalej.
- **Defekty, mosty**: nowe pytanie, czy most zwisa, czy ma szpary między liniami. Przy szparach FilaForge zwiększa przepływ i gęstość mostów, zamiast zmniejszać przepływ.

### English

- **Your measured PA works with adaptive pressure advance too.** When the base preset had an adaptive model on, OrcaSlicer used it instead of your measurement. FilaForge now turns it off in a new preset, and the pre-flight check warns **"Your measured PA has no effect"** and fixes presets made earlier in one click.
- **Adaptive pressure advance as a measurement** (in **Your measurements**, optional): a table of PA by flow and acceleration. FilaForge picks the points from the last sliced print and gives the speeds and accelerations for OrcaSlicer's test. FilaForge keeps the model separately for each nozzle and writes it into the preset and, if you choose, Spoolman. It needs Klipper from July 2024 or later.
- **Test order** above the measurements, after OrcaSlicer's guide: temperature, max flow, PA, flow, retraction. It shows what is measured and what comes next.
- **Defects, bridges**: a new question, whether the bridge sags or shows gaps between its lines. For gaps FilaForge raises the bridge flow and density instead of lowering the flow.

## 1.1.1

### Polski

- **HIPS, PP, PVA i inne materiały spoza tabeli Materiały** nie dostają już chłodzenia PLA (100% wentylatora). FilaForge zostawia im wartości z presetu bazowego. Presety zrobione wcześniej dla tych materiałów warto zrobić jeszcze raz.
- **Naprawa defektu i kontrola** zachowują osobne wartości dla każdego wariantu ekstrudera, a cofnięcie przywraca je dokładnie takie, jakie były.
- Adres Spoolmana wzięty ze Spoolera zmienia się razem ze Spoolerem, zamiast zostać skopiowany przy pierwszym zapisie ustawień. Jeśli FilaForge pamięta już stary adres, wpisz nowy raz w ustawieniach.
- „PLA Plus” i „PLA+” oraz „HS” i „High Speed” to teraz ten sam produkt: przy szukaniu w bazach i dla Twoich pomiarów.
- Błędna odpowiedź z sieci (np. strona logowania Wi-Fi) nie zostaje w pamięci podręcznej na pół roku.
- Karty techniczne ze stron WWW: zakresy zapisane encjami HTML (190&amp;ndash;220) są czytane w całości.
- Czytnik PDF pypdf 7.4.2 (było 5.4.0) z poprawkami bezpieczeństwa.

### English

- **HIPS, PP, PVA and other materials without a row in Materials** no longer get PLA's cooling (100% part fan). FilaForge leaves them the base preset's values. Presets made earlier for these materials are worth making again.
- **Defect fixes and the check** keep a separate value for every extruder variant, and undo puts back exactly what was there.
- A Spoolman address taken from Spooler now follows Spooler instead of being copied on the first settings save. If FilaForge already remembers an old address, enter the new one once in the settings.
- "PLA Plus" and "PLA+", "HS" and "High Speed" are now the same product: in the database search and for your measurements.
- A wrong answer from the network (such as a Wi-Fi login page) no longer stays in the cache for half a year.
- Data sheets on web pages: ranges written with HTML entities (190&amp;ndash;220) are read whole.
- PDF reader pypdf 7.4.2 (was 5.4.0) with its security fixes.

## 1.1.0

### Polski

**Kontrola przed wydrukiem**
- **Popraw wszystko**: gdy co najmniej dwie uwagi mają poprawkę, jeden przycisk zapisuje je wszystkie naraz. Uwaga, która zmienia to samo ustawienie na inną wartość niż wcześniejsza, jest pomijana i wymieniona w komunikacie.
- **Popraw** zapisuje zmianę procesu w procesie FF, który FilaForge zrobił już z tej samej bazy dla tego filamentu, zamiast tworzyć kopię „… FF 2”.
- Po poprawce FilaForge od razu wybiera w Orce proces, do którego trafiła zmiana, z możliwością powrotu do poprzedniego. Filamentu wtyczka nie może wybrać sama, więc gdy powstała nowa kopia FF filamentu, komunikat podaje jej nazwę do wybrania.
- Poprawione uwagi mają przycisk „Poprawione”, żeby nie zapisać tej samej zmiany drugi raz.

### English

**The pre-flight check**
- **Fix all**: when two or more findings have a fix, one button writes them all at once. A finding that sets the same setting to another value than an earlier one is left out and named in the message.
- **Fix** writes a process change into the FF process FilaForge already made from the same base for this filament, instead of a "… FF 2" copy.
- After a fix, FilaForge selects the process the change went into, with a way back to the previous one. A plugin can't select a filament, so when a new FF copy of the filament was made, the message names it for you to pick.
- Fixed findings show "Fixed", so the same change isn't written twice.

## 1.0.0

Pierwsze stabilne wydanie. FilaForge robi presety filamentów z otwartych baz, kart technicznych i Twoich pomiarów, dobiera chłodzenie, sprawdza każdy pocięty G-code przed drukiem i pomaga naprawić defekty wydruku.

First stable release. FilaForge builds filament presets from open databases, data sheets and your measurements, sets the cooling, checks every sliced G-code before printing and helps fix print defects.

### Polski

**Kontrola przed wydrukiem**
- Nowy wygląd: kafelki z ikonami (czas, zużycie, warstwy, szczyt przepływu, proces), licznik uwag na górze, ikona tematu przy każdej uwadze, pierwsze zdanie na wierzchu i reszta pod **Szczegóły**, zmiany jako znaczniki „przed → po”.
- **Przepływ i nawiew według rodzaju ruchu** w jednej tabeli z paskami: udział czasu, przepływ względem limitu (średnia, p99, linia limitu) i średni nawiew z udziałem czasu bez nawiewu. Ruchy poniżej 1% czasu są zwinięte, a w nagłówku widać szczyt przepływu i średni nawiew. Pod tabelą ustawienia wentylatora, z którymi pocięto model.
- Przepływ do 2% ponad limit presetu liczy się jako „na granicy”, a nie „ponad limit”: Orka trzyma limit, a zaokrąglenie podnosi p99.
- Kontrola chłodzenia ostrzega **„Nawisy bez dodatkowego nawiewu”**, gdy wysoki próg włączenia wentylacji dla nawisów (np. 95% z presetu bazowego) odcina nawisom nawiew. **Popraw** ustawia 25%, a w razie potrzeby podnosi nawiew na nawisach.

**Chłodzenie**
- **Próg włączenia wentylacji dla nawisów** w **Materiałach** (kolumna **Nawisy od (%)**): 25% dla ABS, ASA, PC i PA, 50% dla PETG. FilaForge zapisuje go w presecie filamentu.
- Domyślne chłodzenie PA: wentylator 15–50%, nawisy i mosty 60% (było 0–40% i 40%). Małe detale i nawisy z nylonu nie miękną już w ciepłej komorze.

**Spoolman i Spooler**
- Przy zapisie do Spoolmana FilaForge oznacza ustawienia, których Spooler nie przenosi do swoich presetów (sterowanie temperaturą komory) albo przenosi dopiero od wersji 0.43 (próg wentylacji dla nawisów, czas warstwy Minimalnego progu wentylatora).

### English

**The pre-flight check**
- A new look: tiles with icons (time, filament, layers, peak flow, process), a count of findings at the top, a topic icon on every finding, its first sentence up front and the rest under **Details**, changes as "before → after" tags.
- **Flow and part fan per kind of move** in one table with bars: share of time, flow against the limit (mean, p99, the limit line) and the mean fan with the share of time without it. Moves under 1% of the time are folded, and the header shows the peak flow and mean fan. Below the table: the fan settings the model was sliced with.
- Flow up to 2% over the preset's limit counts as "at the limit", not "above": OrcaSlicer holds the limit and rounding lifts p99.
- The cooling check warns **"Overhangs without the overhang fan"** when a high overhang fan threshold (such as a base preset's 95%) keeps the fan off overhangs. **Fix** sets 25% and, where needed, raises the overhang fan.

**Cooling**
- **Overhang fan threshold** in **Materials** (an **Overhangs from (%)** column): 25% for ABS, ASA, PC and PA, 50% for PETG. FilaForge writes it into the filament preset.
- Default PA cooling: part fan 15–50%, overhangs and bridges 60% (was 0–40% and 40%), so small nylon details and overhangs don't go soft in a warm chamber.

**Spoolman and Spooler**
- Saving to Spoolman marks the settings Spooler leaves out of its presets (chamber temperature control) or applies only from version 0.43 (overhang fan threshold, the fan min threshold's layer time).

## 0.10.0

### Polski

- Kontrola ostrzega **„Wentylator prawie nie pracuje”**, gdy czas warstwy przy Minimalnym progu wentylatora nie jest dłuższy niż przy Maksymalnym progu. Orka włącza wtedy wentylator tylko na bardzo krótkich warstwach, więc większość wydruku idzie bez nawiewu mimo ustawionych prędkości. **Popraw** ustawia 60 s.
- FilaForge ustawia ten czas w presecie filamentu (nowa kolumna **Wentylator do (s)** w **Materiałach**: 60 s dla PETG, ABS, ASA, PC i PA, 100 s dla PLA i TPU), zamiast zostawiać wartość z presetu bazowego.
- Czytelne nazwy ustawień chłodzenia w tabeli wyników (pełna prędkość wentylatora na warstwie, czasy warstwy progów wentylatora, wentylator pomocniczy).

### English

- The check warns **"The part fan barely runs"** when the fan min threshold's layer time is not longer than the max threshold's. OrcaSlicer then runs the part fan only on very short layers, so most of the print has no fan despite the set speeds. **Fix** sets 60 s.
- FilaForge sets that time in the filament preset (a new **Fan up to (s)** column in **Materials**: 60 s for PETG, ABS, ASA, PC and PA, 100 s for PLA and TPU) instead of leaving the base preset's value.
- Readable names for the cooling settings in the results table (full fan speed layer, the fan thresholds' layer times, auxiliary fan).

## 0.9.9

### Polski

- Zmiany w **Materiałach** docierają do filamentu: wentylatory, które FilaForge wcześniej zapisał w Spoolmanie, nie są już odczytywane jako Twoje pomiary i nie blokują nowych wartości z tabeli.
- Zapis w **Materiałach** od razu przelicza otwarty filament, bez ponownego wyszukiwania.

### English

- **Materials** changes reach the filament: fans FilaForge wrote to Spoolman earlier are no longer read back as your measurements, so they don't lock out new values from the table.
- Saving **Materials** recalculates the open filament at once, without another search.

## 0.9.8

### Polski

- Naprawiony zapis ustawień do Spoolmana: **Zapisz w Spoolmanie** kończył się błędem „cannot access local variable 'expected'” (od 0.9.4), a w Spoolmanie nic się nie zapisywało.

### English

- Fixed saving settings to Spoolman: **Save to Spoolman** failed with "cannot access local variable 'expected'" (since 0.9.4) and nothing was written.

## 0.9.7

### Polski

- **Kontrola chłodzenia** (opcja w ustawieniach): za krótkie warstwy, za słaby nawiew na nawisach i mostach oraz za mocny nawiew przy ABS, ASA, PC i PA, z poprawką jednym kliknięciem. Parser G-code czyta nawiew (M106/M107) dla każdego rodzaju ruchu.
- **Dziennik wydruków** (opcja w ustawieniach): wynik wydruku zapisany przy raporcie Kontroli. Z co najmniej 5 wpisów dla drukarki i materiału FilaForge uczy się progów przepływu, retrakcji i krótkich warstw, od których pojawiały się defekty, i ostrzega przed nimi.
- Większe i czytelniejsze przyciski w nagłówku.

### English

- **Cooling check** (option in the settings): layers too short, too little fan on overhangs and bridges, and too much fan on ABS, ASA, PC and PA, each with a one-click fix. The G-code reader records the part fan (M106/M107) per kind of move.
- **Print journal** (option in the settings): the outcome of a print logged with its check report. From at least 5 entries for a printer and material FilaForge learns the flow, retraction and short-layer limits from which defects showed up, and warns about them.
- Larger, clearer header buttons.

## 0.9.6

### Polski

- Interfejs po niemiecku, czesku, słowacku, ukraińsku i francusku ma przetłumaczone ostatnie 15 tekstów, które wyświetlały się po angielsku: komunikaty po poprawce defektu, wynik wydruku, kalkulator wymiarów i grubość ściany oraz uwagi przeglądu presetów.

### English

- The German, Czech, Slovak, Ukrainian and French interface now translates the last 15 strings that showed in English: messages after a defect fix, the print outcome, the dimension calculator and wall thickness, and preset review notes.

## 0.9.5

### Polski

- **Pokaż warstwy** rozwija zakresy warstw i wysokości Z przy uwagach o przepływie lub retrakcjach. Kontrola uwzględnia ruchy wybranego filamentu.
- Kontrola wielomateriałowa pokazuje różnice temperatur stołu oraz sterowanej komory według presetów z cięcia. Gdy dostępne są zapisany zakres temperatury dla PEI i cel pierwszej warstwy z G-code, wskazuje także cel poza zakresem.
- Kontrola przed drukiem pokazuje w jednej tabeli użyte głowice lub sloty, filamenty, dysze, zużycie, zapas na szpulach i najważniejsze uwagi. Kliknięcie głowicy lub slotu otwiera jego szczegóły.
- FilaForge pamięta ostatnio wskazaną szpulę dla drukarki, głowicy i slotu filamentu. Po ponownym uruchomieniu sugeruje jej wybór i uwzględnia zapas dopiero po potwierdzeniu.

### English

- **Show layers** expands the layer and Z-height ranges for flow and retraction findings. The map uses moves for the selected filament.
- Multi-material preflight compares sliced preset temperatures for the bed and controlled chamber. When a saved PEI bed range and a first-layer target are available, it also flags a target outside the declared range.
- Preflight shows used toolheads or slots, filaments, nozzles, usage, spool weight and the top finding in one table. Select a toolhead or slot to see its details.
- FilaForge remembers the last spool selected for each printer, toolhead and filament slot. After restarting it suggests that spool and includes its remaining weight once confirmed.

## 0.9.4

### Polski

- Oba podglądy procesu grupują identyczne zmiany według numerów wariantów. W kontroli przed wydrukiem przyciski zapisu są pod tabelą.
- Kalkulator i kontrola przed wydrukiem odrzucają nieaktualne podglądy procesu po zmianie drukarki lub ustawień bazowych.
- Zapis do Spoolmana prosi o ponowne potwierdzenie, jeśli wartości z podglądu zmieniły się na serwerze.
- Dla presetu powiązanego ze Spoolmanem można wskazać założoną szpulę. Raport porównuje jej pozostałą masę ze zużyciem filamentu w danym slocie. Wybór obowiązuje w bieżącej sesji.
- Kontrola liczy retrakcje firmware `G10`/`G11` osobno dla każdego ekstrudera.
- Limit przyspieszenia drukarki ma pierwszeństwo przed minimalnym przyspieszeniem stosowanym przez kalkulator.

### English

- Both process previews group identical changes by variant number. In preflight, the save controls sit below the table.
- Both process planning paths reject stale previews when the printer or base settings change.
- Spoolman writes require a new confirmation when previewed values have changed on the server.
- For a Spoolman-linked preset, select the loaded spool to compare its remaining weight with the filament required by that slot. The selection applies to the current session.
- Preflight counts firmware retractions (`G10`/`G11`) per extruder.
- Printer acceleration limits take precedence over the planner’s minimum acceleration.

## 0.9.3

### Polski

- FilaForge prosi przy starcie o zapamiętywaną zgodę na odczyt folderu `orcaslicer_model` i jego podfolderów. Ta zgoda obejmuje nowe pliki podglądu G-code tworzone przez OrcaSlicera po kolejnych cięciach.
- **Sprawdź ponownie** ponawia odczyt ostatniego G-code po odmowie dostępu lub błędzie odczytu. Po zatwierdzeniu zgody można sprawdzić tę samą płytę bez ponownego cięcia, o ile plik tymczasowy jest jeszcze dostępny.
- Raport pokazuje, kiedy trwa odczyt i kiedy odczyt się nie powiódł. Nowe komunikaty są dostępne we wszystkich siedmiu językach interfejsu.

### English

- FilaForge requests a persistent read permission at startup for the `orcaslicer_model` folder and its subfolders. The grant covers new G-code preview files that OrcaSlicer creates on subsequent slices.
- **Check again** retries the last G-code read after a permission denial or a read error. Once access is granted, you can check the same plate without slicing again while the temporary file is still available.
- The report shows when a read is in progress or has failed. The new messages are available in all seven interface languages.

## 0.9.2

### Polski

**Nowe języki**
- Dodano niemiecki, czeski, słowacki, ukraiński i francuski. Język można wybrać w ustawieniach lub pozwolić FilaForge rozpoznać go automatycznie.
- Przetłumaczono menu, ustawienia, kalibrację, raport przed drukiem oraz pytania diagnostyczne. Część szczegółowych opisów usterek pozostaje po angielsku.

**Kontrola wydruku i zapis**
- Kontrola analizuje każdy użyty filament osobno, w tym przepływ, retrakcje i udział w pierwszej warstwie. Raport ma przełącznik filamentu.
- Poprawki presetów i potwierdzanie limitu przepływu wymagają aktualnego raportu oraz zgodnego filamentu, drukarki i procesu.
- Jeśli założona szpula jest nieznana, raport oznacza jej stan jako nieznany. Najpełniejsza szpula z magazynu nie zastępuje założonej.
- Zapis do Spoolmana używa wartości zatwierdzonych w podglądzie dla konkretnego filamentu i sekcji.

**Przeliczanie i pomiary**
- Kalibracje są dobierane według dokładnej nazwy modelu lub presetu drukarki, z uwzględnieniem średnicy dyszy. Wpisy ze skróconymi nazwami mogą wymagać zmiany nazwy sekcji.
- Karty techniczne przeliczają °F na °C. Czas suszenia nie jest interpretowany jako temperatura. W trybie offline adres karty korzysta z zapisanej kopii.
- Zachowywane są odrębne temperatury płyt i pierwszej warstwy. Zmierzona temperatura dyszy ma pierwszeństwo, a sprzeczne prędkości wentylatora są wykrywane przed zapisem.
- Poprawiono sprawdzanie włączonego Pressure Advance, odrzucanie wartości spoza zakresu ze Spoolmana i dopasowanie zwykłego PLA do wariantów takich jak PLA+.
- Obie ścieżki przeliczania procesu zachowują oddzielne wartości wariantów ekstruderów. Parser poprawnie zachowuje tryb ekstruzji Klippera po `G90` i zachowuje indeksy slotów bez danych o masie.

### English

- Added German, Czech, Slovak, Ukrainian and French, including automatic language detection. Some detailed troubleshooting descriptions still use English.
- Preflight checks each used filament separately and rejects actions from a stale or mismatched report. Remaining filament is marked unknown when the loaded spool cannot be identified.
- Spoolman writes use the exact confirmed preview. Calibration lookup matches the printer model or preset exactly and accounts for nozzle diameter.
- Fixed Fahrenheit and drying-time parsing. Offline data-sheet URLs use cached copies. Plate- and layer-specific temperatures are preserved, measured nozzle temperatures take precedence, and conflicting fan values are flagged.
- Fixed Pressure Advance checks, Spoolman calibration validation and plain-material matching. Both process planning paths preserve extruder-variant settings. G-code handling now preserves Klipper extrusion mode and slot indices when weights are missing.

## 0.9.1

### Nowości
- **Porównanie dwóch ostatnich cięć tej samej płyty** pokazuje proces z G-code, czas druku, zużycie filamentu i najwyższy przepływ p99.
- **Podgląd zmian procesu** pozwala sprawdzić wartości przed zapisem. Zatwierdzenie tworzy osobny preset FF, a przycisk powrotu przywraca poprzednio wybrany proces w bieżącej sesji.
- Raport pokazuje nazwę procesu z G-code i godzinę odczytu pliku.

### Poprawki
- W wydrukach wielomateriałowych kontrola przepływu używa ruchów i średnicy filamentu sprawdzanego ekstrudera.
- Spóźniona analiza starszego G-code nie nadpisuje raportu dla nowszego cięcia.
- Przeliczanie procesu z okna Kontroli zachowuje osobne wartości prędkości i przyspieszeń dla wariantów ekstruderów, jeśli profil drukarki je definiuje.

### English
- Compare the last two slices of the same plate by process, print time, filament usage and highest p99 flow.
- Preview process changes before saving a separate FF preset, and return to the previously selected process during the session.
- See the process from the G-code and when it was read.
- Flow checks use the checked extruder’s moves and filament diameter. Stale reports are discarded, and recalculated process presets preserve per-variant settings.
